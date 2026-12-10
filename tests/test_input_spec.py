import json
import unittest
from itertools import product

from input_spec import (BitSource, InputSpec, Operand, expected_result_bits,
                        legacy_unsigned, mac_unsigned, pack_operand_inputs,
                        result_bit_value, result_value, sample_assignments,
                        sample_operands, signed_value)


class BitSourceTest(unittest.TestCase):
    def test_literals(self):
        self.assertEqual(BitSource.pi(0).literal(), 2)
        self.assertEqual(BitSource.pi(4).literal(), 10)
        self.assertEqual(BitSource.const(0).literal(), 0)
        self.assertEqual(BitSource.const(1).literal(), 1)


class SpecIdentityTest(unittest.TestCase):
    def test_legacy_hash_is_stable(self):
        spec = legacy_unsigned(32, 32, 63, 0)
        self.assertEqual(spec.spec_sha256(), legacy_unsigned(32, 32, 63, 0).spec_sha256())

    def test_different_logic_gives_different_hash(self):
        base = legacy_unsigned(4, 3, 4, 0).spec_sha256()
        self.assertNotEqual(base, legacy_unsigned(4, 3, 3, 0).spec_sha256())
        self.assertNotEqual(base, legacy_unsigned(4, 3, 4, 1).spec_sha256())
        self.assertNotEqual(base, legacy_unsigned(5, 3, 4, 0).spec_sha256())
        signed = InputSpec(Operand.contiguous(4, True, 0), Operand.contiguous(3, True, 4),
                           None, 7, 4, 0)
        self.assertNotEqual(base, signed.spec_sha256())
        tied = InputSpec(Operand.contiguous(4, False, 0),
                         Operand(3, False, (BitSource.pi(4), BitSource.const(0), BitSource.pi(6))),
                         None, 7, 4, 0)
        self.assertNotEqual(base, tied.spec_sha256())

    def test_json_roundtrip_preserves_hash(self):
        for spec in (legacy_unsigned(32, 32, 63, 0),
                     InputSpec(Operand.contiguous(4, True, 0), Operand.contiguous(3, False, 4),
                               Operand.contiguous(5, True, 7), 8, 6, 2)):
            again = InputSpec.from_json(spec.canonical_json())
            self.assertEqual(spec.spec_sha256(), again.spec_sha256())
            self.assertEqual(spec, again)


class ValueTest(unittest.TestCase):
    def test_signed_value(self):
        self.assertEqual(signed_value(0b010, 3), 2)
        self.assertEqual(signed_value(0b110, 3), -2)
        self.assertEqual(signed_value(0b111, 3), -1)

    def test_operand_value_honors_signedness_and_constants(self):
        spec = InputSpec(Operand(2, True, (BitSource.const(0), BitSource.pi(0))),
                         Operand(2, False, (BitSource.pi(1), BitSource.const(1))), None, 4, 0, 0)
        assignment = {0: 1, 1: 0}
        values = tuple(sample_operands(spec, 1, 0)[0])
        self.assertEqual(values, (-2, 2))

    def test_const_bits_are_never_sampled(self):
        spec = InputSpec(Operand.tied(5, False, 0b10110), Operand.contiguous(2, False, 5),
                         None, 7, 6, 0)
        for (a, _), _ in zip(sample_operands(spec, 50, 7), range(50)):
            self.assertEqual(a, 0b10110)


class ResultBitTest(unittest.TestCase):
    def brute(self, spec):
        def value(op):
            unsigned = sum(((b.value if b.kind == 'const' else assignment[b.index]) & 1) << k
                           for k, b in enumerate(op.bits))
            return signed_value(unsigned, op.width) if op.signed else unsigned

        for bits in product((0, 1), repeat=len(spec.pi_indices())):
            assignment = dict(zip(spec.pi_indices(), bits))
            values = [value(op) for op in spec.operands()]
            total = values[0] * values[1] + (values[2] if len(values) > 2 else 0)
            expected = (total % (1 << spec.result_width) >> spec.result_bit) & 1
            self.assertEqual(result_bit_value(spec, assignment), expected)

    def test_unsigned_product_bits(self):
        for bit in range(7):
            self.brute(legacy_unsigned(4, 3, bit, 0))

    def test_signed_product_plus_const(self):
        spec = InputSpec(Operand.contiguous(3, True, 0), Operand.contiguous(3, True, 3),
                         Operand(3, False, (BitSource.const(1), BitSource.pi(6), BitSource.const(1))),
                         7, 5, 0)
        self.brute(spec)

    def test_sample_and_expected_agree(self):
        spec = legacy_unsigned(8, 5, 11, 0)
        self.assertEqual(expected_result_bits(spec, 200, 3),
                         [result_bit_value(spec, a)
                          for a in sample_assignments(spec, 200, 3)])

    def test_sample_assignments_cover_all_inputs_when_pi_count_given(self):
        spec = legacy_unsigned(1, 1, 0, 0)
        for assignment in sample_assignments(spec, 3, 5, pi_count=4):
            self.assertEqual(sorted(assignment), [0, 1, 2, 3])

    def test_pack_operand_inputs(self):
        spec = legacy_unsigned(2, 2, 0, 0)
        vectors = pack_operand_inputs(spec, [(0b01, 0b10), (0b11, 0b00)], 4)
        self.assertEqual(vectors, [0b11, 0b10, 0b00, 0b01])


class MacSpecTest(unittest.TestCase):
    def test_layout_and_result_width(self):
        spec = mac_unsigned(2, 3, 4, 5, 0)
        self.assertEqual(spec.result_width, 6)
        self.assertEqual(spec.pi_indices(), list(range(9)))
        self.assertEqual([op.width for op in spec.operands()], [2, 3, 4])
        self.assertEqual(spec.a.bits[0].index, 0)
        self.assertEqual(spec.b.bits[0].index, 2)
        self.assertEqual(spec.c.bits[0].index, 5)

    def test_result_width_is_max_of_product_and_addend(self):
        self.assertEqual(mac_unsigned(4, 4, 2, 0, 0).result_width, 9)
        self.assertEqual(mac_unsigned(4, 4, 8, 0, 0).result_width, 9)
        self.assertEqual(mac_unsigned(4, 4, 10, 0, 0).result_width, 11)

    def test_result_value_wraps_a_times_b_plus_c(self):
        spec = mac_unsigned(3, 2, 4, 0, 0).validate(pi_count=9)
        for assignment in sample_assignments(spec, 200, 11, pi_count=9):
            a = sum(assignment[k] << k for k in range(3))
            b = sum(assignment[3 + k] << k for k in range(2))
            c = sum(assignment[5 + k] << k for k in range(4))
            self.assertEqual(result_value(spec, assignment), (a * b + c) % (1 << spec.result_width))

    def test_mac_identity_differs_from_two_operand(self):
        self.assertNotEqual(mac_unsigned(4, 4, 8, 5, 0).spec_sha256(),
                            legacy_unsigned(4, 4, 5, 0).spec_sha256())

    def test_mac_requires_positive_addend(self):
        with self.assertRaises(ValueError):
            mac_unsigned(4, 4, 0, 0, 0)


class ValidationTest(unittest.TestCase):
    def test_result_bit_bounds(self):
        with self.assertRaises(ValueError):
            legacy_unsigned(2, 2, 4, 0).validate()
        legacy_unsigned(2, 2, 3, 0).validate()

    def test_pi_count(self):
        legacy_unsigned(2, 2, 3, 0).validate(pi_count=4)
        with self.assertRaises(ValueError):
            legacy_unsigned(2, 2, 3, 0).validate(pi_count=3)

    def test_const_value_and_index_are_bounded(self):
        with self.assertRaises(ValueError):
            BitSource('const', value=2)
        with self.assertRaises(ValueError):
            BitSource('pi', index=-1)

    def test_unknown_bit_source_kind_is_rejected(self):
        with self.assertRaises(ValueError):
            BitSource('future')
        with self.assertRaises(ValueError):
            BitSource.from_obj({'kind': 'future', 'index': 0})

    def test_operand_width_is_bounded(self):
        with self.assertRaises(ValueError):
            Operand(0, False, ())
        with self.assertRaises(ValueError):
            Operand(2, False, (BitSource.pi(0),))

    def test_negative_output_index_is_rejected(self):
        with self.assertRaises(ValueError):
            InputSpec(Operand.contiguous(2, False, 0), Operand.contiguous(2, False, 2),
                      None, 4, 0, -1).validate()

    def test_pack_rejects_inconsistent_operands(self):
        spec = legacy_unsigned(2, 2, 0, 0)
        with self.assertRaises(ValueError):
            pack_operand_inputs(spec, [(0b01,)], 4)
        shared = InputSpec(Operand.contiguous(2, False, 0),
                           Operand(2, False, (BitSource.pi(0), BitSource.pi(1))),
                           None, 4, 0, 0)
        with self.assertRaises(ValueError):
            pack_operand_inputs(shared, [(0b01, 0b10)], 2)


if __name__ == '__main__':
    unittest.main()
