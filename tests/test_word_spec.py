import json
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

from input_spec import legacy_unsigned, mac_unsigned
from word_spec import POEntry, WordSpec, load_word_spec


def full_map(entries):
    return WordSpec(legacy_unsigned(2, 2, 0, 0), tuple(POEntry(o, b) for o, b in entries))


class WordSpecTest(unittest.TestCase):
    def test_full_word_bijection(self):
        spec = full_map([(0, 0), (1, 1), (2, 2), (3, 3)])
        spec.validate(require_full=True)
        self.assertTrue(spec.is_full_word())
        self.assertEqual(spec.claim(), 'word')
        self.assertEqual(spec.result_bits(), [0, 1, 2, 3])

    def test_missing_bit_is_a_conjunction_not_a_word(self):
        spec = full_map([(0, 0), (1, 1), (2, 2)])
        spec.validate()
        self.assertFalse(spec.is_full_word())
        self.assertEqual(spec.claim(), 'conjunction')
        with self.assertRaises(ValueError):
            spec.validate(require_full=True)

    def test_duplicate_result_bit_is_rejected(self):
        with self.assertRaises(ValueError):
            full_map([(0, 0), (1, 0)]).validate()

    def test_duplicate_output_index_is_rejected(self):
        with self.assertRaises(ValueError):
            full_map([(0, 0), (0, 1)]).validate()

    def test_out_of_range_result_bit_is_rejected(self):
        with self.assertRaises(ValueError):
            full_map([(0, 0), (1, 4)]).validate()

    def test_unordered_map_is_canonicalised_by_result_bit(self):
        spec = WordSpec(legacy_unsigned(2, 2, 0, 0),
                        (POEntry(0, 2), POEntry(1, 0), POEntry(2, 1)))
        self.assertEqual([e.result_bit for e in spec.po_map], [0, 1, 2])
        self.assertEqual([e.output_index for e in spec.po_map], [1, 2, 0])

    def test_per_bit_specs_share_operands_but_not_identity(self):
        spec = full_map([(0, 0), (1, 1), (2, 2), (3, 3)])
        specs = {b: spec.per_bit(b) for b in spec.result_bits()}
        for b, single in specs.items():
            self.assertEqual(single.result_bit, b)
            self.assertEqual(single.output_index, b)
            self.assertEqual(single.a, spec.base.a)
            self.assertEqual(single.result_width, spec.base.result_width)
        hashes = {single.spec_sha256() for single in specs.values()}
        self.assertEqual(len(hashes), len(specs))
        self.assertEqual(len({spec.operand_digest()}), 1)

    def test_canonical_round_trip(self):
        spec = full_map([(0, 0), (1, 1), (2, 2), (3, 3)])
        again = WordSpec.from_json(spec.canonical_json())
        self.assertEqual(again.canonical_json(), spec.canonical_json())
        self.assertEqual(again.word_sha256(), spec.word_sha256())

    def test_full_word_mac_base(self):
        spec = WordSpec(mac_unsigned(2, 3, 4, 0, 0),
                        tuple(POEntry(i, i) for i in range(mac_unsigned(2, 3, 4, 0, 0).result_width)))
        self.assertTrue(spec.is_full_word())
        self.assertEqual(spec.base.result_width, max(2 + 3, 4) + 1)

    def test_strict_loader_rejects_out_of_order_map(self):
        doc = {'word_version': 1,
               'base': legacy_unsigned(2, 2, 0, 0).obj(),
               'po_map': [{'output_index': 0, 'result_bit': 2},
                          {'output_index': 2, 'result_bit': 0}]}
        with TemporaryDirectory() as d:
            path = Path(d) / 'word.json'
            path.write_text(json.dumps(doc))
            with self.assertRaises(ValueError):
                load_word_spec(path)

    def test_strict_loader_rejects_unknown_and_duplicate_fields(self):
        base = legacy_unsigned(2, 2, 0, 0).obj()
        good = {'word_version': 1, 'base': base,
                'po_map': [{'output_index': i, 'result_bit': i} for i in range(4)]}
        with TemporaryDirectory() as d:
            path = Path(d) / 'word.json'
            path.write_text(json.dumps({**good, 'extra': 1}))
            with self.assertRaises(ValueError):
                load_word_spec(path)
            path.write_text('{"word_version":1,"word_version":1,"base":'
                            + json.dumps(base) + ',"po_map":[]}')
            with self.assertRaises(ValueError):
                load_word_spec(path)
            path.write_text(json.dumps(good))
            spec = load_word_spec(path)
            self.assertEqual(spec.claim(), 'word')


class SignedWordSpecTest(unittest.TestCase):
    """Signed WordSpec bases keep signedness and expose the canonical RHS."""

    def test_signed_base_keeps_signedness_across_per_bits(self):
        from input_spec import signed_mult, mac_signed
        for base in (signed_mult(2, 2, True, True, 0, 0),
                     mac_signed(2, 2, 2, True, True, 0, 0, signed_c=True)):
            with self.subTest(base=base.canonical_json()):
                spec = WordSpec(base, tuple(POEntry(i, i) for i in range(base.result_width)))
                self.assertTrue(spec.base.any_signed())
                spec.validate(require_full=True)
                self.assertEqual(spec.claim(), 'word')
                for b in spec.result_bits():
                    single = spec.per_bit(b)
                    self.assertTrue(single.any_signed())
                    self.assertEqual(single.a, spec.base.a)
                    self.assertEqual(single.c, spec.base.c)

    def test_signed_full_word_and_mac_claim(self):
        from input_spec import signed_mult, mac_signed
        plain = WordSpec(signed_mult(2, 3, True, False, 0, 0),
                         tuple(POEntry(i, i) for i in range(5)))
        mac = WordSpec(mac_signed(2, 2, 2, True, True, 0, 0, signed_c=True),
                       tuple(POEntry(i, i) for i in range(5)))
        self.assertEqual(plain.claim(), 'word')
        self.assertEqual(mac.claim(), 'word')
        self.assertIsNone(plain.base.c)
        self.assertIsNotNone(mac.base.c)


if __name__ == '__main__':
    unittest.main()
