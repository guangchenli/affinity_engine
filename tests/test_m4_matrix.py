"""M4 three-layer necessary-combination matrix (M4 P7, plan section 10.1).

The model layer checks the *actual corpus netlists* against the InputSpec oracle
(never against ``make_rows``, the construction under test).  The layout layer
checks fixed/sparse operands and addend sign handling through the InputSpec.  The
certificate layer (opt-in via ``AE_M4_CERT=1``) runs a certified case and audits
the manifest/index with the F2 validator.  The signed-wide and cross-term cases
pin the M4 arithmetic the reference must eventually close.
"""
import os
import sys
import unittest
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / 'search'))

from aigio import read  # noqa: E402
from booth_candidates import signed_eval  # noqa: E402
from input_spec import (BitSource, InputSpec, Operand, fixed_unsigned, legacy_unsigned,  # noqa: E402
                        mac_signed, mac_unsigned, operand_value, result_bit_value,
                        result_value, signed_mult, signed_value)

MAC_SMALL = REPO / 'examples/mac/mac-u-2x3-c4.aig'
MAC_4X4 = REPO / 'examples/mac/mac-u-4x4-c8.aig'
SIGNED_4X4 = REPO / 'examples/signed_multipliers/signed-genmul_4x4_signed.aig'


def _vectors(n):
    """One bitmask per primary input over all 2**n assignments (LSB-first)."""
    vectors = [0] * n
    for s in range(1 << n):
        for i in range(n):
            vectors[i] |= ((s >> i) & 1) << s
    return vectors


def _expected_masks(spec, n, bound):
    vectors = _vectors(n)
    masks = [0] * bound
    for s in range(1 << n):
        assignment = {i: (vectors[i] >> s) & 1 for i in range(n)}
        value = result_value(spec, assignment)
        for k in range(bound):
            masks[k] |= ((value >> k) & 1) << s
    return masks


class CorpusModelLayerTest(unittest.TestCase):
    """Exhaustive AIG-vs-InputSpec oracle over the real corpus netlists."""

    def check(self, path, spec, bound):
        n, gates, outputs = read(path)
        self.assertEqual(n, sum(op.width for op in spec.operands()))
        vectors = _vectors(n)
        mask = (1 << (1 << n)) - 1
        values = signed_eval(n, gates, vectors, mask)
        observed = [values[lit // 2] ^ (mask if lit & 1 else 0) for lit in outputs]
        expected = _expected_masks(spec, n, bound)
        self.assertEqual(observed[:bound], expected[:bound])

    def test_unsigned_mac_small(self):
        # a=2,b=3,c=4 -> 9 inputs, result_width 6
        spec = mac_unsigned(2, 3, 4, 0, 0)
        self.check(MAC_SMALL, spec, spec.result_width)

    def test_unsigned_mac_4x4(self):
        # 16 inputs -> 65536 assignments, bit-parallel
        spec = mac_unsigned(4, 4, 8, 0, 0)
        self.check(MAC_4X4, spec, spec.result_width)

    def test_signed_product_4x4(self):
        spec = signed_mult(4, 4, True, True, 0, 0)
        self.check(SIGNED_4X4, spec, spec.result_width)


class SignedWideCounterexampleTest(unittest.TestCase):
    """The G1 counterexample family the M4 cross term must fix."""

    def test_minus_one_squared_wide(self):
        # 2x2 both-signed A=B=11 (-1), C=0, W=5: correct result is 1.
        spec = InputSpec(Operand.tied(2, True, 0b11), Operand.tied(2, True, 0b11),
                         None, 5, 0, 0)
        assignment = {}
        self.assertEqual(result_value(spec, assignment), 1)
        # the missing cross term folds to -15 == 17 mod 32, wrong at bit 4
        missing_cross = (3 * 3) - 4 * 1 * 3 - 4 * 1 * 3
        self.assertEqual(missing_cross % 32, 17)
        self.assertEqual(((missing_cross % 32) >> 4) & 1, 1)  # wrong
        self.assertEqual((result_value(spec, assignment) >> 4) & 1, 0)  # correct

    def test_minneg_times_minneg(self):
        spec = signed_mult(3, 3, True, True, 5, 0)
        assignment = {i: (0b100 >> i) & 1 for i in range(3)}          # A = -4
        assignment.update({3 + i: (0b100 >> i) & 1 for i in range(3)})  # B = -4
        self.assertEqual(result_value(spec, assignment), (16) % 64)

    def test_mixed_and_c_only_signed_are_distinct_values(self):
        self.assertEqual(signed_value(0b101, 3), -3)
        self.assertEqual(signed_value(0b011, 3), 3)
        c_only = mac_signed(3, 3, 3, False, False, 0, 0, signed_c=True)
        self.assertTrue(c_only.any_signed())
        self.assertFalse(mac_signed(3, 3, 3, False, False, 0, 0).any_signed())


class LayoutLayerTest(unittest.TestCase):
    def test_tied_bits_are_constants_not_primary_inputs(self):
        spec = fixed_unsigned(4, 3, ['a:0=0', 'a:3=1'], None, 5, 5, 'keep')
        self.assertEqual(spec.a.bits[0], BitSource.const(0))
        self.assertEqual(spec.a.bits[3], BitSource.const(1))
        self.assertEqual(spec.a.pu_literal(0), 0)   # not a PI literal
        self.assertEqual(spec.a.pu_literal(3), 1)

    def test_compact_layout_renumbers_only_free_inputs(self):
        spec = fixed_unsigned(3, 2, ['a:0=0'], None, 4, 4, 'compact')
        free = [b.index for op in spec.operands() for b in op.bits if b.kind == 'pi']
        self.assertEqual(free, list(range(len(free))))

    def test_flipping_a_fixed_bit_changes_the_identity(self):
        a = fixed_unsigned(4, 3, ['a:0=0'], None, 5, 5, 'keep')
        b = fixed_unsigned(4, 3, ['a:0=1'], None, 5, 5, 'keep')
        self.assertNotEqual(a.spec_sha256(), b.spec_sha256())

    def test_fixed_bits_cannot_be_assumed(self):
        from assumed_spec import forced_pi_values
        spec = fixed_unsigned(4, 3, ['a:0=0'], None, 5, 5, 'keep')
        with self.assertRaises(ValueError):
            forced_pi_values(spec, ['a:0=1'])

    def test_addend_signed_flag_keeps_the_identity_distinct(self):
        unsigned_c = mac_signed(3, 3, 3, False, False, 0, 0, signed_c=False)
        signed_c = mac_signed(3, 3, 3, False, False, 0, 0, signed_c=True)
        self.assertNotEqual(unsigned_c.spec_sha256(), signed_c.spec_sha256())


class CertificateLayerTest(unittest.TestCase):
    @unittest.skipUnless(os.environ.get('AE_M4_CERT') == '1',
                         'set AE_M4_CERT=1 for the certified certificate layer')
    def test_representative_certificate_audits(self):
        import json
        import shutil
        import subprocess
        import tempfile
        sys.path.insert(0, str(HERE / 'schema'))
        import validator as V
        cadical = os.environ.get('CADICAL') or shutil.which('cadical')
        if cadical is None:
            self.skipTest('cadical is not available')
        base = Path(tempfile.mkdtemp(prefix='ae-m4-cert-', dir='/tmp'))
        try:
            env = dict(os.environ, PYTHONPATH=str(REPO / 'search') + os.pathsep + str(REPO))
            cmd = [sys.executable, str(REPO / 'search/run_with_lean.py'), str(SIGNED_4X4),
                   '--a-width', '4', '--b-width', '4', '--output-index', '7', '--product-bit', '7',
                   '--signed-a', '--signed-b', '--model', 'simple', '--out', str(base / 'out'),
                   '--jobs', '1', '--cpus', '1']
            proc = subprocess.run(cmd, cwd=str(REPO), env=env, capture_output=True, text=True,
                                  timeout=1800)
            if proc.returncode != 0:
                # A certified run that does not close is a real failure, not a
                # skip: only missing tools/cadical may skip (handled above).
                self.fail(f'certified run did not close (rc={proc.returncode}): '
                          f'{proc.stderr[-800:]}')
            V.validate_status(json.loads((base / 'out/status.json').read_text()),
                              raw_sha256=V.sha256_file(SIGNED_4X4))
            manifest = json.loads((base / 'out/proof-source/build-manifest.json').read_text())
            V.validate_document('build-manifest', manifest)
            V.validate_document('audit-index',
                                json.loads((base / 'out/lean-audit/index.json').read_text()),
                                manifest=manifest)
        finally:
            shutil.rmtree(base, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
