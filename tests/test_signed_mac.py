"""Signed MAC reference construction: model-level exhaustive checks (line A / P1).

These tests pin the *reference arithmetic* -- the unsigned partial-product rows
plus the sign-correction rows, the positive cross row ``q = a.MSB ∧ b.MSB`` and
the signed addend ``S_c = U_c - 2^nc s_c`` -- independently of any search closing.
The expected value is always derived through ``input_spec.result_value`` (the
two's-complement interpretation), never a hand-written formula or the same
reference construction.
"""
from itertools import product
from pathlib import Path
import unittest

from aigio import Builder
from booth_candidates import signed_eval
from booth_splice import make_rows, parity_vector, reference
from input_spec import (InputSpec, Operand, BitSource, mac_signed, signed_mult,
                        signed_addend_terms, signed_value, result_value, operand_roles,
                        operand_value, fixed_signed, apply_fixed_bits)
from partial_product_model import (MODELS, STRIDE, row_count, row_width,
                                   row_layout, row_geometry, row_kinds)

REPO = Path(__file__).resolve().parents[1]


def assignments_for(spec):
    indices = spec.pi_indices()
    return [dict(zip(indices, bitsv)) for bitsv in product((0, 1), repeat=len(indices))]


def _physical_inputs(spec):
    """The AIG input count that covers every named primary input."""
    indices = spec.pi_indices()
    return indices[-1] + 1 if indices else 0


def reference_bits(spec, model, swapped, bound):
    """Reference AIG literals for every column of a (possibly MAC) spec."""
    n = _physical_inputs(spec)
    builder = Builder(n)
    rows = make_rows(builder, spec, swapped, (), model)
    terms = signed_addend_terms(spec, bound)
    outputs = reference(builder, spec, rows, bound, {}, model, swapped, extra_terms=terms)
    return builder, outputs


def observed_bits(spec, model, swapped):
    bound = spec.result_width
    assignments = assignments_for(spec)
    points = [tuple(operand_value(op, a) for op in spec.operands()) for a in assignments]
    n = _physical_inputs(spec)
    builder, outputs = reference_bits(spec, model, swapped, bound)
    mask = (1 << len(assignments)) - 1
    values = signed_eval(n, builder.gates, parity_vector(spec, points, n), mask)
    observed = [values[l // 2] ^ (mask if l & 1 else 0) for l in outputs]
    expected = [sum(((result_value(spec, a) >> k) & 1) << s
                    for s, a in enumerate(assignments)) for k in range(bound)]
    return observed, expected


class SignedMacReferenceTest(unittest.TestCase):
    def test_signed_mac_all_models_signedness_and_swap(self):
        for model in MODELS:
            for (na, nb), nc in (((2, 2), 2), ((2, 3), 1), ((1, 2), 2), ((3, 3), 2)):
                for signed_a, signed_b, signed_c in product((False, True), repeat=3):
                    for swapped in (False, True):
                        with self.subTest(model=model, widths=(na, nb, nc),
                                          signedness=(signed_a, signed_b, signed_c),
                                          swapped=swapped):
                            spec = mac_signed(na, nb, nc, signed_a, signed_b, 0, 0,
                                              signed_c=signed_c)
                            observed, expected = observed_bits(spec, model, swapped)
                            self.assertEqual(observed, expected)

    def test_minus_one_squared_wide_cross_bit(self):
        # 2x2 both-signed, A=B=11 (-1), C=0, W=5: the cross term 2^(na+nb) survives
        # and the bit na+nb must be 0. Dropping the cross row would give -15 ≡ 17
        # whose bit 4 is 1.
        spec = mac_signed(2, 2, 1, True, True, 4, 0, signed_c=False)
        pis = spec.pi_indices()
        assignment = {pis[0]: 1, pis[1]: 1, pis[2]: 1, pis[3]: 1, pis[4]: 0}
        for model in MODELS:
            for swapped in (False, True):
                with self.subTest(model=model, swapped=swapped):
                    builder, outputs = reference_bits(spec, model, swapped, spec.result_width)
                    vectors = parity_vector(spec, [tuple(operand_value(op, assignment)
                                                         for op in spec.operands())],
                                            len(pis))
                    value = signed_eval(len(pis), builder.gates, vectors, 1)
                    bit = value[outputs[4] // 2] ^ (1 if outputs[4] & 1 else 0)
                    self.assertEqual(bit, (result_value(spec, assignment) >> 4) & 1)
                    self.assertEqual(bit, 0)

    def test_minus_one_squared_narrow_has_no_cross_row(self):
        # The same both-signed operands without an addend keep result_width == na+nb,
        # so the cross term is a multiple of 2^W and no cross row is generated.
        spec = signed_mult(2, 2, True, True, 3, 0)
        for model in MODELS:
            self.assertNotIn('cross', row_kinds(model, spec, False))

    def test_missing_cross_term_is_a_real_wide_counterexample(self):
        # The identity without the cross row is U_a U_b - 2^na s_a U_b - 2^nb s_b U_a;
        # for A=B=-1 (2x2), C=0 that is -15 ≡ 17 (bit 4 = 1) while the true result
        # is 1 (bit 4 = 0). The omitted 2^(na+nb) s_a s_b really flips the wide bit.
        spec = mac_signed(2, 2, 1, True, True, 4, 0, signed_c=False)
        pis = spec.pi_indices()
        assignment = {pis[0]: 1, pis[1]: 1, pis[2]: 1, pis[3]: 1, pis[4]: 0}
        without_cross = 3 * 3 - (1 << 2) * 1 * 3 - (1 << 2) * 1 * 3
        self.assertEqual((without_cross % (1 << 5)) >> 4 & 1, 1)
        self.assertEqual((result_value(spec, assignment) >> 4) & 1, 0)

    def test_missing_signed_c_negative_is_a_real_counterexample(self):
        # A/B unsigned, C signed; dropping the -2^nc s_c term leaves the plain
        # unsigned word (3 for C=-1 at 2 bits) instead of -1 ≡ 31 mod 32.
        spec = mac_signed(3, 2, 2, False, False, 0, 0, signed_c=True)
        pis = spec.pi_indices()
        assignment = {i: 0 for i in pis}
        # C = -1 at 2 bits is both bits set.
        assignment[pis[5]] = 1
        assignment[pis[6]] = 1
        # A=B=0, C=-1 -> -1 ≡ 63 mod 2^6 (result_width 6).
        self.assertEqual(result_value(spec, assignment), 63)
        # The unsigned addend would give 3; above C's width the bits differ.
        self.assertNotEqual((3 >> 2) & 1, (result_value(spec, assignment) >> 2) & 1)

    def test_c_only_signed_addend_all_output_bits(self):
        # A/B unsigned, C signed; the high result bits above nc must reflect the
        # signed addend, not a silent unsigned one.
        for model in MODELS:
            spec = mac_signed(3, 2, 3, False, False, 4, 0, signed_c=True)
            for swapped in (False, True):
                with self.subTest(model=model, swapped=swapped):
                    observed, expected = observed_bits(spec, model, swapped)
                    self.assertEqual(observed, expected)


class SignedMacLayoutTest(unittest.TestCase):
    def test_row_kinds_align_with_geometry(self):
        for model in MODELS:
            for spec in (mac_signed(3, 2, 2, True, True, 0, 0),
                         mac_signed(3, 2, 2, True, False, 0, 0),
                         mac_signed(3, 2, 2, False, False, 0, 0, signed_c=True),
                         mac_signed(3, 2, 2, False, False, 0, 0)):
                for swapped in (False, True):
                    self.assertEqual(len(row_kinds(model, spec, swapped)),
                                     len(row_geometry(model, spec, swapped)))
                    self.assertEqual(row_layout(model, spec, swapped),
                                     [s for s, _ in row_geometry(model, spec, swapped)])

    def test_cross_row_is_last_at_product_width(self):
        for model in MODELS:
            spec = mac_signed(3, 2, 2, True, True, 0, 0)
            geometry = row_geometry(model, spec, False)
            kinds = row_kinds(model, spec, False)
            self.assertEqual(kinds[-1], 'cross')
            self.assertEqual(geometry[-1], (5, 1))

    def test_unsigned_geometry_is_unchanged_by_kinds(self):
        from input_spec import legacy_unsigned
        for model in MODELS:
            for a_width, b_width in ((4, 3), (3, 4), (1, 1), (5, 7)):
                for swapped in (False, True):
                    spec = legacy_unsigned(a_width, b_width, 0, 0)
                    recoder, data = operand_roles(spec, swapped)
                    self.assertEqual(row_kinds(model, spec, swapped),
                                     ['data'] * row_count(model, recoder.width))
                    self.assertEqual(row_geometry(model, spec, swapped),
                                     [(STRIDE[model] * j,
                                      data.width if model == 'simple'
                                      else row_width(model, data.width))
                                      for j in range(row_count(model, recoder.width))])

    def test_signed_narrow_geometry_matches_m3(self):
        # 4x3 both-signed: the M3 correction-row layout must be untouched.
        spec = signed_mult(4, 3, True, True, 0, 0)
        self.assertEqual(row_layout('simple', spec, False), [0, 1, 2, 3, 4, 3])
        self.assertEqual(row_layout('simple', spec, True), [0, 1, 2, 3, 4])


def token_value(terms, bit_of):
    """Independent modular value of a ``(column, literal)`` token list."""
    total = 0
    for col, lit in terms:
        if lit == 0:
            b = 0
        elif lit == 1:
            b = 1
        elif lit % 2 == 1:
            b = 1 - bit_of(lit ^ 1)
        else:
            b = bit_of(lit)
        total += b << col
    return total


class SignedAddendTermsTest(unittest.TestCase):
    def test_unsigned_terms_are_the_plain_bits(self):
        spec = mac_signed(3, 2, 2, False, False, 0, 0)
        width = spec.result_width
        self.assertEqual(signed_addend_terms(spec, width),
                         [(k, spec.c.pu_literal(k)) for k in range(min(spec.c.width, width))])

    def test_signed_terms_represent_wordS_of_c(self):
        spec = mac_signed(3, 2, 3, False, False, 0, 0, signed_c=True)
        width = spec.result_width
        c = spec.c
        terms = signed_addend_terms(spec, width)
        literal_to_bit = {c.pu_literal(k): k for k in range(c.width)}
        for word in range(1 << c.width):
            with self.subTest(word=word):
                def bit_of(lit, w=word):
                    k = literal_to_bit[lit]
                    return (w >> k) & 1
                got = token_value(terms, bit_of) % (1 << width)
                want = signed_value(word, c.width) % (1 << width)
                self.assertEqual(got, want)


class SignedAndUnsignedRegressionTest(unittest.TestCase):
    def test_signed_product_reference_is_unchanged(self):
        spec = signed_mult(4, 3, True, True, 6, 0)
        for model in MODELS:
            for swapped in (False, True):
                with self.subTest(model=model, swapped=swapped):
                    observed, expected = observed_bits(spec, model, swapped)
                    self.assertEqual(observed, expected)


import json
import os
import subprocess
import sys
from tempfile import TemporaryDirectory


SEARCH = REPO / 'search'


def _synthetic_aig(spec, model, swap, directory):
    n = _physical_inputs(spec)
    builder = Builder(n)
    rows = make_rows(builder, spec, swap, (), model)
    terms = signed_addend_terms(spec, spec.result_width)
    outputs = reference(builder, spec, rows, spec.result_width, {}, model, swap,
                        extra_terms=terms)
    aig = Path(directory) / 'synthetic.aig'
    aig.write_bytes(builder.encode([outputs[spec.result_bit]]))
    specfile = Path(directory) / 'spec.json'
    specfile.write_text(spec.canonical_json())
    return aig, specfile


class SignedFixedReferenceTest(unittest.TestCase):
    """P3: fixed/sparse signed references agree with the independent oracle."""

    def test_fixed_and_sparse_signed_mac_reference(self):
        base = mac_signed(3, 3, 2, True, True, 0, 0, signed_c=True)
        specs = [
            fixed_signed(3, 3, ['a:0=0', 'b:1=1'], True, True, c_width=2, signed_c=True,
                         result_bit=base.result_width - 1, layout='keep'),
            apply_fixed_bits(base, ['c:1=0', 'a:2=1']),
        ]
        for spec in specs:
            with self.subTest(spec=spec.canonical_json()):
                self.assertTrue(spec.any_signed())
                for model in MODELS:
                    observed, expected = observed_bits(spec, model, False)
                    self.assertEqual(observed, expected)

    def test_fixed_signed_compact_matches_keep(self):
        keep = fixed_signed(3, 2, ['a:0=0'], True, False, c_width=2, signed_c=True,
                            result_bit=5, layout='keep')
        compact = fixed_signed(3, 2, ['a:0=0'], True, False, c_width=2, signed_c=True,
                               result_bit=5, layout='compact')
        # The logical value of the tied bit is 0 in both layouts: the references
        # must enumerate the same wrapped result.
        for model in MODELS:
            ko, ke = observed_bits(keep, model, False)
            co, ce = observed_bits(compact, model, False)
            self.assertEqual(ke, ce)


class SignedMacSyntheticTest(unittest.TestCase):
    """The pipeline accepts a synthetic signed MAC search (P2 capability)."""

    def run_case(self, spec, model):
        with TemporaryDirectory(dir='/tmp') as directory:
            aig, specfile = _synthetic_aig(spec, model, False, directory)
            out = str(Path(directory) / 'out')
            proc = subprocess.run(
                [sys.executable, str(SEARCH / 'run_with_lean.py'), str(aig),
                 '--input-spec', str(specfile), '--model', model, '--no-cert',
                 '--jobs', '1', '--solver-seconds', '20', '--out', out],
                capture_output=True, text=True)
            status = Path(out) / 'search' / 'status.json'
            if not status.is_file():
                raise AssertionError(f'rc={proc.returncode}\n{proc.stdout[-1500:]}\n{proc.stderr[-1500:]}')
            return json.loads(status.read_text())

    def test_signed_mac_synthetic_searches_close(self):
        cases = ((mac_signed(2, 2, 2, True, True, 4, 0, signed_c=True), 'simple'),
                 (mac_signed(3, 2, 2, True, True, 4, 0, signed_c=True), 'radix4'),
                 (mac_signed(3, 2, 2, False, False, 4, 0, signed_c=True), 'simple'))
        for spec, model in cases:
            with self.subTest(model=model, spec=spec.canonical_json()):
                status = self.run_case(spec, model)
                self.assertEqual(status['external_terminal'], 'screened')


@unittest.skipUnless(os.environ.get('AE_SIGNED_MAC_AUDIT') == '1',
                     'set AE_SIGNED_MAC_AUDIT=1 to run the signed MAC Lean audit')
class SignedMacAuditTest(unittest.TestCase):
    """Opt-in end-to-end LRAT + independent Lean audit for a signed MAC."""

    def run_case(self, spec, model):
        with TemporaryDirectory(dir='/tmp') as directory:
            aig, specfile = _synthetic_aig(spec, model, False, directory)
            out = str(Path(directory) / 'out')
            proc = subprocess.run(
                [sys.executable, str(SEARCH / 'run_with_lean.py'), str(aig),
                 '--input-spec', str(specfile), '--model', model,
                 '--jobs', '1', '--cpus', '1', '--solver-seconds', '20',
                 '--lean-seconds', '300', '--out', out],
                capture_output=True, text=True)
            status = Path(out) / 'status.json'
            if not status.is_file():
                raise AssertionError(f'rc={proc.returncode}\n{proc.stdout[-1500:]}\n{proc.stderr[-1500:]}')
            return json.loads(status.read_text())

    def test_both_signed_wide_mac_audits(self):
        status = self.run_case(mac_signed(2, 2, 2, True, True, 4, 0, signed_c=True), 'simple')
        self.assertEqual(status['lean_end_to_end'], 'audited')

    def test_signed_sparse_mac_audits(self):
        a = Operand(2, True, (BitSource.const(0), BitSource.pi(0)))
        b = Operand(2, True, (BitSource.pi(1), BitSource.pi(2)))
        c = Operand(2, True, (BitSource.pi(3), BitSource.pi(4)))
        spec = InputSpec(a, b, c, 5, 4, 0)
        status = self.run_case(spec, 'simple')
        self.assertEqual(status['lean_end_to_end'], 'audited')


"""M4 signed-MAC necessary-combination contract (M4 P7).

Signed MAC (signed A/B with an addend C, or a signed addend over unsigned A/B)
is the M4 necessary combination delivered by P1/P2.  Until those land, its
corpus (``examples/signed_mac/``) does not exist and the whole suite skips with
an explicit reason; once it exists the full contract runs: the model layer
compares the netlist to the InputSpec oracle, the entry guard must admit it, and
the certificate layer (AE_M4_CERT=1) audits the ``mac`` theorem.
"""
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / 'search'))

from aigio import read  # noqa: E402
from booth_candidates import signed_eval  # noqa: E402
from input_spec import load_input_spec, result_value  # noqa: E402

SIGNED_MAC_DIR = REPO / 'examples/signed_mac'
# The cases actually shipped in examples/signed_mac/manifest.csv.  Each is paired
# with spec-<name>.json; the netlist is compared to ``load_input_spec`` (the
# independent oracle), never to ``make_rows`` (the construction under test).
CASES = [
    'signed-mac-2x2-c2',
    'signed-mac-3x2-c2',
    'signed-mac-2x2-c2-radix4',
    'signed-mac-fixed-3x2-c2',
]
corpora = sorted(SIGNED_MAC_DIR.glob('*.aig')) if SIGNED_MAC_DIR.is_dir() else []


def _vectors(n):
    vectors = [0] * n
    for s in range(1 << n):
        for i in range(n):
            vectors[i] |= ((s >> i) & 1) << s
    return vectors


@unittest.skipUnless(corpora, 'signed-MAC corpora are not present yet (P2)')
class SignedMacModelLayerTest(unittest.TestCase):
    def test_netlist_matches_inputspec_oracle(self):
        for name in CASES:
            aig = SIGNED_MAC_DIR / f'{name}.aig'
            spec_path = SIGNED_MAC_DIR / f'spec-{name}.json'
            with self.subTest(case=name):
                # A registered corpus entry that is absent must skip with an
                # explicit reason, never fall through the loop and pass vacuously.
                if not aig.is_file():
                    self.skipTest(f'{aig} is not present')
                if not spec_path.is_file():
                    self.skipTest(f'{spec_path} is not present')
                spec = load_input_spec(spec_path)
                n, gates, outputs = read(aig)
                self.assertLessEqual(1 << n, 1 << 16, 'exhaustive only for small widths')
                vectors = _vectors(n)
                mask = (1 << (1 << n)) - 1
                values = signed_eval(n, gates, vectors, mask)
                observed = values[outputs[spec.output_index] // 2] ^ \
                    (mask if outputs[spec.output_index] & 1 else 0)
                expected = 0
                for s in range(1 << n):
                    assignment = {i: (vectors[i] >> s) & 1 for i in range(n)}
                    expected |= ((result_value(spec, assignment) >> spec.result_bit) & 1) << s
                self.assertEqual(observed, expected)


@unittest.skipUnless(corpora, 'signed-MAC corpora are not present yet (P2)')
class SignedMacGuardTest(unittest.TestCase):
    def test_entry_point_admits_the_supported_case(self):
        cadical = os.environ.get('CADICAL') or shutil.which('cadical')
        if cadical is None:
            self.skipTest('cadical is not available')
        aig = SIGNED_MAC_DIR / 'signed-mac-2x2-c2.aig'
        spec_path = SIGNED_MAC_DIR / 'spec-signed-mac-2x2-c2.json'
        if not aig.is_file() or not spec_path.is_file():
            self.skipTest('the signed-MAC corpus is not present')
        import tempfile
        out = Path(tempfile.mkdtemp(prefix='ae-signed-mac-', dir='/tmp')) / 'out'
        env = dict(os.environ, PYTHONPATH=str(REPO / 'search') + os.pathsep + str(REPO))
        proc = subprocess.run(
            [sys.executable, str(REPO / 'search/run_with_lean.py'), str(aig),
             '--input-spec', str(spec_path), '--model', 'simple',
             '--no-cert', '--jobs', '1', '--out', str(out)],
            cwd=str(REPO), env=env, capture_output=True, text=True, timeout=900)
        self.assertEqual(proc.returncode, 0, proc.stderr[-800:])
        status = json.loads((out / 'search/status.json').read_text())
        self.assertEqual(status['external_terminal'], 'screened')


if __name__ == '__main__':
    unittest.main()
