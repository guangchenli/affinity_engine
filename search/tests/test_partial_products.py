from itertools import product
import unittest

from aigio import Builder
from emit_edge_bound import finite_threshold_body
from p63_cold_booth_candidates import signed_eval
from p63_cold_booth_splice import make_rows, parity_vector, reference
from partial_product_model import MODELS


class PartialProductTest(unittest.TestCase):
    def test_comparison_shortcut_requires_independent_pin_semantics(self):
        # A constant root can be valid on the actual circuit even though
        # it does not implement the inequality on arbitrary pin values.
        self.assertIsNone(finite_threshold_body(2, [], [2, 4], 0,
                                                [(0, 1), (1, -1)], 0, 0, 'lower'))
        self.assertEqual(finite_threshold_body(2, [], [2, 4], 0,
                                               [(0, 1), (1, 1)], 0, 0, 'lower'), '.ff')

    def test_unsigned_products_for_each_model_and_operand_order(self):
        widths = 4, 3
        n = sum(widths)
        inputs = list(product(range(1 << widths[0]), range(1 << widths[1])))
        mask = (1 << len(inputs)) - 1
        expected = [sum((((x * y) >> k) & 1) << j for j, (x, y) in enumerate(inputs))
                    for k in range(n)]
        for model, swapped, negative_digits in product(MODELS, (False, True), (False, True)):
            with self.subTest(model=model, swapped=swapped, negative_digits=negative_digits):
                builder = Builder(n)
                math_rows = range(n) if negative_digits else ()
                rows = make_rows(builder, *widths, swapped, math_rows, model)
                outputs = reference(builder, *widths, rows, n, {}, model, swapped)
                values = signed_eval(n, builder.gates, parity_vector(widths, inputs, n), mask)
                observed = [values[l // 2] ^ (mask if l & 1 else 0) for l in outputs]
                self.assertEqual(observed, expected)
