from itertools import product
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from aigio import Builder
from build_simple_examples import check_outputs
from emit_edge_bound import finite_threshold_body
from booth_candidates import signed_eval
from booth_splice import make_rows, parity_vector, reference
from input_spec import fixed_unsigned, legacy_unsigned, operand_value, operand_roles
from partial_product_model import MODELS, STRIDE, row_count, row_layout, row_geometry


SEARCH = Path(__file__).resolve().parents[1] / 'search'


class PartialProductTest(unittest.TestCase):
    def test_row_layout_is_exactly_the_legacy_stride_for_unsigned(self):
        for model, (a_width, b_width), swapped in product(
                MODELS, ((4, 3), (32, 32), (1, 1)), (False, True)):
            with self.subTest(model=model, swapped=swapped):
                spec = legacy_unsigned(a_width, b_width, 0, 0)
                recoder, data = operand_roles(spec, swapped)
                expected = [STRIDE[model] * j for j in range(row_count(model, recoder.width))]
                self.assertEqual(row_layout(model, spec, swapped), expected)
                self.assertEqual([s for s, _ in row_geometry(model, spec, swapped)], expected)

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
        spec = legacy_unsigned(*widths, 0, 0)
        inputs = list(product(range(1 << widths[0]), range(1 << widths[1])))
        mask = (1 << len(inputs)) - 1
        expected = [sum((((x * y) >> k) & 1) << j for j, (x, y) in enumerate(inputs))
                    for k in range(n)]
        for model, swapped, negative_digits in product(MODELS, (False, True), (False, True)):
            with self.subTest(model=model, swapped=swapped, negative_digits=negative_digits):
                builder = Builder(n)
                math_rows = range(n) if negative_digits else ()
                rows = make_rows(builder, spec, swapped, math_rows, model)
                outputs = reference(builder, spec, rows, n, {}, model, swapped)
                values = signed_eval(n, builder.gates, parity_vector(spec, inputs, n), mask)
                observed = [values[l // 2] ^ (mask if l & 1 else 0) for l in outputs]
                self.assertEqual(observed, expected)

    def test_tied_positions_for_each_model_swap_and_math_sign(self):
        cases = [['a:0=0'], ['a:0=1'], ['a:3=0'], ['a:3=1'],
                 ['b:1=0'], ['b:1=1'], ['a:0=0', 'a:3=1', 'b:1=0']]
        for fixed in cases:
            spec = fixed_unsigned(4, 3, fixed, layout='compact')
            n = len(spec.pi_indices())
            bound = 7
            inputs = list(product((0, 1), repeat=n))
            mask = (1 << len(inputs)) - 1
            vectors = [sum(a[i] << s for s, a in enumerate(inputs)) for i in range(n)]
            operands = [tuple(operand_value(op, dict(enumerate(a))) for op in spec.operands())
                        for a in inputs]
            expected = [sum((((x * y) >> k) & 1) << s for s, (x, y) in enumerate(operands))
                        for k in range(bound)]
            for model, swapped, negative_digits in product(MODELS, (False, True), (False, True)):
                with self.subTest(fixed=fixed, model=model, swapped=swapped,
                                  negative_digits=negative_digits):
                    builder = Builder(n)
                    math_rows = range(bound) if negative_digits else ()
                    rows = make_rows(builder, spec, swapped, math_rows, model)
                    outputs = reference(builder, spec, rows, bound, {}, model, swapped)
                    values = signed_eval(n, builder.gates, vectors, mask)
                    observed = [values[l // 2] ^ (mask if l & 1 else 0) for l in outputs]
                    self.assertEqual(observed, expected)

    def emit_math_join(self, a_width, b_width, product_bit, swapped=False):
        with TemporaryDirectory(dir='/tmp') as directory:
            output = Path(directory) / 'InputSpec.lean'
            command = [sys.executable, str(SEARCH / 'emit_math_join.py'), str(output),
                       '--fresh-input-module', 'FreshRawInput', '--a-width', str(a_width),
                       '--b-width', str(b_width), '--product-bit', str(product_bit)]
            if swapped:
                command.append('--swap-operands')
            subprocess.run(command, check=True, capture_output=True, text=True)
            return output.read_text()

    def test_math_join_supports_rectangular_operand_layouts(self):
        for swapped, recoder_width, data_width, offset in ((False, 4, 3, 0), (True, 3, 4, 4)):
            with self.subTest(swapped=swapped):
                source = self.emit_math_join(4, 3, 4, swapped)
                self.assertIn('inputNat i 0 4 * inputNat i 4 3', source)
                self.assertIn(f'Int.ofNat (inputNat i {offset} {recoder_width})', source)
                self.assertIn(f'{1 << (data_width + 3)} * bi', source)
                self.assertIn('import FreshRow1\n', source)
                self.assertNotIn('import FreshRow2\n', source)
                self.assertEqual('exact Int.mul_comm _ _' in source, swapped)

    def test_math_join_supports_product_bits_above_63(self):
        source = self.emit_math_join(33, 33, 65)
        self.assertIn(f'abbrev M := ({1 << 66}:Nat)', source)
        self.assertIn('inputNat i 0 33 * inputNat i 33 33', source)

    def test_simple_example_checker_uses_declared_widths(self):
        widths = 4, 3
        n = sum(widths)
        points = list(product(range(1 << widths[0]), range(1 << widths[1])))
        builder = Builder(n)
        spec = legacy_unsigned(*widths, 0, 0)
        rows = make_rows(builder, spec, model='simple')
        outputs = reference(builder, spec, rows, n, {}, 'simple')
        with TemporaryDirectory(dir='/tmp') as directory:
            aig = Path(directory) / 'rectangular.aig'
            aig.write_bytes(builder.encode(outputs))
            _, actual = check_outputs(aig, range(n), points, *widths)
        self.assertEqual(actual, outputs)
