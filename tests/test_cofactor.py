"""Scenario B cofactor front-end semantics (B-PR1).

PRE-F1 DESIGN DRAFT.  This file pins the interface the B line will implement
and stays dormant (skipped) until ``search/cofactor.py`` and
``search/assumed_spec.py`` exist, so the legacy / scenario-A unit suite keeps
passing before F1.  It must not be committed before B-PR1.

Proposed B-PR1 API (the contract these tests pin):

``cofactor.build_cofactor(n, gates, outputs, pi_values) -> (cof_gates, cof_outputs)``
    Tie the 0-based primary inputs named by ``pi_values`` (``{pi_index: 0|1}``)
    to constants, rebuild the affected cone by topological constant propagation,
    and append it so the original gate prefix is preserved verbatim:
    ``cof_gates[:len(gates)] == gates`` and ``n`` is unchanged (dangling PIs
    retained).  This makes ``prefixCheck original cofactor`` true.

``assumed_spec.forced_pi_values(base, picks) -> {pi_index: 0|1}``
    Map ``picks`` (``(operand, bit, value)`` tuples or ``OP:BIT=VAL`` strings) to
    physical primary inputs through ``base``.  Assumed bits must be ``pi``
    sources of some operand; a constant bit, an unknown operand, an out-of-range
    bit, a value other than 0/1, and duplicate/contradictory positions are all
    rejected.

``assumed_spec.AssumedSpec``
    ``{base: InputSpec, picks, raw_sha256, cofactor_sha256}`` with canonical
    JSON and ``assumption_sha256``; strict loader rejecting unknown fields and
    duplicate JSON keys.
"""
from itertools import product
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from aigio import Builder, read
from booth_candidates import signed_eval
from booth_splice import make_rows, reference
from input_spec import legacy_unsigned, pi_literal

try:
    import cofactor
    import assumed_spec
    HAVE_B = True
except ImportError:  # B-PR1 not landed yet (pre-F1)
    cofactor = None
    assumed_spec = None
    HAVE_B = False


A_WIDTH, B_WIDTH = 4, 3
N = A_WIDTH + B_WIDTH
BIT = 5
REPO = Path(__file__).resolve().parents[1]
RUNNER = REPO / 'search' / 'run_with_lean.py'
CLI_READY = HAVE_B and RUNNER.is_file() and '--assume' in RUNNER.read_text()


def eval_lit(n, gates, lit, assignment):
    """Evaluate one AIG literal under a full ``[b0..b_{n-1}]`` assignment."""
    v = signed_eval(n, gates, list(assignment), 1)
    return v[lit // 2] ^ (lit & 1)


def simple_product(a_width=A_WIDTH, b_width=B_WIDTH):
    """A raw simple-model ``A*B`` graph: returns (spec, n, gates, outputs)."""
    spec = legacy_unsigned(a_width, b_width, BIT, 0)
    n = a_width + b_width
    b = Builder(n)
    rows = make_rows(b, spec, False, (), 'simple')
    outputs = reference(b, spec, rows, n, {}, 'simple')
    return spec, n, b.gates, outputs


@unittest.skipUnless(HAVE_B, 'line B cofactor/assumed_spec not landed yet (pre-F1)')
class CofactorSemanticsTest(unittest.TestCase):
    def test_cofactor_equals_raw_with_picks_forced(self):
        spec, n, gates, outputs = simple_product()
        picks = [('a', 0, 0), ('b', 2, 1)]
        pi_values = assumed_spec.forced_pi_values(spec, picks)
        cof_gates, cof_outputs = cofactor.build_cofactor(n, gates, outputs, pi_values)
        for assign in product((0, 1), repeat=n):
            forced = list(assign)
            for index, value in pi_values.items():
                forced[index] = value
            raw = eval_lit(n, gates, outputs[0], forced)
            cof = eval_lit(n, cof_gates, cof_outputs[0], assign)
            self.assertEqual(cof, raw, msg=f'assignment {assign}')

    def test_prefix_is_preserved(self):
        _, n, gates, outputs = simple_product()
        pi_values = assumed_spec.forced_pi_values(
            legacy_unsigned(A_WIDTH, B_WIDTH, BIT, 0), [('a', 0, 0)])
        cof_gates, cof_outputs = cofactor.build_cofactor(n, gates, outputs, pi_values)
        self.assertGreaterEqual(len(cof_gates), len(gates))
        self.assertEqual(cof_gates[:len(gates)], gates)
        self.assertEqual(len(cof_outputs), len(outputs))
        # encode/read roundtrip keeps n and the prefix
        with TemporaryDirectory() as d:
            path = Path(d) / 'cofactor.aig'
            path.write_bytes(builder_for(n, cof_gates).encode(cof_outputs))
            rn, rg, _ = read(path)
        self.assertEqual(rn, n)
        self.assertEqual(rg[:len(gates)], gates)

    def test_picked_inputs_are_dangling_in_the_cofactor(self):
        _, n, gates, outputs = simple_product()
        picks = [('a', 0, 0)]
        pi_values = assumed_spec.forced_pi_values(legacy_unsigned(A_WIDTH, B_WIDTH, BIT, 0), picks)
        cof_gates, cof_outputs = cofactor.build_cofactor(n, gates, outputs, pi_values)
        for index in pi_values:
            for assign in product((0, 1), repeat=n):
                other = list(assign)
                other[index] ^= 1
                self.assertEqual(eval_lit(n, cof_gates, cof_outputs[0], assign),
                                 eval_lit(n, cof_gates, cof_outputs[0], other),
                                 msg=f'tied input {index} still depends on its value')

    def test_cofactor_folds_inverted_tied_input(self):
        # AND(a:0, NOT a:1) with a:1 tied to 1 must fold to the constant 0,
        # including the inverted literal of the tied input.
        n = 2
        b = Builder(n)
        gate = b.land(2, 5)                      # pi_literal(0)=2, pi_literal(1)^1=5
        cof_gates, cof_outputs = cofactor.build_cofactor(n, b.gates, [gate], {1: 1})
        for value in (0, 1):
            self.assertEqual(eval_lit(n, cof_gates, cof_outputs[0], [value, 1]), 0)
            self.assertEqual(eval_lit(n, b.gates, gate, [value, 1]), 0)

    def test_flipping_a_picked_tie_changes_nothing_in_cofactor(self):
        # A cofactor at value 0 and at value 1 are independent graphs; the point
        # of the previous test is that *within* one cofactor the tied PI is gone.
        _, n, gates, outputs = simple_product()
        spec = legacy_unsigned(A_WIDTH, B_WIDTH, BIT, 0)
        for value in (0, 1):
            pi_values = assumed_spec.forced_pi_values(spec, [('a', 0, value)])
            cof_gates, _ = cofactor.build_cofactor(n, gates, outputs, pi_values)
            self.assertEqual(cof_gates[:len(gates)], gates)


@unittest.skipUnless(HAVE_B, 'line B cofactor/assumed_spec not landed yet (pre-F1)')
class ForcedPiValuesTest(unittest.TestCase):
    def test_forced_values_map_operand_bits_to_pis(self):
        spec = legacy_unsigned(A_WIDTH, B_WIDTH, BIT, 0)
        self.assertEqual(assumed_spec.forced_pi_values(spec, ['a:0=0', 'b:2=1']),
                         {0: 0, A_WIDTH + 2: 1})

    def test_unknown_operand_rejected(self):
        spec = legacy_unsigned(A_WIDTH, B_WIDTH, BIT, 0)
        with self.assertRaises(ValueError):
            assumed_spec.forced_pi_values(spec, ['c:0=1'])

    def test_out_of_range_bit_rejected(self):
        spec = legacy_unsigned(A_WIDTH, B_WIDTH, BIT, 0)
        with self.assertRaises(ValueError):
            assumed_spec.forced_pi_values(spec, [('a', A_WIDTH, 0)])

    def test_conflicting_picks_rejected(self):
        spec = legacy_unsigned(A_WIDTH, B_WIDTH, BIT, 0)
        with self.assertRaises(ValueError):
            assumed_spec.forced_pi_values(spec, ['a:0=0', 'a:0=1'])

    def test_constant_bit_cannot_be_assumed(self):
        from input_spec import fixed_unsigned
        spec = fixed_unsigned(A_WIDTH, B_WIDTH, ['a:0=0'], result_bit=BIT, output_index=0)
        with self.assertRaises(ValueError):
            assumed_spec.forced_pi_values(spec, ['a:0=1'])


@unittest.skipUnless(HAVE_B, 'line B cofactor/assumed_spec not landed yet (pre-F1)')
class AssumedSpecTest(unittest.TestCase):
    def _spec(self):
        return assumed_spec.AssumedSpec(legacy_unsigned(A_WIDTH, B_WIDTH, BIT, 0),
                                        [('a', 0, 0)], raw_sha256='r', cofactor_sha256='c')

    def test_canonical_roundtrip_is_stable(self):
        spec = self._spec()
        self.assertEqual(spec.canonical_json(), assumed_spec.AssumedSpec.from_obj(
            json.loads(spec.canonical_json())).canonical_json())

    def test_assumption_hash_binds_picks_and_hashes(self):
        base = legacy_unsigned(A_WIDTH, B_WIDTH, BIT, 0)
        a = assumed_spec.AssumedSpec(base, [('a', 0, 0)], raw_sha256='r', cofactor_sha256='c')
        b = assumed_spec.AssumedSpec(base, [('a', 0, 1)], raw_sha256='r', cofactor_sha256='c')
        self.assertNotEqual(a.assumption_sha256(), b.assumption_sha256())
        c = assumed_spec.AssumedSpec(base, [('a', 0, 0)], raw_sha256='r2', cofactor_sha256='c')
        self.assertNotEqual(a.assumption_sha256(), c.assumption_sha256())

    def test_strict_loader_rejects_unknown_fields(self):
        spec = self._spec()
        obj = json.loads(spec.canonical_json())
        obj['good'] = []
        with TemporaryDirectory() as d:
            path = Path(d) / 'assumption.json'
            path.write_text(json.dumps(obj))
            with self.assertRaises(ValueError):
                assumed_spec.load_assumed_spec(path)

    def test_strict_loader_rejects_duplicate_keys(self):
        with TemporaryDirectory() as d:
            path = Path(d) / 'assumption.json'
            path.write_text('{"base": {}, "base": {}, "picks": []}')
            with self.assertRaises(ValueError):
                assumed_spec.load_assumed_spec(path)


def builder_for(n, gates):
    """A ``Builder`` whose canon reproduces ``gates`` ids (mirrors booth_splice.run)."""
    b = Builder(n)
    b.gates = list(gates)
    b.canon = {g: 2 * (n + i + 1) for i, g in enumerate(gates)}
    return b


def scenario_b_raw(folder):
    """``raw = product_bit ⊕ a:0``: matches the product only when ``a:0 = 0``."""
    spec = legacy_unsigned(A_WIDTH, B_WIDTH, BIT, 0)
    b = Builder(N)
    rows = make_rows(b, spec, False, (), 'simple')
    outputs = reference(b, spec, rows, N, {}, 'simple')
    poisoned = b.lxor(outputs[BIT], pi_literal(0))
    path = Path(folder) / 'scenario-b.aig'
    path.write_bytes(b.encode([poisoned]))
    return path


def run_cli(args):
    return subprocess.run([sys.executable, str(RUNNER), *[str(x) for x in args]],
                          cwd=str(REPO), capture_output=True, text=True)


@unittest.skipUnless(CLI_READY, 'scenario B --assume CLI not landed yet')
class AssumedCliTest(unittest.TestCase):
    def _base(self, aig):
        return [aig, '--a-width', str(A_WIDTH), '--b-width', str(B_WIDTH),
                '--product-bit', str(BIT), '--output-index', '0', '--model', 'simple',
                '--recovery-rounds', '0']

    def test_assume_run_closes_on_the_cofactor(self):
        with TemporaryDirectory(dir='/tmp') as d:
            aig = scenario_b_raw(d)
            out = Path(d) / 'out'
            p = run_cli([*self._base(aig), '--assume', 'a:0=0', '--no-cert', '--out', out, '--jobs', '1'])
            self.assertEqual(p.returncode, 0, p.stderr[-2000:])
            status = json.loads((out / 'status.json').read_text())
            self.assertEqual(status['scenario'], 'B')
            self.assertEqual(status['cofactor_terminal'], 'screened')
            # B-PR1 has no conditional certificate yet: never claim 'screened'.
            self.assertEqual(status['external_terminal'], 'conditional_frontend_only')
            self.assertEqual(status['lean_end_to_end'], 'skipped_no_cert')

    def test_wrong_assumption_is_unclosed(self):
        with TemporaryDirectory(dir='/tmp') as d:
            aig = scenario_b_raw(d)
            out = Path(d) / 'out'
            p = run_cli([*self._base(aig), '--assume', 'a:0=1', '--no-cert', '--out', out, '--jobs', '1'])
            self.assertNotEqual(p.returncode, 0)
            status = json.loads((out / 'status.json').read_text())
            self.assertEqual(status['cofactor_terminal'], 'unclosed')

    def test_manifest_carries_dual_hash_and_cofactor_identity(self):
        with TemporaryDirectory(dir='/tmp') as d:
            aig = scenario_b_raw(d)
            out = Path(d) / 'out'
            p = run_cli([*self._base(aig), '--assume', 'a:0=0', '--no-cert', '--out', out, '--jobs', '1'])
            self.assertEqual(p.returncode, 0, p.stderr[-2000:])
            status = json.loads((out / 'status.json').read_text())
            self.assertEqual(status['raw_sha256'], hashlib.sha256(aig.read_bytes()).hexdigest())
            self.assertIn('assumption_sha256', status)
            self.assertEqual(status['cofactor']['raw_sha256'], status['cofactor_sha256'])
            self.assertEqual(status['assumption']['base']['output_index'], 0)

    def test_fixed_and_assume_is_rejected_at_parse_time(self):
        # The fixed+assumed sparse layout is deferred; it is rejected at parse
        # time regardless of --no-cert (W11 aligned the behaviour with the docs).
        with TemporaryDirectory(dir='/tmp') as d:
            aig = scenario_b_raw(d)
            out = Path(d) / 'out'
            p = run_cli([*self._base(aig), '--fixed', 'a:0=0', '--assume', 'a:0=0',
                         '--no-cert', '--out', out])
            self.assertNotEqual(p.returncode, 0)
            self.assertIn('cannot be combined', p.stderr)

    def test_signed_assume_does_not_prove_an_unsigned_netlist(self):
        # --assume x signed is supported now, but signing an unsigned netlist is
        # never silently accepted: the cofactor search stays unclosed (no false
        # certificate), so the run still fails.
        with TemporaryDirectory(dir='/tmp') as d:
            aig = scenario_b_raw(d)
            out = Path(d) / 'out'
            p = run_cli([*self._base(aig), '--signed-a', '--assume', 'a:0=0', '--no-cert', '--out', out])
            self.assertNotEqual(p.returncode, 0)
            status = json.loads((out / 'status.json').read_text())
            self.assertNotEqual(status['cofactor_terminal'], 'screened')


if __name__ == '__main__':
    unittest.main()
