"""M4 W1 / M2 + M3: emitter-level guards for the whole-word reference equalities.

Two textbook-verified generation errors are pinned here (the certified replay
lives in ``tests/test_word_aggregate_identity.py``, gated by ``AE_WORD_FIX_E2E``):

* M2 -- an *unsigned* sparse recoder reads ``F.denote i (recoderLits.getD k 0)``
  for every ``k``; the old ``signed_aInput_eq`` out-of-range branch emitted
  ``hd (nr - 1)`` (only correct for a *signed* sparse recoder, whose reader
  sign-extends), which Lean rejects with a type mismatch.
* M3 -- ``ref_equality``'s sparse branch unconditionally unfolded
  ``InputSpec.cNat``, but ``emit_math_join`` only emits ``cNat`` when an addend
  is present, so an unsigned fixed/sparse word *without* C referenced an
  ``unknown identifier``.
"""
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'search'))

from input_spec import (fixed_signed, fixed_unsigned, mac_unsigned,  # noqa: E402
                        signed_mult)
import emit_word_aggregate as agg                                  # noqa: E402


class SignedAInputEqTest(unittest.TestCase):
    """M2: ``signed_aInput_eq`` picks the right out-of-range read."""

    def test_unsigned_sparse_recoder_reads_the_same_index(self):
        # A unsigned (bit 1 tied to 0), B signed -> sparse, unsigned recoder.
        spec = fixed_signed(2, 2, ['a:1=0'], False, True)
        text = agg.signed_aInput_eq('Bit1', 'Bit0', spec, False)
        self.assertIn('exact hd k', text)
        self.assertNotIn('hd (2 - 1)', text)
        self.assertNotIn('{nr} - 1', text)
        self.assertIn('funext k', text)
        # The unsigned reader has no sign-extension branch at all.
        self.assertNotIn('by_cases hk', text)

    def test_signed_sparse_recoder_still_sign_extends(self):
        spec = fixed_signed(2, 2, ['a:1=0'], True, True)
        text = agg.signed_aInput_eq('Bit1', 'Bit0', spec, False)
        self.assertIn('by_cases hk : k < 2', text)
        self.assertIn('exact hd (2 - 1)', text)

    def test_contiguous_recoder_keeps_the_elementwise_branch(self):
        spec = signed_mult(3, 4, True, False, 0, 0)
        text = agg.signed_aInput_eq('Bit1', 'Bit0', spec, False)
        self.assertIn('split_ifs <;> rfl', text)
        self.assertNotIn('read_getD_congr', text)


class RefEqualityTest(unittest.TestCase):
    """M3: ``ref_equality`` only unfolds ``cNat`` when an addend is present."""

    def test_unsigned_sparse_without_addend_does_not_unfold_cnat(self):
        spec = fixed_unsigned(2, 3, ['a:1=0'])
        self.assertIsNone(spec.c)
        text = agg.ref_equality('Bit1', 'Bit0', 'product', spec)
        self.assertNotIn('InputSpec.cNat', text)
        # The sparse path still unfolds wordOf/inputNat.
        self.assertIn('FreshWord.wordOf', text)
        self.assertIn('FreshWord.inputNat', text)

    def test_unsigned_sparse_with_addend_unfolds_cnat(self):
        spec = fixed_unsigned(2, 3, ['a:1=0'], c_width=2)
        self.assertIsNotNone(spec.c)
        text = agg.ref_equality('Bit1', 'Bit0', 'result', spec)
        self.assertIn('InputSpec.cNat', text)

    def test_unsigned_contiguous_path_is_unchanged(self):
        spec = mac_unsigned(2, 3, 2, 0, 0)
        text = agg.ref_equality('Bit1', 'Bit0', 'result', spec)
        # The contiguous branch never unfolds the sparse helpers.
        self.assertNotIn('FreshWord.wordOf', text)
        self.assertNotIn('InputSpec.cNat', text)
        self.assertIn('FreshWord.inputNat', text)


if __name__ == '__main__':
    unittest.main()
