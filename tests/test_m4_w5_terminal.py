"""M4 W5 regression: the raw-terminal carry route must close the top bit.

``fixed_unsigned(2, 3, ['a:1=0'])`` is M3's unsigned sparse word *without*
an addend.  Its reference word has two constant-zero top bits, so the raw
terminal carry interface (``search/emit_terminal_bound.py``) ends by proving

    (total G i wordTerms) / 2^d % 2 = bitN (G.denote i src)

where ``wordTerms`` is the positional enumeration of ``word``.  The old
emitter unfolded ``total`` and handed the residual arithmetic to ``omega``,
which cannot reason about the nested ``/``/``%`` of the bounded ``bitN``
atoms: bit 4 emitted ``sorryAx`` and its ``RawTerminal`` module failed.

The fix reads the digit off with the shared foundation lemma
``AffinityEngine.WeightedTraceGeneric.total_mapIdx_digit`` (proved once, no
``sorryAx``) instead of ``omega``.

The certified end-to-end check is opt-in (it runs the whole per-bit Lean
audit for all five bits):

    AE_M4_W5_TERMINAL=1 PAC_SAT_LEAN_DIR=... LEAN=... \
        python3 -m unittest tests.test_m4_w5_terminal
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SEARCH = REPO / 'search'
sys.path.insert(0, str(SEARCH))
sys.path.insert(0, str(REPO))

ENABLED = os.environ.get('AE_M4_W5_TERMINAL') == '1'


def _full_unsigned_sparse_case(directory):
    from aigio import Builder
    from booth_splice import make_rows, reference
    from input_spec import signed_addend_terms, fixed_unsigned
    from word_spec import POEntry, WordSpec
    spec = fixed_unsigned(2, 3, ['a:1=0'])
    n = spec.pi_indices()[-1] + 1
    builder = Builder(n)
    rows = make_rows(builder, spec, False, (), 'simple')
    terms = signed_addend_terms(spec, spec.result_width)
    outputs = reference(builder, spec, rows, spec.result_width, {}, 'simple',
                        False, extra_terms=terms)
    aig = Path(directory) / 'm3.aig'
    aig.write_bytes(builder.encode([outputs[k] for k in range(spec.result_width)]))
    # Identity output<->result-bit map: the full 0..result_width-1 word.
    word = WordSpec(replace(spec, result_bit=0, output_index=0),
                    tuple(POEntry(k, k) for k in range(spec.result_width)))
    specfile = Path(directory) / 'm3.spec.json'
    specfile.write_text(word.canonical_json() + '\n')
    return aig, specfile


class TerminalCarryEmittedProofTest(unittest.TestCase):
    """The emitted carry step reads the digit off when ``omega`` cannot close."""

    def test_emitter_selects_digit_lemma_for_repeated_word(self):
        source = (SEARCH / 'emit_terminal_bound.py').read_text()
        self.assertIn('total_mapIdx_digit', source)
        # The digit lemma is guarded to the repeated-literal (fixed/sparse)
        # case; the byte-compatible ``omega`` tail stays for distinct words.
        self.assertIn('len(set(word))==len(word)', source)
        self.assertIn('have A (b : Bool) : bitN b ≤ 1', source)


@unittest.skipUnless(ENABLED, 'set AE_M4_W5_TERMINAL=1 to run the certified terminal audit')
class TerminalCarryAuditTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix='ae-m4-w5-', dir='/tmp'))
        cls.cadical = os.environ.get('CADICAL') or shutil.which('cadical')
        if cls.cadical is None:
            raise unittest.SkipTest('cadical is not available')
        core = Path(os.environ.get('PAC_SAT_LEAN_DIR', REPO / 'toolchain')) / \
            '.lake' / 'build' / 'lib' / 'lean'
        if not (core / 'PacSat.olean').is_file():
            raise unittest.SkipTest('the Lean toolchain is not built')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, 'base', ''), ignore_errors=True)

    def test_full_unsigned_sparse_word_bits_all_audit(self):
        # Before the fix bit 4 (the top constant-zero bit) failed in
        # ``RawTerminal``; now every per-bit ``End2End`` audit succeeds.  The
        # whole-word *aggregate* is a separate emitter's concern (the degenerate
        # word has two identical source literals), so only the per-bit replay is
        # asserted here.
        aig, spec = _full_unsigned_sparse_case(self.base)
        out = self.base / 'out'
        env = dict(os.environ,
                   PYTHONPATH=str(SEARCH) + os.pathsep + str(REPO),
                   LEAN=os.environ.get('LEAN', 'lean'))
        proc = subprocess.run(
            [sys.executable, str(SEARCH / 'run_word.py'), str(aig), str(spec),
             '--out', str(out), '--model', 'simple', '--solver', str(self.cadical),
             '--jobs', '1', '--cpus', '2', '--solver-seconds', '30',
             '--lean-seconds', '400'],
            cwd=str(REPO), env=env, capture_output=True, text=True, timeout=1800)
        report = out / 'word-report.json'
        self.assertTrue(report.is_file(), proc.stdout[-1500:] + proc.stderr[-1500:])
        data = json.loads(report.read_text())
        self.assertEqual(data['summary']['audited'], data['bit_count'], data['bits'])
        self.assertEqual([b['returncode'] for b in data['bits']], [0] * data['bit_count'])
        # The top bit is the one the old emitter could not close.
        top = max(b['result_bit'] for b in data['bits'])
        self.assertEqual(next(b['status'] for b in data['bits']
                              if b['result_bit'] == top), 'audited')


if __name__ == '__main__':
    unittest.main()
