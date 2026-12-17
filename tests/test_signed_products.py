"""Signed partial-product reference: model-level exhaustive checks (line A / A-PR1).

These model-level tests verify the *reference construction* independently of the
search closing, so a stalled search can never mask a wrong signed arithmetic.
The expected value is always derived through ``input_spec.result_value`` (the
two's-complement interpretation) and never a hand-written formula.
"""
import json
import subprocess
import sys
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from aigio import Builder
from booth_candidates import bits, signed_eval
from booth_splice import make_rows, parity_vector, reference
from input_spec import (legacy_unsigned, signed_mult, mac_signed, result_value,
                        operand_roles, operand_value)
from partial_product_model import MODELS, STRIDE, row_count, row_layout

REPO = Path(__file__).resolve().parents[1]
SIGNED_AIG = REPO / 'examples' / 'signed_multipliers' / 'signed-genmul_4x4_signed.aig'
SEARCH = REPO / 'search'


def assignments_for(spec):
    indices = spec.pi_indices()
    return [dict(zip(indices, bitsv)) for bitsv in product((0, 1), repeat=len(indices))]


class SignedSimpleReferenceTest(unittest.TestCase):
    def test_signed_simple_products_all_signedness_swap_and_math_sign(self):
        widths = 4, 3
        n = sum(widths)
        for signed_a, signed_b, swapped, negative_digits in product(
                (False, True), (False, True), (False, True), (False, True)):
            with self.subTest(signed_a=signed_a, signed_b=signed_b, swapped=swapped,
                              negative_digits=negative_digits):
                spec = signed_mult(*widths, signed_a, signed_b, 0, 0)
                bound = spec.result_width
                assignments = assignments_for(spec)
                points = [tuple(operand_value(op, a) for op in spec.operands())
                          for a in assignments]
                mask = (1 << len(assignments)) - 1
                expected = [sum(((result_value(spec, a) >> k) & 1) << s
                                for s, a in enumerate(assignments)) for k in range(bound)]
                builder = Builder(n)
                math_rows = range(bound) if negative_digits else ()
                rows = make_rows(builder, spec, swapped, math_rows, 'simple')
                outputs = reference(builder, spec, rows, bound, {}, 'simple', swapped)
                values = signed_eval(n, builder.gates, parity_vector(spec, points, n), mask)
                observed = [values[l // 2] ^ (mask if l & 1 else 0) for l in outputs]
                self.assertEqual(observed, expected)

    def test_signed_booth_products_all_models_swap_and_math_sign(self):
        booth_models = ('radix8', 'radix4', 'radix2')
        widths = 5, 4
        n = sum(widths)
        for model in booth_models:
            for signed_a, signed_b, swapped, negative_digits in product(
                    (False, True), (False, True), (False, True), (False, True)):
                with self.subTest(model=model, signed_a=signed_a, signed_b=signed_b,
                                  swapped=swapped, negative_digits=negative_digits):
                    spec = signed_mult(*widths, signed_a, signed_b, 0, 0)
                    bound = spec.result_width
                    assignments = assignments_for(spec)
                    points = [tuple(operand_value(op, a) for op in spec.operands())
                              for a in assignments]
                    mask = (1 << len(assignments)) - 1
                    expected = [sum(((result_value(spec, a) >> k) & 1) << s
                                    for s, a in enumerate(assignments)) for k in range(bound)]
                    builder = Builder(n)
                    math_rows = (range(len(row_layout(model, spec, swapped)))
                                 if negative_digits else ())
                    rows = make_rows(builder, spec, swapped, math_rows, model)
                    outputs = reference(builder, spec, rows, bound, {}, model, swapped)
                    values = signed_eval(n, builder.gates, parity_vector(spec, points, n), mask)
                    observed = [values[l // 2] ^ (mask if l & 1 else 0) for l in outputs]
                    self.assertEqual(observed, expected)

    def test_signed_booth_boundaries(self):
        # 1x1, stride-divisible widths and a short top row.
        for widths in ((1, 1), (6, 4), (3, 3), (7, 5)):
            for model in ('radix8', 'radix4', 'radix2'):
                spec = signed_mult(*widths, True, True, 0, 0)
                n = sum(widths)
                bound = spec.result_width
                assignments = assignments_for(spec)
                points = [tuple(operand_value(op, a) for op in spec.operands())
                          for a in assignments]
                mask = (1 << len(assignments)) - 1
                expected = [sum(((result_value(spec, a) >> k) & 1) << s
                                for s, a in enumerate(assignments)) for k in range(bound)]
                builder = Builder(n)
                rows = make_rows(builder, spec, False, (), model)
                outputs = reference(builder, spec, rows, bound, {}, model, False)
                values = signed_eval(n, builder.gates, parity_vector(spec, points, n), mask)
                observed = [values[l // 2] ^ (mask if l & 1 else 0) for l in outputs]
                self.assertEqual(observed, expected)

    def test_signed_square_extremes(self):
        self.check_signed_values(4, 4, (True, True), [
            (0, 0), (1, 0), (0, 1), (-1, 0), (0, -1), (-1, -1),
            (-8, -8), (7, 7), (-8, 7), (7, -8), (-1, 7), (7, -1),
        ])

    def test_one_bit_signed(self):
        self.check_signed_values(1, 1, (True, True), [(0, 0), (0, -1), (-1, 0), (-1, -1)])

    def test_mixed_signedness_rectangular(self):
        # B is signed 3-bit here, so its logical values stay in [-4, 3].
        self.check_signed_values(4, 3, (True, False), [(-8, 7), (-1, 0), (7, 7), (0, 3)])
        self.check_signed_values(4, 3, (False, True), [(15, -4), (0, -1), (8, 3)])

    def check_signed_values(self, a_width, b_width, signedness, pairs):
        signed_a, signed_b = signedness
        spec = signed_mult(a_width, b_width, signed_a, signed_b, 0, 0)
        n = a_width + b_width
        bound = spec.result_width
        for swapped in (False, True):
            # ``pack_operand_inputs`` encodes each logical value modulo the
            # operand width, so out-of-range signed values are not silently
            # accepted: the expected value below is derived from the same
            # packed assignment the reference is simulated against.
            vectors = parity_vector(spec, pairs, n)
            mask = (1 << len(pairs)) - 1
            expected = [0] * bound
            for k in range(bound):
                for s in range(len(pairs)):
                    assignment = {i: (vectors[i] >> s) & 1 for i in range(n)}
                    expected[k] |= ((result_value(spec, assignment) >> k) & 1) << s
            builder = Builder(n)
            rows = make_rows(builder, spec, swapped, (), 'simple')
            outputs = reference(builder, spec, rows, bound, {}, 'simple', swapped)
            values = signed_eval(n, builder.gates, vectors, mask)
            observed = [values[l // 2] ^ (mask if l & 1 else 0) for l in outputs]
            self.assertEqual(observed, expected)


class SignedRowLayoutTest(unittest.TestCase):
    def test_unsigned_row_layout_is_exactly_the_legacy_stride(self):
        for model in MODELS:
            for a_width, b_width in ((4, 3), (3, 4), (32, 32), (1, 1), (5, 7)):
                for swapped in (False, True):
                    with self.subTest(model=model, swapped=swapped):
                        spec = legacy_unsigned(a_width, b_width, 0, 0)
                        recoder, _ = operand_roles(spec, swapped)
                        self.assertEqual(
                            row_layout(model, spec, swapped),
                            [STRIDE[model] * j for j in range(row_count(model, recoder.width))])

    def test_signed_simple_appends_the_correction_rows(self):
        # For a 4x3 spec the recoder correction lands at shift 4 and the data
        # correction at shift 3 (their magnitudes are swapped relative to the
        # operand roles).
        cases = {
            (True, True): [4, 3],
            (True, False): [4],
            (False, True): [3],
            (False, False): [],
        }
        base = [0, 1, 2, 3]
        for signedness, tail in cases.items():
            with self.subTest(signedness=signedness):
                spec = signed_mult(4, 3, *signedness, 0, 0)
                self.assertEqual(row_layout('simple', spec, False), base + tail)

    def test_signed_swap_exchanges_the_correction_rows(self):
        spec = signed_mult(4, 3, True, True, 0, 0)
        self.assertEqual(row_layout('simple', spec, False), [0, 1, 2, 3, 4, 3])
        self.assertEqual(row_layout('simple', spec, True), [0, 1, 2, 3, 4])


class NegativeBitExtractionTest(unittest.TestCase):
    def test_bits_matches_explicit_twos_complement(self):
        values = [-1, -2, -8, 5, 7]
        for k in range(4):
            with self.subTest(k=k):
                self.assertEqual(bits(None, values, k),
                                 sum((((v % 16) >> k) & 1) << j for j, v in enumerate(values)))


class SignedAdapterTest(unittest.TestCase):
    def test_signed_mult_reserves_a_full_product_width(self):
        spec = signed_mult(4, 3, True, False, 6, 0)
        self.assertEqual(spec.result_width, 7)
        self.assertTrue(spec.a.signed)
        self.assertFalse(spec.b.signed)
        self.assertIsNone(spec.c)

    def test_mac_signed_builds_a_wider_addend_spec(self):
        spec = mac_signed(4, 3, 4, True, True, 6, 0)
        self.assertEqual(spec.result_width, max(7, 4) + 1)
        self.assertIsNotNone(spec.c)

    def test_lean_signed_operand_word_is_the_zero_extended_data_word(self):
        from input_spec import lean_signed_operand_word, lean_operand_word
        spec = signed_mult(4, 3, True, True, 0, 0)
        self.assertEqual(lean_signed_operand_word(spec.a), lean_operand_word(spec.a))
        self.assertEqual(lean_signed_operand_word(spec.b), lean_operand_word(spec.b))


class _GuardParser:
    """Minimal argparse-like surface so the parse-time guard can be unit tested."""

    def __init__(self):
        self.messages = []

    def error(self, message):
        self.messages.append(message)
        raise SystemExit(2)


class SignedGuardTest(unittest.TestCase):
    def guard(self, **kwargs):
        from run_with_lean import reject_unsupported_signed
        parser = _GuardParser()
        try:
            reject_unsupported_signed(parser, **kwargs)
        except SystemExit:
            pass
        return parser.messages

    def run_runner(self, *extra):
        with TemporaryDirectory(dir='/tmp') as directory:
            out = str(Path(directory) / 'result')
            proc = subprocess.run(
                [sys.executable, str(REPO / 'search' / 'run_with_lean.py'), str(SIGNED_AIG),
                 '--out', out, '--a-width', '4', '--b-width', '4', *extra],
                cwd=str(REPO), capture_output=True, text=True)
            return proc

    def test_p2_capabilities_are_no_longer_rejected(self):
        # P2: signed C, signed MAC (wider result -> live cross term) and a signed
        # wide product are certified on contiguous operands; the guard must not
        # reject them anymore.
        for kwargs in (
                dict(signed_a=True, signed_b=True, has_c=False, signed_c=True),
                dict(signed_a=True, signed_b=True, has_c=True),
                dict(signed_a=False, signed_b=False, has_c=True, signed_c=True),
                dict(signed_a=True, signed_b=False, has_c=False,
                     a_width=4, b_width=4, result_width=9)):
            with self.subTest(kwargs=kwargs):
                self.assertEqual(self.guard(**kwargs), [])

    def test_signed_booth_is_allowed(self):
        proc = self.run_runner('--signed-a', '--signed-b', '--model', 'radix4', '--no-cert')
        self.assertNotIn('signed Booth is not available', proc.stderr)
        self.assertNotIn('only with --model simple', proc.stderr)

    def test_signed_sparse_is_still_rejected(self):
        # The fixed/sparse layout boundary is the M2 certificate boundary and
        # stays closed until P3.
        self.assertTrue(any('fixed or sparse' in m
                            for m in self.guard(signed_a=True, signed_b=True, has_c=False,
                                                sparse=True)))

    def test_c_only_signed_is_detected_by_any_signed(self):
        spec = mac_signed(4, 4, 4, False, False, 0, 0, signed_c=True)
        self.assertTrue(spec.any_signed())
        self.assertFalse(mac_signed(4, 4, 4, False, False, 0, 0).any_signed())


class SignedLeanTextTest(unittest.TestCase):
    def emit_inputspec(self, spec):
        with TemporaryDirectory(dir='/tmp') as directory:
            output = Path(directory) / 'InputSpec.lean'
            specfile = Path(directory) / 'spec.json'
            specfile.write_text(spec.canonical_json())
            subprocess.run([sys.executable, str(SEARCH / 'emit_math_join.py'), str(output),
                            '--input-spec', str(specfile), '--fresh-input-module', 'FreshRawInput',
                            '--product-bit', str(spec.result_bit), '--model', 'simple'],
                           check=True, capture_output=True, text=True)
            return output.read_text()

    def test_signed_simple_text_uses_wordS_productS_and_int_to_nat(self):
        source = self.emit_inputspec(signed_mult(4, 4, True, True, 4, 4))
        self.assertIn('wordS', source)
        self.assertIn('productS', source)
        self.assertIn('Int.toNat', source)
        self.assertIn('resultNat', source)

    def test_unsigned_simple_text_is_unchanged(self):
        source = self.emit_inputspec(legacy_unsigned(4, 4, 4, 0))
        self.assertNotIn('wordS', source)
        self.assertNotIn('productS', source)
        self.assertNotIn('Int.toNat', source)


class SignedMixedSyntheticTest(unittest.TestCase):
    """End-to-end mixed-signed / swap coverage on synthesized netlists."""

    def run_case(self, a_width, b_width, signedness, model, swap):
        bit = a_width + b_width - 1
        spec = signed_mult(a_width, b_width, *signedness, bit, bit)
        builder = Builder(a_width + b_width)
        rows = make_rows(builder, spec, swap, (), model)
        outputs = reference(builder, spec, rows, spec.result_width, {}, model, swap)
        with TemporaryDirectory(dir='/tmp') as directory:
            aig = Path(directory) / 'synthetic.aig'
            aig.write_bytes(builder.encode(outputs))
            specfile = Path(directory) / 'spec.json'
            specfile.write_text(spec.canonical_json())
            out = str(Path(directory) / 'out')
            proc = subprocess.run(
                [sys.executable, str(SEARCH / 'run_with_lean.py'), str(aig),
                 '--input-spec', str(specfile), '--model', model, '--no-cert',
                 '--jobs', '1', '--solver-seconds', '16', '--out', out],
                capture_output=True, text=True)
            result = Path(out) / 'search' / 'terminal' / 'result.json'
            if not result.is_file():
                raise AssertionError(f'rc={proc.returncode}\n{proc.stdout[-1500:]}\n{proc.stderr[-1500:]}')
            return json.loads(result.read_text())

    def test_mixed_signedness_synthetic_netlists_close(self):
        for signedness in ((True, True), (True, False), (False, True)):
            for model in ('simple', 'radix4'):
                with self.subTest(signedness=signedness, model=model):
                    result = self.run_case(3, 2, signedness, model, False)
                    self.assertTrue(result['closed_by_external_screen'])


if __name__ == '__main__':
    unittest.main()
