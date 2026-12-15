import json
import tempfile
import unittest
from pathlib import Path

from input_spec import (BitSource, Operand, apply_fixed_bits, fixed_unsigned,
                        legacy_unsigned, load_input_spec, operand_literals,
                        pack_operand_inputs, parse_fixed_assignment, sample_batch)


class ParseFixedAssignmentTest(unittest.TestCase):
    def test_parses_valid(self):
        self.assertEqual(parse_fixed_assignment('a:0=0'), ('a', 0, 0))
        self.assertEqual(parse_fixed_assignment('b:12=1'), ('b', 12, 1))
        self.assertEqual(parse_fixed_assignment(' c:3=1 '), ('c', 3, 1))

    def test_rejects_malformed(self):
        for text in ('a=0', 'a:0', 'd:0=0', 'a:0=2', 'a:x=0', 'a:-1=0', ''):
            with self.assertRaises(ValueError):
                parse_fixed_assignment(text)


class FixedUnsignedTest(unittest.TestCase):
    def test_keep_layout_preserves_pi_numbering(self):
        spec = fixed_unsigned(4, 3, ['a:0=0', 'b:2=1'])
        self.assertEqual(spec.a.bits[0], BitSource.const(0))
        self.assertEqual(spec.b.bits[2], BitSource.const(1))
        self.assertEqual(spec.pi_indices(), [1, 2, 3, 4, 5])
        self.assertEqual(spec.result_width, 7)
        self.assertEqual(spec.result_bit, 6)

    def test_keep_matches_apply_fixed_bits_on_contiguous(self):
        base = legacy_unsigned(4, 3, 6, 0)
        self.assertEqual(fixed_unsigned(4, 3, ['a:0=0', 'b:2=1']),
                         apply_fixed_bits(base, ['a:0=0', 'b:2=1']))

    def test_compact_layout_renumbers_free_pis(self):
        spec = fixed_unsigned(4, 3, ['a:0=0', 'b:2=1'], layout='compact')
        self.assertEqual([b.obj() for b in spec.a.bits],
                         [{'kind': 'const', 'value': 0}, {'kind': 'pi', 'index': 0},
                          {'kind': 'pi', 'index': 1}, {'kind': 'pi', 'index': 2}])
        self.assertEqual(spec.b.bits[2], BitSource.const(1))
        self.assertEqual(spec.pi_indices(), [0, 1, 2, 3, 4])

    def test_layouts_and_fixed_values_change_identity(self):
        base = fixed_unsigned(4, 3, [], layout='keep').spec_sha256()
        self.assertEqual(base, legacy_unsigned(4, 3, 6, 0).spec_sha256())
        self.assertNotEqual(base, fixed_unsigned(4, 3, ['a:0=0']).spec_sha256())
        self.assertNotEqual(fixed_unsigned(4, 3, ['a:0=0']).spec_sha256(),
                            fixed_unsigned(4, 3, ['a:0=1']).spec_sha256())
        self.assertNotEqual(fixed_unsigned(4, 3, ['a:0=0'], layout='keep').spec_sha256(),
                            fixed_unsigned(4, 3, ['a:0=0'], layout='compact').spec_sha256())

    def test_result_width_and_addend(self):
        spec = fixed_unsigned(4, 4, ['c:0=1'], c_width=10)
        self.assertEqual(spec.result_width, 11)
        self.assertEqual(spec.c.width, 10)
        self.assertEqual(spec.c.bits[0], BitSource.const(1))

    def test_rejections(self):
        for bad in (['a:0=2'], ['a:4=0'], ['d:0=0'], ['c:0=1'],
                    ['a:0=0', 'a:1=0', 'a:0=1']):
            with self.assertRaises(ValueError):
                fixed_unsigned(4, 3, bad)
        with self.assertRaises(ValueError):
            fixed_unsigned(4, 3, [], layout='sparse')
        with self.assertRaises(ValueError):
            fixed_unsigned(0, 3, [])


class OperandLiteralsTest(unittest.TestCase):
    def test_pi_and_const(self):
        op = Operand(3, False, (BitSource.pi(0), BitSource.const(0), BitSource.pi(2)))
        self.assertEqual(operand_literals(op), [2, 0, 6])


class SampleBatchTest(unittest.TestCase):
    def test_three_outputs_hold_fixed_bits(self):
        spec = fixed_unsigned(4, 3, ['a:0=0', 'b:2=1'])
        assignments, values, vectors = sample_batch(spec, 64, 5, pi_count=6)
        self.assertEqual(len(assignments), 64)
        self.assertEqual(len(vectors), 6)
        for operand_values in values:
            self.assertEqual(operand_values[0] & 1, 0)          # a:0 fixed 0
            self.assertEqual((operand_values[1] >> 2) & 1, 1)   # b:2 fixed 1

    def test_vectors_match_pack_for_fully_referenced(self):
        spec = legacy_unsigned(2, 2, 3, 0)
        _, values, vectors = sample_batch(spec, 32, 9, pi_count=4)
        self.assertEqual(vectors, pack_operand_inputs(spec, values, 4))

    def test_unreferenced_pi_is_covered(self):
        spec = fixed_unsigned(4, 3, ['a:0=0'])          # keep layout leaves PI 0 unused
        _, _, vectors = sample_batch(spec, 16, 1, pi_count=7)
        self.assertEqual(len(vectors), 7)
        self.assertGreater(len({(v >> 0) & 1 for v in vectors}), 1)

    def test_zero_pi_is_allowed(self):
        spec = fixed_unsigned(2, 2, ['a:0=0', 'a:1=0', 'b:0=0', 'b:1=0'])
        _, values, vectors = sample_batch(spec, 4, 0, pi_count=0)
        self.assertEqual(vectors, [])
        self.assertEqual(values[0], (0, 0))

    def test_rejects_pi_overflow(self):
        spec = legacy_unsigned(2, 2, 3, 0)
        with self.assertRaises(ValueError):
            sample_batch(spec, 4, 0, pi_count=3)


class LoadInputSpecTest(unittest.TestCase):
    def setUp(self):
        self.spec = fixed_unsigned(4, 3, ['a:0=0'])
        self.tmp = Path(tempfile.mkdtemp())

    def write(self, text):
        path = self.tmp / 'spec.json'
        path.write_text(text)
        return path

    def test_roundtrip(self):
        again = load_input_spec(self.write(self.spec.canonical_json()))
        self.assertEqual(again, self.spec)
        self.assertEqual(again.spec_sha256(), self.spec.spec_sha256())

    def test_strict_rejects_unknown_fields(self):
        for mutate in (lambda o: o.__setitem__('constraints', []),
                       lambda o: o['a'].__setitem__('good', True),
                       lambda o: o['a']['bits'][0].__setitem__('assume', 0)):
            obj = json.loads(self.spec.canonical_json())
            mutate(obj)
            with self.assertRaises(ValueError):
                load_input_spec(self.write(json.dumps(obj)))

    def test_non_strict_ignores_unknown(self):
        obj = json.loads(self.spec.canonical_json())
        obj['good'] = {'p': 1}
        again = load_input_spec(self.write(json.dumps(obj)), strict=False)
        self.assertEqual(again.spec_sha256(), self.spec.spec_sha256())

    def test_duplicate_key_rejected(self):
        text = self.spec.canonical_json()[:-1] + ',"output_index":0}'
        with self.assertRaises(ValueError):
            load_input_spec(self.write(text))

    def test_missing_field_rejected(self):
        obj = json.loads(self.spec.canonical_json())
        del obj['a']
        with self.assertRaises(ValueError):
            load_input_spec(self.write(json.dumps(obj)))


class ZeroPiParityVectorTest(unittest.TestCase):
    def test_all_constant_spec(self):
        from booth_splice import parity_vector
        spec = fixed_unsigned(2, 2, ['a:0=0', 'a:1=1', 'b:0=1', 'b:1=0'])
        self.assertEqual(parity_vector(spec, [(0b10, 0b01)]), [])


if __name__ == '__main__':
    unittest.main()
