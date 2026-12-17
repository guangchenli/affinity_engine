"""Scenario B conditional end-to-end theorem (B-PR2 / B-PR3).

PRE-F1 DESIGN DRAFT.  Dormant (skipped) until the ``--assume`` CLI and
``search/assumed_spec.py`` land in B-PR1/B-PR2, so the legacy / scenario-A unit
suite keeps passing before F1.  It must not be committed before B-PR1.

Scenario B fixture
------------------
``raw = product_bit ⊕ a:0`` on top of a correct simple multiplier: the graph
implements ``bit_k(A×B)`` exactly when ``a:0 = 0`` and its negation otherwise.
The cofactor at ``a:0 = 0`` is therefore the correct multiplier, while outside
``good`` an assignment (``a:0 = 1``) is a counterexample -- the condition cannot
be dropped.  Expected top theorem name: ``...End2End.multAssuming``.
"""
from itertools import product
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from aigio import Builder
from booth_splice import make_rows, reference
from input_spec import legacy_unsigned, pi_literal

REPO = Path(__file__).resolve().parents[1]
RUNNER = REPO / 'search' / 'run_with_lean.py'

A_WIDTH, B_WIDTH = 4, 3
N = A_WIDTH + B_WIDTH
BIT = 5

try:
    import assumed_spec  # noqa: F401
    HAVE_ASSUMED = True
except ImportError:  # B-PR1 not landed yet (pre-F1)
    HAVE_ASSUMED = False


def _cli_supports_assume():
    return RUNNER.is_file() and '--assume' in RUNNER.read_text()


def _conditional_cert_ready():
    # The conditional top theorem (transfer + prepare_lean_assumed) lands in B-PR2.
    return (REPO / 'search' / 'prepare_lean_assumed.py').is_file()


B_READY = HAVE_ASSUMED and _cli_supports_assume() and _conditional_cert_ready()


def _lean_ready():
    lean = os.environ.get('LEAN', 'lean')
    if shutil.which(lean) is None:
        return False
    if not (REPO / 'lean-foundation' / 'OriginalAIG.olean').is_file():
        return False
    core = Path(os.environ.get('PAC_SAT_LEAN_DIR', REPO / 'toolchain')) / '.lake' / 'build' / 'lib' / 'lean'
    return (core / 'PacSat.olean').is_file()


LEAN_READY = _lean_ready()


def build_scenario_b_raw(folder, free_operand='a', free_bit=0):
    """Write the ``raw = product ⊕ a:0`` netlist; return (path, spec)."""
    spec = legacy_unsigned(A_WIDTH, B_WIDTH, BIT, 0)
    b = Builder(N)
    rows = make_rows(b, spec, False, (), 'simple')
    outputs = reference(b, spec, rows, N, {}, 'simple')
    free_index = {'a': 0, 'b': A_WIDTH}[free_operand] + free_bit
    poisoned = b.lxor(outputs[BIT], pi_literal(free_index))
    path = Path(folder) / 'scenario-b.aig'
    path.write_bytes(b.encode([poisoned]))
    return path, spec


def run(args):
    return subprocess.run([sys.executable, str(RUNNER), *[str(x) for x in args]],
                          cwd=str(REPO), capture_output=True, text=True)


def base_args(aig):
    return [aig, '--a-width', str(A_WIDTH), '--b-width', str(B_WIDTH),
            '--product-bit', str(BIT), '--output-index', '0', '--model', 'simple']


@unittest.skipUnless(B_READY, 'scenario B --assume not landed yet (pre-F1)')
class ConditionalEndToEndTest(unittest.TestCase):
    def test_conditional_search_closes_without_cert(self):
        with TemporaryDirectory(dir='/tmp') as d:
            aig, _ = build_scenario_b_raw(d)
            out = Path(d) / 'out'
            p = run([*base_args(aig), '--assume', 'a:0=0', '--no-cert', '--out', out, '--jobs', '4'])
            self.assertEqual(p.returncode, 0, p.stderr[-2000:])
            status = json.loads((out / 'status.json').read_text())
            self.assertEqual(status['external_terminal'], 'screened')

    @unittest.skipUnless(LEAN_READY, 'Lean toolchain unavailable')
    def test_conditional_theorem_audits_under_good(self):
        with TemporaryDirectory(dir='/tmp') as d:
            aig, _ = build_scenario_b_raw(d)
            out = Path(d) / 'out'
            p = run([*base_args(aig), '--assume', 'a:0=0', '--out', out, '--jobs', '4'])
            self.assertEqual(p.returncode, 0, p.stderr[-3000:])
            status = json.loads((out / 'status.json').read_text())
            self.assertEqual(status['lean_end_to_end'], 'audited')
            self.assertTrue(status['audit_theorem'].endswith('multAssuming'),
                            status['audit_theorem'])

    def test_wrong_assumption_is_unprovable(self):
        with TemporaryDirectory(dir='/tmp') as d:
            aig, _ = build_scenario_b_raw(d)
            out = Path(d) / 'out'
            # a:0 = 1 cofactors the graph to ¬product, so the cofactor search does
            # not close: the conditional identity genuinely needs a:0 = 0.
            p = run([*base_args(aig), '--assume', 'a:0=1', '--no-cert', '--out', out, '--jobs', '4'])
            self.assertNotEqual(p.returncode, 0)
            search = json.loads((out / 'search' / 'status.json').read_text())
            self.assertEqual(search['external_terminal'], 'unclosed')

    def test_conditionality_is_necessary(self):
        # A counterexample outside good: some assignment with a:0 = 1 differs from
        # the product bit, so the unconditional statement is false.
        spec = legacy_unsigned(A_WIDTH, B_WIDTH, BIT, 0)
        b = Builder(N)
        rows = make_rows(b, spec, False, (), 'simple')
        outputs = reference(b, spec, rows, N, {}, 'simple')
        poisoned = b.lxor(outputs[BIT], pi_literal(0))
        gates = b.gates
        from booth_candidates import signed_eval
        found = False
        for assign in product((0, 1), repeat=N):
            if assign[0] != 1:
                continue
            v = signed_eval(N, gates, list(assign), 1)
            raw = v[poisoned // 2] ^ (poisoned & 1)
            a = sum(assign[k] << k for k in range(A_WIDTH))
            bb = sum(assign[A_WIDTH + k] << k for k in range(B_WIDTH))
            product_bit = (a * bb >> BIT) & 1
            if raw != product_bit:
                found = True
                break
        self.assertTrue(found, 'expected a counterexample outside good')

    def test_manifest_carries_dual_hash(self):
        with TemporaryDirectory(dir='/tmp') as d:
            aig, _ = build_scenario_b_raw(d)
            out = Path(d) / 'out'
            p = run([*base_args(aig), '--assume', 'a:0=0', '--no-cert', '--out', out, '--jobs', '4'])
            self.assertEqual(p.returncode, 0, p.stderr[-2000:])
            status = json.loads((out / 'status.json').read_text())
            self.assertEqual(status['raw_sha256'], hashlib.sha256(Path(aig).read_bytes()).hexdigest())
            self.assertIn('assumption_sha256', status)
            # cofactor identity (hash of the cofactor AIG) is carried too
            self.assertIn('cofactor_sha256', status)

    def test_resume_rejects_mixed_assumption(self):
        with TemporaryDirectory(dir='/tmp') as d:
            aig, _ = build_scenario_b_raw(d)
            out = Path(d) / 'out'
            self.assertEqual(run([*base_args(aig), '--assume', 'a:0=0',
                                  '--no-cert', '--out', out, '--jobs', '4']).returncode, 0)
            before = sorted(Path(out).glob('lean-rebuild-*'))
            p = run([*base_args(aig), '--assume', 'a:0=0', '--resume-lean',
                     '--no-cert', '--out', out])
            self.assertNotEqual(p.returncode, 0)
            after = sorted(Path(out).glob('lean-rebuild-*'))
            self.assertEqual(before, after, 'mixed resume must not create a rebuild dir')

    def test_signed_assume_rejected(self):
        with TemporaryDirectory(dir='/tmp') as d:
            aig, _ = build_scenario_b_raw(d)
            out = Path(d) / 'out'
            p = run([*base_args(aig), '--signed-a', '--assume', 'a:0=0', '--no-cert', '--out', out])
            self.assertNotEqual(p.returncode, 0)
            self.assertIn('signed', p.stderr.lower())
            self.assertFalse(out.exists(), 'parse-time rejection must precede output creation')


if __name__ == '__main__':
    unittest.main()
