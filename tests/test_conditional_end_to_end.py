"""Scenario B conditional end-to-end theorem (B-PR2 / B-PR3).

Covers the single transfer query ``good ∧ (origPO ⊕ cofPO)`` and the composed
``multAssuming`` conditional theorem.  The Lean-audit CLI tests are skipped
unless a built Lean toolchain is reachable (``PAC_SAT_LEAN_DIR``), so the unit
suite stays green without one.

Scenario B fixture: ``raw = product_bit ⊕ a:0`` on top of a correct simple
multiplier.  It implements ``bit_k(A×B)`` exactly when ``a:0 = 0`` and its
negation otherwise, so the cofactor at ``a:0 = 0`` is the correct multiplier
while outside ``good`` an assignment (``a:0 = 1``) is a counterexample.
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

from aigio import Builder, read
from booth_candidates import signed_eval
from booth_splice import make_rows, reference
from input_spec import legacy_unsigned, pi_literal
try:
    import assumed_spec
    import cofactor
    import transfer_check
    HAVE_B = True
except ImportError:  # B-PR1 not landed yet
    assumed_spec = cofactor = transfer_check = None
    HAVE_B = False

REPO = Path(__file__).resolve().parents[1]
RUNNER = REPO / 'search' / 'run_with_lean.py'
CHECKER = REPO / 'search' / 'screen_rup.py'

A_WIDTH, B_WIDTH = 4, 3
N = A_WIDTH + B_WIDTH
BIT = 5


def _cadical():
    return shutil.which('cadical') or os.environ.get('CADICAL')


def _lean_ready():
    if shutil.which(os.environ.get('LEAN', 'lean')) is None:
        return False
    if not (REPO / 'lean-foundation' / 'OriginalAIG.olean').is_file():
        return False
    core = Path(os.environ.get('PAC_SAT_LEAN_DIR', REPO / 'toolchain')) / '.lake' / 'build' / 'lib' / 'lean'
    return (core / 'PacSat.olean').is_file()


B_READY = HAVE_B and RUNNER.is_file() and '--assume' in RUNNER.read_text()
CLI_CERT_READY = B_READY and (REPO / 'search' / 'prepare_lean_assumed.py').is_file()
LEAN_READY = _lean_ready()
SIGNED_ASSUME = os.environ.get('AE_SIGNED_ASSUME') == '1'
LEAN_PATHS = dict(PAC_SAT_LEAN_DIR=os.environ.get('PAC_SAT_LEAN_DIR', ''),
                  LEAN=os.environ.get('LEAN', 'lean'))


def scenario_b_raw(folder):
    spec = legacy_unsigned(A_WIDTH, B_WIDTH, BIT, 0)
    b = Builder(N)
    rows = make_rows(b, spec, False, (), 'simple')
    outputs = reference(b, spec, rows, N, {}, 'simple')
    poisoned = b.lxor(outputs[BIT], pi_literal(0))
    path = Path(folder) / 'scenario-b.aig'
    path.write_bytes(b.encode([poisoned]))
    return path


def scenario_b_raw_two(folder):
    """``raw = product ⊕ (a:0 XOR (not b:0))``: needs both ``a:0=0`` and ``b:0=1``."""
    spec = legacy_unsigned(A_WIDTH, B_WIDTH, BIT, 0)
    b = Builder(N)
    rows = make_rows(b, spec, False, (), 'simple')
    outputs = reference(b, spec, rows, N, {}, 'simple')
    poison = b.lxor(pi_literal(0), pi_literal(A_WIDTH) ^ 1)
    path = Path(folder) / 'scenario-b-two.aig'
    path.write_bytes(b.encode([b.lxor(outputs[BIT], poison)]))
    return path


MAC_A, MAC_B, MAC_C, MAC_BIT = 2, 3, 4, 4


def scenario_b_mac_raw(folder):
    """A MAC ``R = A*B + C`` whose output is poisoned by ``a:0``.

    With ``a:0 = 0`` the top MAC bit is constant 0 in this width range, so the
    poisoned bit is chosen at ``MAC_BIT`` where the cofactor stays a real
    literal (the transfer query needs non-constant endpoints).
    """
    from input_spec import mac_unsigned
    spec = mac_unsigned(MAC_A, MAC_B, MAC_C, MAC_BIT, 0)
    b = Builder(MAC_A + MAC_B + MAC_C)
    rows = make_rows(b, spec, False, (), 'simple')
    terms = [(k, spec.c.pu_literal(k)) for k in range(spec.c.width)]
    outputs = reference(b, spec, rows, spec.result_width, {}, 'simple', False, extra_terms=terms)
    path = Path(folder) / 'scenario-b-mac.aig'
    path.write_bytes(b.encode([b.lxor(outputs[MAC_BIT], pi_literal(0))]))
    return path


SIGNED_BIT = 3
SIGNED_MAC_A, SIGNED_MAC_B, SIGNED_MAC_C, SIGNED_MAC_BIT = 2, 2, 2, 3


def scenario_b_signed_mult_raw(folder, signed_a=True, signed_b=True, poison=pi_literal(0)):
    """A signed ``A*B`` poisoned by ``poison`` (a PI literal), good fixes it to 0."""
    from input_spec import signed_mult
    spec = signed_mult(2, 2, signed_a, signed_b, SIGNED_BIT, 0)
    b = Builder(4)
    rows = make_rows(b, spec, False, (), 'simple')
    outputs = reference(b, spec, rows, spec.result_width, {}, 'simple', False)
    path = Path(folder) / 'scenario-b-signed.aig'
    path.write_bytes(b.encode([b.lxor(outputs[SIGNED_BIT], poison)]))
    return path


def scenario_b_signed_mac_raw(folder, poison=pi_literal(0)):
    """A signed ``A*B + C`` (signed C) poisoned by ``poison``."""
    from input_spec import mac_signed, signed_addend_terms
    spec = mac_signed(SIGNED_MAC_A, SIGNED_MAC_B, SIGNED_MAC_C, True, True,
                      SIGNED_MAC_BIT, 0, signed_c=True)
    b = Builder(SIGNED_MAC_A + SIGNED_MAC_B + SIGNED_MAC_C)
    rows = make_rows(b, spec, False, (), 'simple')
    outputs = reference(b, spec, rows, spec.result_width, {}, 'simple', False,
                        extra_terms=signed_addend_terms(spec, spec.result_width))
    path = Path(folder) / 'scenario-b-signed-mac.aig'
    path.write_bytes(b.encode([b.lxor(outputs[SIGNED_MAC_BIT], poison)]))
    return path


def scenario_b_signed_swap_raw(folder, signed_a=True, signed_b=True):
    """A signed ``A*B`` (A wide, B narrow) whose Booth search selects ``swap=True``."""
    from input_spec import signed_mult
    spec = signed_mult(4, 1, signed_a, signed_b, 4, 0)
    b = Builder(5)
    rows = make_rows(b, spec, False, (), 'simple')
    outputs = reference(b, spec, rows, spec.result_width, {}, 'simple', False)
    path = Path(folder) / 'scenario-b-signed-swap.aig'
    path.write_bytes(b.encode([b.lxor(outputs[4], pi_literal(0))]))
    return path


def cofactor_of(raw, values):
    n, gates, outputs = read(raw)
    return cofactor.cofactor_aig_bytes(n, gates, outputs, values)


def run_cli(args, env=None):
    base = os.environ.copy()
    base.update(env or {})
    return subprocess.run([sys.executable, str(RUNNER), *[str(x) for x in args]],
                          cwd=str(REPO), capture_output=True, text=True, env=base)


@unittest.skipUnless(B_READY, 'scenario B --assume not landed yet')
class ConditionalTransferTest(unittest.TestCase):
    @unittest.skipUnless(_cadical(), 'caDiCaL is not available')
    def test_transfer_query_discharges_when_consistent(self):
        with TemporaryDirectory(dir='/tmp') as d:
            raw = scenario_b_raw(d)
            values = assumed_spec.forced_pi_values(legacy_unsigned(A_WIDTH, B_WIDTH, BIT, 0), ['a:0=0'])
            cof = Path(d) / 'cofactor.aig'
            cof.write_bytes(cofactor_of(raw, values))
            receipt = transfer_check.transfer(raw, cof, 0, values, Path(d) / 'transfer',
                                              Path(_cadical()), CHECKER, conflicts=5000000)
            self.assertEqual(receipt['status'], 'rup_checked')

    @unittest.skipUnless(_cadical(), 'caDiCaL is not available')
    def test_transfer_query_refutes_a_mismatched_assumption(self):
        with TemporaryDirectory(dir='/tmp') as d:
            raw = scenario_b_raw(d)
            # cofactor built for a:0 = 0, but the transfer assumes a:0 = 1
            cof = Path(d) / 'cofactor.aig'
            cof.write_bytes(cofactor_of(raw, {0: 0}))
            receipt = transfer_check.transfer(raw, cof, 0, {0: 1}, Path(d) / 'transfer',
                                              Path(_cadical()), CHECKER, conflicts=5000000)
            self.assertEqual(receipt['status'], 'counterexample_to_local_abstraction')

    @unittest.skipUnless(_cadical(), 'caDiCaL is not available')
    def test_transfer_query_discharges_for_two_assumptions(self):
        with TemporaryDirectory(dir='/tmp') as d:
            raw = scenario_b_raw_two(d)
            values = {0: 0, A_WIDTH: 1}
            cof = Path(d) / 'cofactor.aig'
            cof.write_bytes(cofactor_of(raw, values))
            receipt = transfer_check.transfer(raw, cof, 0, values, Path(d) / 'transfer',
                                              Path(_cadical()), CHECKER, conflicts=5000000)
            self.assertEqual(receipt['status'], 'rup_checked')
            self.assertEqual(len(receipt['good_lits']), 2)
            self.assertEqual(len(receipt['good_chain']), 1)

    def test_conditionality_is_necessary(self):
        # Some assignment with a:0 = 1 differs from the product bit: the
        # unconditional statement is false, so the condition is needed.
        spec = legacy_unsigned(A_WIDTH, B_WIDTH, BIT, 0)
        b = Builder(N)
        rows = make_rows(b, spec, False, (), 'simple')
        outputs = reference(b, spec, rows, N, {}, 'simple')
        poisoned = b.lxor(outputs[BIT], pi_literal(0))
        found = False
        for assign in product((0, 1), repeat=N):
            if assign[0] != 1:
                continue
            v = signed_eval(N, b.gates, list(assign), 1)
            raw_bit = v[poisoned // 2] ^ (poisoned & 1)
            a = sum(assign[k] << k for k in range(A_WIDTH))
            bb = sum(assign[A_WIDTH + k] << k for k in range(B_WIDTH))
            if raw_bit != (a * bb >> BIT) & 1:
                found = True
                break
        self.assertTrue(found, 'expected a counterexample outside good')


@unittest.skipUnless(CLI_CERT_READY, 'the conditional certificate path not landed yet')
class ConditionalEndToEndTest(unittest.TestCase):
    def _base(self, aig):
        return [aig, '--a-width', str(A_WIDTH), '--b-width', str(B_WIDTH),
                '--product-bit', str(BIT), '--output-index', '0', '--model', 'simple',
                '--recovery-rounds', '0', '--jobs', '1', '--cpus', '1']

    @unittest.skipUnless(LEAN_READY, 'Lean toolchain unavailable')
    def test_conditional_theorem_audits_under_good(self):
        with TemporaryDirectory(dir='/tmp') as d:
            aig = scenario_b_raw(d)
            out = Path(d) / 'out'
            p = run_cli([*self._base(aig), '--assume', 'a:0=0', '--out', out],
                        env=LEAN_PATHS)
            self.assertEqual(p.returncode, 0, p.stderr[-3000:])
            status = json.loads((out / 'status.json').read_text())
            self.assertEqual(status['scenario'], 'B')
            self.assertEqual(status['lean_end_to_end'], 'audited')
            self.assertTrue(status['audit_theorem'].endswith('multAssuming'), status['audit_theorem'])
            self.assertEqual(status['raw_sha256'], hashlib.sha256(aig.read_bytes()).hexdigest())
            self.assertIn('assumption_sha256', status)
            self.assertEqual(status['cofactor']['raw_sha256'], status['cofactor_sha256'])

    def test_wrong_assumption_is_rejected(self):
        with TemporaryDirectory(dir='/tmp') as d:
            aig = scenario_b_raw(d)
            out = Path(d) / 'out'
            p = run_cli([*self._base(aig), '--assume', 'a:0=1', '--no-cert', '--out', out])
            self.assertNotEqual(p.returncode, 0)
            status = json.loads((out / 'status.json').read_text())
            self.assertEqual(status['cofactor_terminal'], 'unclosed')

    @unittest.skipUnless(_cadical(), 'caDiCaL is not available')
    def test_wrong_assumption_good_is_satisfiable_and_refuted(self):
        # The rejected assumption must not be a vacuous good: a:0=1 is satisfiable
        # and an independent assignment with a:0=1 refutes the claimed property,
        # so the rejection is a real counterexample, not an empty condition.
        with TemporaryDirectory(dir='/tmp') as d:
            aig = scenario_b_raw(d)
            spec = legacy_unsigned(A_WIDTH, B_WIDTH, BIT, 0)
            self.assertEqual(assumed_spec.forced_pi_values(spec, ['a:0=1']), {0: 1})
            n, gates, outputs = read(aig)
            raw_po = outputs[0]
            found = False
            for assign in product((0, 1), repeat=N):
                if assign[0] != 1:
                    continue
                v = signed_eval(N, gates, list(assign), 1)
                raw_bit = v[raw_po // 2] ^ (raw_po & 1)
                a = sum(assign[k] << k for k in range(A_WIDTH))
                bb = sum(assign[A_WIDTH + k] << k for k in range(B_WIDTH))
                if raw_bit != (a * bb >> BIT) & 1:
                    found = True
                    break
            self.assertTrue(found, 'good (a:0=1) must be satisfiable and be independently refuted')
            out = Path(d) / 'out'
            p = run_cli([*self._base(aig), '--assume', 'a:0=1', '--no-cert', '--out', out])
            self.assertNotEqual(p.returncode, 0)
            status = json.loads((out / 'status.json').read_text())
            self.assertEqual(status['cofactor_terminal'], 'unclosed')

    @unittest.skipUnless(LEAN_READY, 'Lean toolchain unavailable')
    def test_mac_conditional_theorem_audits(self):
        with TemporaryDirectory(dir='/tmp') as d:
            aig = scenario_b_mac_raw(d)
            out = Path(d) / 'out'
            args = [aig, '--a-width', str(MAC_A), '--b-width', str(MAC_B), '--c-width', str(MAC_C),
                    '--product-bit', str(MAC_BIT), '--output-index', '0', '--model', 'simple',
                    '--recovery-rounds', '0', '--jobs', '1', '--cpus', '1',
                    '--assume', 'a:0=0', '--out', out]
            p = run_cli(args, env=LEAN_PATHS)
            self.assertEqual(p.returncode, 0, p.stderr[-3000:])
            status = json.loads((out / 'status.json').read_text())
            self.assertEqual(status['scenario'], 'B')
            self.assertEqual(status['lean_end_to_end'], 'audited')
            self.assertTrue(status['audit_theorem'].endswith('macAssuming'), status['audit_theorem'])
            self.assertIn('assumption_sha256', status)
            self.assertIn('cofactor_terminal', status)

    def test_mac_wrong_assumption_is_rejected(self):
        with TemporaryDirectory(dir='/tmp') as d:
            aig = scenario_b_mac_raw(d)
            out = Path(d) / 'out'
            args = [aig, '--a-width', str(MAC_A), '--b-width', str(MAC_B), '--c-width', str(MAC_C),
                    '--product-bit', str(MAC_BIT), '--output-index', '0', '--model', 'simple',
                    '--recovery-rounds', '0', '--jobs', '1', '--cpus', '1',
                    '--assume', 'a:0=1', '--no-cert', '--out', out]
            p = run_cli(args)
            self.assertNotEqual(p.returncode, 0)
            status = json.loads((out / 'status.json').read_text())
            self.assertEqual(status['cofactor_terminal'], 'unclosed')

    @unittest.skipUnless(LEAN_READY, 'Lean toolchain unavailable')
    def test_prefixed_conditional_theorem_audits(self):
        # A non-empty --module-prefix must flow through every generated module
        # reference (the transfer top used to hardcode AffinityEngine.* names).
        with TemporaryDirectory(dir='/tmp') as d:
            aig = scenario_b_mac_raw(d)
            out = Path(d) / 'out'
            args = [aig, '--a-width', str(MAC_A), '--b-width', str(MAC_B), '--c-width', str(MAC_C),
                    '--product-bit', str(MAC_BIT), '--output-index', '0', '--model', 'simple',
                    '--recovery-rounds', '0', '--jobs', '1', '--cpus', '1',
                    '--assume', 'a:0=0', '--module-prefix', 'Pool', '--out', out]
            p = run_cli(args, env=LEAN_PATHS)
            self.assertEqual(p.returncode, 0, p.stderr[-3000:])
            status = json.loads((out / 'status.json').read_text())
            self.assertEqual(status['lean_end_to_end'], 'audited')
            self.assertEqual(status['audit_theorem'],
                             'AffinityEngine.Pool.End2EndAssuming.macAssuming')

    def test_signed_assume_does_not_prove_an_unsigned_netlist(self):
        # --assume x signed is supported now, but signing an unsigned netlist is
        # not silently accepted: the cofactor search stays unclosed.
        with TemporaryDirectory(dir='/tmp') as d:
            aig = scenario_b_raw(d)
            out = Path(d) / 'out'
            p = run_cli([*self._base(aig), '--signed-a', '--assume', 'a:0=0', '--no-cert', '--out', out])
            self.assertNotEqual(p.returncode, 0)
            self.assertNotEqual(json.loads((out / 'status.json').read_text())['cofactor_terminal'],
                                'screened')

    @unittest.skipUnless(LEAN_READY and SIGNED_ASSUME,
                         'set AE_SIGNED_ASSUME=1 for the signed conditional audits')
    def test_signed_mult_assuming_audits(self):
        for sa, sb, flags in ((True, True, ['--signed-a', '--signed-b']),
                              (True, False, ['--signed-a']),
                              (False, True, ['--signed-b'])):
            with self.subTest(signed_a=sa, signed_b=sb):
                with TemporaryDirectory(dir='/tmp') as d:
                    aig = scenario_b_signed_mult_raw(d, sa, sb)
                    out = Path(d) / 'out'
                    p = run_cli([aig, '--a-width', '2', '--b-width', '2',
                                 '--product-bit', str(SIGNED_BIT), '--output-index', '0',
                                 '--model', 'simple', '--recovery-rounds', '0',
                                 '--jobs', '1', '--cpus', '1', *flags,
                                 '--assume', 'a:0=0', '--out', out], env=LEAN_PATHS)
                    self.assertEqual(p.returncode, 0, p.stderr[-3000:])
                    status = json.loads((out / 'status.json').read_text())
                    self.assertEqual(status['lean_end_to_end'], 'audited')
                    self.assertTrue(status['audit_theorem'].endswith('multAssuming'))

    @unittest.skipUnless(LEAN_READY and SIGNED_ASSUME,
                         'set AE_SIGNED_ASSUME=1 for the signed conditional audits')
    def test_signed_sign_bit_assuming_audits(self):
        for val, poison in ((0, pi_literal(1)), (1, pi_literal(1) ^ 1)):
            with self.subTest(a1=val):
                with TemporaryDirectory(dir='/tmp') as d:
                    aig = scenario_b_signed_mult_raw(d, poison=poison)
                    out = Path(d) / 'out'
                    p = run_cli([aig, '--a-width', '2', '--b-width', '2',
                                 '--product-bit', str(SIGNED_BIT), '--output-index', '0',
                                 '--model', 'simple', '--recovery-rounds', '0',
                                 '--jobs', '1', '--cpus', '1', '--signed-a', '--signed-b',
                                 '--assume', f'a:1={val}', '--out', out], env=LEAN_PATHS)
                    self.assertEqual(p.returncode, 0, p.stderr[-3000:])
                    self.assertEqual(json.loads((out / 'status.json').read_text())['lean_end_to_end'],
                                     'audited')

    @unittest.skipUnless(LEAN_READY and SIGNED_ASSUME,
                         'set AE_SIGNED_ASSUME=1 for the signed conditional audits')
    def test_signed_mac_assuming_audits(self):
        with TemporaryDirectory(dir='/tmp') as d:
            aig = scenario_b_signed_mac_raw(d)
            out = Path(d) / 'out'
            p = run_cli([aig, '--a-width', '2', '--b-width', '2', '--c-width', '2',
                         '--product-bit', str(SIGNED_MAC_BIT), '--output-index', '0',
                         '--model', 'simple', '--recovery-rounds', '0',
                         '--jobs', '1', '--cpus', '1',
                         '--signed-a', '--signed-b', '--signed-c',
                         '--assume', 'a:0=0', '--out', out], env=LEAN_PATHS)
            self.assertEqual(p.returncode, 0, p.stderr[-3000:])
            status = json.loads((out / 'status.json').read_text())
            self.assertEqual(status['lean_end_to_end'], 'audited')
            self.assertTrue(status['audit_theorem'].endswith('macAssuming'))

    @unittest.skipUnless(LEAN_READY and SIGNED_ASSUME,
                         'set AE_SIGNED_ASSUME=1 for the signed conditional audits')
    def test_signed_mac_c_bit_assuming_audits(self):
        for cbit in ('c:0=0', 'c:0=1', 'c:1=0', 'c:1=1'):
            with self.subTest(c=cbit):
                with TemporaryDirectory(dir='/tmp') as d:
                    aig = scenario_b_signed_mac_raw(d)
                    out = Path(d) / 'out'
                    p = run_cli([aig, '--a-width', '2', '--b-width', '2', '--c-width', '2',
                                 '--product-bit', str(SIGNED_MAC_BIT), '--output-index', '0',
                                 '--model', 'simple', '--recovery-rounds', '0',
                                 '--jobs', '1', '--cpus', '1',
                                 '--signed-a', '--signed-b', '--signed-c',
                                 '--assume', 'a:0=0', '--assume', cbit, '--out', out],
                                env=LEAN_PATHS)
                    self.assertEqual(p.returncode, 0, p.stderr[-3000:])
                    status = json.loads((out / 'status.json').read_text())
                    self.assertEqual(status['lean_end_to_end'], 'audited')
                    self.assertTrue(status['audit_theorem'].endswith('macAssuming'))

    @unittest.skipUnless(LEAN_READY and SIGNED_ASSUME,
                         'set AE_SIGNED_ASSUME=1 for the signed conditional audits')
    def test_signed_conditional_swap_audits(self):
        # A wide, B narrow: the signed Booth search selects swap=True; the
        # conditional top must transport the exchanged recoder/data roles.  Cover
        # the swapped *mixed* signedness cases (A-only / B-only signed) as well as
        # both signed, so the repository test matches the implementation's
        # verified mixed-swap coverage.
        for sa, sb, flags in ((True, True, ['--signed-a', '--signed-b']),
                              (True, False, ['--signed-a']),
                              (False, True, ['--signed-b'])):
            with self.subTest(signed_a=sa, signed_b=sb):
                with TemporaryDirectory(dir='/tmp') as d:
                    aig = scenario_b_signed_swap_raw(d, sa, sb)
                    out = Path(d) / 'out'
                    p = run_cli([aig, '--a-width', '4', '--b-width', '1', '--product-bit', '4',
                                 '--output-index', '0', '--model', 'radix4', '--recovery-rounds', '0',
                                 '--jobs', '1', '--cpus', '1', *flags,
                                 '--assume', 'a:0=0', '--out', out], env=LEAN_PATHS)
                    self.assertEqual(p.returncode, 0, p.stderr[-3000:])
                    summary = json.loads((out / 'search' / 'frontier' / 'summary.json').read_text())
                    self.assertTrue(summary['swap_operands'], 'the signed search must select swap=True')
                    status = json.loads((out / 'status.json').read_text())
                    self.assertEqual(status['lean_end_to_end'], 'audited')
                    self.assertTrue(status['audit_theorem'].endswith('multAssuming'))

    def test_signed_wrong_assumption_is_rejected(self):
        with TemporaryDirectory(dir='/tmp') as d:
            aig = scenario_b_signed_mult_raw(d)
            out = Path(d) / 'out'
            p = run_cli([aig, '--a-width', '2', '--b-width', '2',
                         '--product-bit', str(SIGNED_BIT), '--output-index', '0',
                         '--model', 'simple', '--recovery-rounds', '0',
                         '--jobs', '1', '--cpus', '1', '--signed-a', '--signed-b',
                         '--assume', 'a:0=1', '--no-cert', '--out', out])
            self.assertNotEqual(p.returncode, 0)
            self.assertEqual(json.loads((out / 'status.json').read_text())['cofactor_terminal'],
                             'unclosed')

    @unittest.skipUnless(LEAN_READY, 'Lean toolchain unavailable')
    def test_two_assumption_theorem_audits(self):
        with TemporaryDirectory(dir='/tmp') as d:
            aig = scenario_b_raw_two(d)
            out = Path(d) / 'out'
            p = run_cli([*self._base(aig), '--assume', 'a:0=0', '--assume', 'b:0=1', '--out', out],
                        env=LEAN_PATHS)
            self.assertEqual(p.returncode, 0, p.stderr[-3000:])
            status = json.loads((out / 'status.json').read_text())
            self.assertEqual(status['lean_end_to_end'], 'audited')
            self.assertTrue(status['audit_theorem'].endswith('multAssuming'))

    @unittest.skipUnless(LEAN_READY, 'Lean toolchain unavailable')
    def test_resume_rejects_mixed_assumption(self):
        with TemporaryDirectory(dir='/tmp') as d:
            aig = scenario_b_raw(d)
            out = Path(d) / 'out'
            self.assertEqual(run_cli([*self._base(aig), '--assume', 'a:0=0', '--out', out],
                                     env=LEAN_PATHS).returncode, 0)
            before = sorted(out.glob('lean-rebuild-*'))
            p = run_cli([*self._base(aig), '--assume', 'a:0=1', '--resume-lean', '--out', out],
                        env=LEAN_PATHS)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn('do not match the saved search', p.stderr)
            self.assertEqual(sorted(out.glob('lean-rebuild-*')), before)


if __name__ == '__main__':
    unittest.main()
