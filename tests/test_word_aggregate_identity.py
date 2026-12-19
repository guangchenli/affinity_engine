"""M4 W1 / B1: whole-word aggregation must bind each reused per-bit certificate
to the requested specification *before* it is folded into the aggregate.

The reported blocker was that ``emit_word_aggregate`` only compared the per-bit
status hashes among themselves, so editing a temporary ``status.spec_sha256``
field could re-point an old signed-C certificate at a new unsigned-C WordSpec
while the top-level right-hand side still referred to the old signed module.
These tests reproduce that counterexample end to end (the aggregate emitter is
invoked as its own process) and pin the fixes it exercises:

* the saved ``status.spec`` must re-hash to the requested per-bit spec;
* the per-bit manifest, audit index and imported olean must agree.

The cheap tests synthesise the per-bit run tree; a certified end-to-end run is
opt-in (``AE_WORD_FIX_E2E=1``).  The emitter-level unit tests for M2/M3 live in
``tests/test_word_aggregate_emitters.py``.
"""
import hashlib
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
AIG = REPO / 'examples' / 'word' / 'word-s-2x2-c2-full.aig'
SPEC = REPO / 'examples' / 'word' / 'word-s-2x2-c2-full.spec.json'
ENABLED = os.environ.get('AE_WORD_FIX_E2E') == '1'

sys.path.insert(0, str(SEARCH))
from input_spec import Operand                       # noqa: E402
from word_spec import POEntry, WordSpec              # noqa: E402


def unsigned_c(word_spec):
    """The same word spec with only the addend ``C`` made unsigned."""
    base = replace(word_spec.base, c=Operand(word_spec.base.c.width, False,
                                             word_spec.base.c.bits))
    return WordSpec(base, word_spec.po_map)


class AggregateBindingTest(unittest.TestCase):
    """B1: the aggregate emitter refuses a certificate that does not bind."""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix='ae-agg-bind-', dir='/tmp'))
        self.old = WordSpec.from_json(SPEC.read_text())
        self.new = unsigned_c(self.old)
        self.raw = hashlib.sha256(AIG.read_bytes()).hexdigest()

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def build_tree(self, requested, *, status_spec=None, hash_of=None,
                   name='runs', tamper_manifest=False, audited=True,
                   evidence=False, arithmetic_rows=True):
        """Synthesise a per-bit run tree with a (possibly inconsistent) binding.

        ``requested`` is the WordSpec the aggregate is asked for; ``status_spec``
        is the specification actually saved in each ``status.json`` and ``hash_of``
        is the specification whose hash is written into the status hash fields
        (the audit's counterexample keeps ``status_spec`` signed but writes the
        new unsigned hash).  ``evidence`` controls whether the mandatory search
        evidence files exist (the W10 fix makes a missing ``augmented.aig`` or
        ``arithmetic-rows.json`` a hard failure instead of a silent fallback).
        """
        runs = self.base / name
        status_spec = status_spec or requested
        hash_of = hash_of or requested
        for e in requested.po_map:
            k = e.result_bit
            rd = runs / f'Bit{k}'
            # The emitter binds the search model/swap metadata (and must refuse a
            # missing summary rather than default to radix8), so a well-formed
            # per-bit tree carries a summary.
            (rd / 'search' / 'frontier').mkdir(parents=True)
            (rd / 'search' / 'frontier' / 'summary.json').write_text(
                json.dumps({'model': 'simple', 'swap_operands': False, 'math_sign_rows': []}))
            proof = rd / 'proof-source'
            (proof / f'Bit{k}').mkdir(parents=True)
            entry = proof / f'Bit{k}' / 'End2End.lean'
            entry.write_text(f'-- synthetic Bit{k}\n')
            module = f'Bit{k}.End2End'
            (rd / 'oleans' / f'Bit{k}').mkdir(parents=True)
            olean_bytes = b'olean'
            (rd / 'oleans' / f'Bit{k}' / 'End2End.olean').write_bytes(olean_bytes)
            # Search evidence (mandatory since W10): the saved augmented graph
            # and the reconstructed arithmetic rows the requested spec must
            # regenerate the audited spec modules from.
            if evidence:
                (rd / 'search' / 'frontier' / 'augmented.aig').write_bytes(b'augmented')
                if arithmetic_rows:
                    (rd / 'proof-source' / f'Bit{k}' / 'arithmetic-rows.json').write_text('[]')
            theorem = f'AffinityEngine.Bit{k}.End2End.mac'
            manifest = {
                'source_sha256': self.raw, 'raw_sha256': self.raw,
                'spec_sha256': status_spec.per_bit(k).spec_sha256(),
                'spec_version': status_spec.per_bit(k).spec_version,
                'entry': str(entry),
                'roots': [str(proof), str(proof / 'rows')],
                'audit_theorem': theorem,
                'status': 'sources_generated_not_audited',
            }
            if tamper_manifest:
                manifest['audit_theorem'] = f'AffinityEngine.Bit{k}.End2End.wrong'
            (proof / f'Bit{k}' / 'build-manifest.json').write_text(json.dumps(manifest))
            index = {'entry': module, 'blocked': {},
                     'independently_audited': audited,
                     'proof_artifacts': {module: {
                         'status': 'pass', 'returncode': 0,
                         'source_sha256': hashlib.sha256(entry.read_bytes()).hexdigest(),
                         'olean_sha256': hashlib.sha256(olean_bytes).hexdigest()}}}
            (rd / 'lean-audit').mkdir()
            (rd / 'lean-audit' / 'index.json').write_text(json.dumps(index))
            status = {'lean_end_to_end': 'audited', 'raw_sha256': self.raw,
                      'spec': status_spec.per_bit(k).obj(),
                      'spec_sha256': hash_of.per_bit(k).spec_sha256(),
                      'spec_version': hash_of.per_bit(k).spec_version,
                      'audit_theorem': theorem,
                      'lean_audit': str(rd / 'lean-audit' / 'index.json')}
            (rd / 'status.json').write_text(json.dumps(status))
        return runs

    def emit(self, runs, word_spec, out, aig=AIG):
        spec_path = self.base / 'requested.spec.json'
        spec_path.write_text(word_spec.canonical_json() + '\n')
        return subprocess.run(
            [sys.executable, str(SEARCH / 'emit_word_aggregate.py'), str(aig),
             str(spec_path), '--runs', str(runs), '--out', str(out)],
            cwd=str(REPO), capture_output=True, text=True)

    def test_tree_without_search_evidence_is_rejected(self):
        # W10: the saved search evidence is mandatory.  A synthetic tree that
        # carries no ``augmented.aig`` can no longer silently fall back to the
        # shared imported ``FreshWord``/``FreshRow`` definitions (re-audit B1/B).
        runs = self.build_tree(self.old)
        proc = self.emit(runs, self.old, self.base / 'agg')
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn('augmented.aig is missing', proc.stderr + proc.stdout)

    def test_missing_arithmetic_rows_is_rejected(self):
        runs = self.build_tree(self.old, evidence=True, arithmetic_rows=False)
        proc = self.emit(runs, self.old, self.base / 'agg')
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn('arithmetic-rows.json is missing', proc.stderr + proc.stdout)

    def test_swapped_olean_is_rejected(self):
        # W10: the imported olean must be the *content* the audit compiled; a
        # different object at the same path (the re-audit's olean swap) fails.
        runs = self.build_tree(self.old)
        (runs / 'Bit0' / 'oleans' / 'Bit0' / 'End2End.olean').write_bytes(b'tampered-olean')
        proc = self.emit(runs, self.old, self.base / 'agg')
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn('compiled olean on disk is not the one', proc.stderr + proc.stdout)

    def test_missing_olean_hash_is_rejected(self):
        runs = self.build_tree(self.old)
        index = runs / 'Bit0' / 'lean-audit' / 'index.json'
        doc = json.loads(index.read_text())
        del doc['proof_artifacts']['Bit0.End2End']['olean_sha256']
        index.write_text(json.dumps(doc))
        proc = self.emit(runs, self.old, self.base / 'agg')
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn('did not record the compiled olean hash', proc.stderr + proc.stdout)

    def test_tampered_hash_cannot_repoint_an_old_certificate(self):
        # The audit's exact counterexample: keep the saved signed-C spec and only
        # edit the status spec_sha256 to the new unsigned-C value; the aggregate
        # must refuse instead of returning audited for the wrong specification.
        runs = self.build_tree(self.new, status_spec=self.old, hash_of=self.new)
        proc = self.emit(runs, self.new, self.base / 'agg')
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn('status.spec disagrees with the word spec', proc.stderr)

    def test_status_hash_field_that_disagrees_with_its_spec_is_rejected(self):
        runs = self.build_tree(self.old)
        status = json.loads((runs / 'Bit0' / 'status.json').read_text())
        status['spec_sha256'] = '0' * 64
        (runs / 'Bit0' / 'status.json').write_text(json.dumps(status))
        proc = self.emit(runs, self.old, self.base / 'agg')
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('spec_sha256 disagrees with the word spec', proc.stderr)

    def test_manifest_theorem_mismatch_is_rejected(self):
        runs = self.build_tree(self.old, tamper_manifest=True)
        proc = self.emit(runs, self.old, self.base / 'agg')
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('theorem names disagree', proc.stderr)

    def test_non_audited_index_is_rejected(self):
        runs = self.build_tree(self.old, audited=False)
        proc = self.emit(runs, self.old, self.base / 'agg')
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('not independently audited', proc.stderr)

    def test_tampered_proof_source_is_rejected(self):
        runs = self.build_tree(self.old)
        entry = runs / 'Bit0' / 'proof-source' / 'Bit0' / 'End2End.lean'
        entry.write_text(entry.read_text() + '-- tampered\n')
        proc = self.emit(runs, self.old, self.base / 'agg')
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('differs from the proof source on disk', proc.stderr)


@unittest.skipUnless(ENABLED, 'set AE_WORD_FIX_E2E=1 to run the certified fix replay')
class AggregateCertifiedTest(unittest.TestCase):
    """Certified whole-word replay of the exact cases B1/M2/M3 fix (opt-in).

    Each case builds a real reference AIG, runs ``run_word --aggregate`` in
    certified mode, and asserts the aggregate theorem was independently audited.
    """

    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix='ae-word-fix-e2e-', dir='/tmp'))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, 'base', ''), ignore_errors=True)

    def write_case(self, name, spec, model, bits=None):
        from aigio import Builder
        from booth_splice import make_rows, reference
        from input_spec import signed_addend_terms
        bits = range(spec.result_width) if bits is None else bits
        n = spec.pi_indices()[-1] + 1
        builder = Builder(n)
        rows = make_rows(builder, spec, False, (), model)
        terms = signed_addend_terms(spec, spec.result_width)
        outputs = reference(builder, spec, rows, spec.result_width, {}, model,
                            False, extra_terms=terms)
        aig = self.base / f'{name}.aig'
        # Every enumerated output is still emitted, so the AIG has result_width
        # outputs even for a partial word map.
        aig.write_bytes(builder.encode([outputs[k] for k in range(spec.result_width)]))
        word = WordSpec(replace(spec, result_bit=0, output_index=0),
                        tuple(POEntry(k, k) for k in bits))
        word_path = self.base / f'{name}.spec.json'
        word_path.write_text(word.canonical_json() + '\n')
        return aig, word_path

    def run_word(self, aig, spec, name, model, theorem):
        cmd = [sys.executable, str(SEARCH / 'run_word.py'), str(aig), str(spec),
               '--out', str(self.base / ('out-' + name)), '--model', model,
               '--jobs', '1', '--cpus', '2', '--solver-seconds', '30',
               '--lean-seconds', '400', '--aggregate']
        proc = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True,
                              timeout=3600)
        report_path = self.base / ('out-' + name) / 'word-report.json'
        report = json.loads(report_path.read_text()) if report_path.is_file() else None
        self.assertIsNotNone(report, proc.stdout[-1500:] + proc.stderr[-1500:])
        self.assertEqual(report['aggregate']['status'], 'audited', report['aggregate'])
        self.assertEqual(report['aggregate']['theorem'], theorem)
        self.assertEqual(report['summary']['audited'], report['bit_count'])

    def test_unsigned_sparse_recoder_without_addend(self):
        # M2: an unsigned sparse recoder under a signed data word (the fixed bit
        # makes the recoder sparse) and M3's no-C aggregate path in one run.
        # W4 re-verified: this *full* word (all result_width=4 bits, incl. the top
        # bit) now audits after W2's M1 row-geometry fix.
        from input_spec import fixed_signed
        spec = fixed_signed(2, 2, ['a:1=0'], False, True)
        aig, word = self.write_case('m2', spec, 'simple')
        self.run_word(aig, word, 'm2', 'simple', 'AffinityEngine.Word.End2End.word')

    def test_unsigned_sparse_without_addend(self):
        # M3: unsigned fixed/sparse word with *no* addend must not unfold cNat.
        # The top carry bit (bit 4 of fixed_unsigned(2,3,['a:1=0']), result_width 5)
        # still hits the emit_terminal_bound boundary: the final ``omega`` in
        # RawTerminal.closedFromCarry (search/emit_terminal_bound.py:107, emitted
        # RawTerminal.lean) does not close and leaves ``sorryAx`` (W4 re-verified;
        # see docs/M4-D-baseline-report.md "W4 re-verification").  The map is the
        # partial word 0..3 so the reference equality -- the M3 fix -- is exercised
        # for every non-reference bit and the conjunction audited.  Do NOT widen
        # this to the full word until the foundation line closes that step.
        from input_spec import fixed_unsigned
        spec = fixed_unsigned(2, 3, ['a:1=0'])
        aig, word = self.write_case('m3', spec, 'simple', bits=range(4))
        self.run_word(aig, word, 'm3', 'simple',
                      'AffinityEngine.Word.End2End.conjunction')

    def test_synchronised_identity_relabel_is_rejected(self):
        # B1 end-to-end: take a real audited signed word, change the requested
        # signedness and *synchronously* rewrite every ``status.spec``/
        # ``spec_sha256``/``spec_version`` and every per-bit build-manifest
        # ``spec``/``spec_sha256`` while keeping the audited signed proof.  The
        # aggregate must refuse: the emitter regenerates the spec modules from the
        # requested spec and the audited bytes no longer match, and the Lean
        # ``reqEq`` equation (spec vs imported proof) can no longer be proved.
        from input_spec import fixed_signed
        spec = fixed_signed(2, 2, ['a:1=0'], False, True, c_width=2, signed_c=True)
        aig, word = self.write_case('b1', spec, 'simple')
        self.run_word(aig, word, 'b1', 'simple', 'AffinityEngine.Word.End2End.wordMac')
        run = self.base / 'out-b1'
        tampered = self.base / 'b1-tampered'
        shutil.copytree(run, tampered)
        new = unsigned_c(WordSpec.from_json(word.read_text()))
        new_path = self.base / 'b1-tampered.spec.json'
        new_path.write_text(new.canonical_json() + '\n')
        for e in new.po_map:
            k = e.result_bit
            rd = tampered / f'Bit{k}'
            st = json.loads((rd / 'status.json').read_text())
            st['spec'] = new.per_bit(k).obj()
            st['spec_sha256'] = new.per_bit(k).spec_sha256()
            st['spec_version'] = new.per_bit(k).spec_version
            (rd / 'status.json').write_text(json.dumps(st))
            mpath = rd / 'proof-source' / f'Bit{k}' / 'build-manifest.json'
            m = json.loads(mpath.read_text())
            m.update(spec=st['spec'], spec_sha256=st['spec_sha256'])
            mpath.write_text(json.dumps(m))
        proc = subprocess.run(
            [sys.executable, str(SEARCH / 'emit_word_aggregate.py'), str(aig),
             str(new_path), '--runs', str(tampered), '--out', str(self.base / 'b1-agg')],
            cwd=str(REPO), capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn('built for a different specification', proc.stderr + proc.stdout)


if __name__ == '__main__':
    unittest.main()
