"""Compressor recovery and peel-effectiveness diagnostics (M2 synthesis robustness)."""
from pathlib import Path
import unittest

from aigio import read
from input_spec import load_input_spec
from column_peel import orient
from recover_compressors import operand_products, recover
from run_raw_frontier import peel_is_weak


REPO = Path(__file__).resolve().parent.parent
EXAMPLES = REPO / 'examples' / 'fixed_bits'


class PeelWeakTest(unittest.TestCase):
    def test_threshold_is_slot_relative(self):
        self.assertTrue(peel_is_weak({'applications': 0, 'booth_group_count': 256}))
        self.assertFalse(peel_is_weak({'applications': 210, 'booth_group_count': 256}))
        self.assertTrue(peel_is_weak({'applications': 1, 'booth_group_count': 12}))
        self.assertFalse(peel_is_weak({'applications': 3, 'booth_group_count': 12}))

    def test_missing_fields_read_as_zero(self):
        # An empty peel trace is maximally weak, not a crash.
        self.assertTrue(peel_is_weak({}))


class RecoverCompressorsTest(unittest.TestCase):
    def setUp(self):
        self.n, self.gates, _ = read(EXAMPLES / 'and-4x3-a0fixed.aig')
        self.spec = load_input_spec(EXAMPLES / 'spec-a0fixed.json').validate(pi_count=self.n)

    def test_products_are_and_gates_of_operand_bits(self):
        products = operand_products(self.spec, self.n, self.gates)
        self.assertTrue(products)
        for literals in products.values():
            self.assertTrue(literals)
            for lit in literals:
                self.assertGreater(lit, 1)
                self.assertEqual(lit % 2, 0)

    def test_recovery_returns_verified_full_adder_rows(self):
        rules = recover(self.spec, self.n, self.gates)
        self.assertTrue(rules)
        for rule in rules:
            leaves = rule['leaves']
            self.assertTrue(1 <= len(leaves) <= 6)
            orientations = list(orient(rule))
            self.assertTrue(orientations)
            # Every orientation is a two/three-operand half/full adder.
            for il, out in orientations:
                self.assertIn(len(il), (2, 3))
                self.assertEqual(len(out), 2)

    def test_recovery_is_defined_for_the_simple_model_only(self):
        # No gates means no partial products and no recovered identities.
        self.assertEqual(recover(self.spec, self.n, []), [])


if __name__ == '__main__':
    unittest.main()
