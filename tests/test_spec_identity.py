import unittest

from input_spec import (BitSource, InputSpec, Operand, identity_matches,
                        legacy_unsigned, operand_roles, proof_identity,
                        status_identity_matches)

RAW = 'e1c510458a707e1f16c75255fe44895f585cb56d29e3d4e4b87d4c244bf3c5e9'


class IdentityDistinctionTest(unittest.TestCase):
    def test_same_raw_different_bit_is_a_different_identity(self):
        a = proof_identity(RAW, legacy_unsigned(32, 32, 63, 0))
        b = proof_identity(RAW, legacy_unsigned(32, 32, 62, 0))
        self.assertNotEqual(a['spec_sha256'], b['spec_sha256'])

    def test_same_raw_different_output_mapping_is_a_different_identity(self):
        a = proof_identity(RAW, legacy_unsigned(32, 32, 63, 0))
        b = proof_identity(RAW, legacy_unsigned(32, 32, 63, 1))
        self.assertNotEqual(a['spec_sha256'], b['spec_sha256'])

    def test_same_raw_different_widths_is_a_different_identity(self):
        a = proof_identity(RAW, legacy_unsigned(32, 32, 63, 0))
        b = proof_identity(RAW, legacy_unsigned(31, 33, 63, 0))
        self.assertNotEqual(a['spec_sha256'], b['spec_sha256'])

    def test_signedness_fixed_bits_and_addend_change_identity(self):
        base = legacy_unsigned(4, 4, 7, 0)
        signed = InputSpec(Operand.contiguous(4, True, 0), Operand.contiguous(4, True, 4),
                           None, 8, 7, 0)
        fixed = InputSpec(Operand(4, False, (BitSource.const(0), BitSource.pi(1),
                                             BitSource.pi(2), BitSource.pi(3))),
                          Operand.contiguous(4, False, 4), None, 8, 7, 0)
        with_c = InputSpec(Operand.contiguous(4, False, 0), Operand.contiguous(4, False, 4),
                           Operand.contiguous(4, False, 8), 9, 7, 0)
        hashes = {spec.spec_sha256() for spec in (base, signed, fixed, with_c)}
        self.assertEqual(len(hashes), 4)

    def test_identity_is_stable(self):
        self.assertEqual(proof_identity(RAW, legacy_unsigned(8, 5, 11, 2)),
                         proof_identity(RAW, legacy_unsigned(8, 5, 11, 2)))

    def test_signedness_changes_the_identity_and_blocks_resume(self):
        from input_spec import signed_mult
        unsigned = legacy_unsigned(8, 5, 12, 0)
        signed = signed_mult(8, 5, True, True, 12, 0)
        saved = proof_identity(RAW, unsigned)
        self.assertNotEqual(saved['spec_sha256'], proof_identity(RAW, signed)['spec_sha256'])
        self.assertFalse(identity_matches(saved, RAW, signed))

    def test_signed_addend_and_signed_mac_change_the_identity(self):
        # M4 P7: a signed addend C (C-only signed) and a signed MAC must never
        # compare equal to the unsigned MAC of the same widths.
        from input_spec import mac_signed, mac_unsigned
        unsigned = mac_unsigned(4, 4, 4, 0, 0)
        c_signed = mac_signed(4, 4, 4, False, False, 0, 0, signed_c=True)
        signed_mac = mac_signed(4, 4, 4, True, True, 0, 0)
        hashes = {s.spec_sha256() for s in (unsigned, c_signed, signed_mac)}
        self.assertEqual(len(hashes), 3)
        saved = proof_identity(RAW, unsigned)
        self.assertFalse(identity_matches(saved, RAW, c_signed))
        self.assertFalse(identity_matches(saved, RAW, signed_mac))


class ResumeRejectionTest(unittest.TestCase):
    def test_matching_identity_is_accepted(self):
        spec = legacy_unsigned(16, 16, 30, 0)
        saved = proof_identity(RAW, spec)
        self.assertTrue(identity_matches(saved, RAW, spec))

    def test_different_spec_is_rejected(self):
        saved = proof_identity(RAW, legacy_unsigned(16, 16, 30, 0))
        self.assertFalse(identity_matches(saved, RAW, legacy_unsigned(16, 16, 29, 0)))

    def test_different_raw_is_rejected(self):
        spec = legacy_unsigned(16, 16, 30, 0)
        saved = proof_identity(RAW, spec)
        self.assertFalse(identity_matches(saved, 'other-raw', spec))

    def test_legacy_record_without_spec_identity_is_accepted(self):
        spec = legacy_unsigned(16, 16, 30, 0)
        legacy = {'original_sha256': RAW, 'input_widths': [16, 16], 'product_bit': 30, 'output_index': 0}
        self.assertTrue(identity_matches(legacy, RAW, spec))

    def test_legacy_record_with_other_raw_is_rejected(self):
        spec = legacy_unsigned(16, 16, 30, 0)
        self.assertFalse(identity_matches({'original_sha256': 'other'}, RAW, spec))

    def test_partial_identity_is_not_treated_as_legacy(self):
        spec = legacy_unsigned(16, 16, 30, 0)
        full = proof_identity(RAW, spec)
        partial = {'raw_sha256': RAW, 'spec_sha256': full['spec_sha256']}
        self.assertFalse(identity_matches(partial, RAW, spec))


class StatusIdentityStrictnessTest(unittest.TestCase):
    """reaudit5 §5: a modern status must carry the complete identity triple.

    ``identity_matches`` serves indexes and receipts, where a legacy record with
    no specification identity is legal.  A search ``status`` is not legacy, so
    ``status_identity_matches`` refuses the two downgrades the audit found: a
    record that drops every specification field (which used to select the legacy
    branch) and a record that drops ``raw_sha256`` (which used to fall back to the
    generic ``sha256``).
    """

    def _signed(self):
        from input_spec import mac_signed
        return mac_signed(2, 2, 2, True, True, 0, 0, signed_c=True)

    def test_genuine_status_identity_is_accepted(self):
        spec = self._signed()
        record = dict(proof_identity(RAW, spec), spec=spec.obj())
        self.assertTrue(identity_matches(record, RAW, spec))
        self.assertTrue(status_identity_matches(record, RAW, spec))

    def test_dropping_all_spec_fields_does_not_select_legacy(self):
        spec = self._signed()
        record = dict(proof_identity(RAW, spec), spec=spec.obj())
        for field in ('spec', 'spec_sha256', 'spec_version'):
            record.pop(field)
        # The record still names the raw AIG; ``identity_matches`` treats it as
        # legacy, but a status may not.
        self.assertTrue(identity_matches(record, RAW, spec))
        self.assertFalse(status_identity_matches(record, RAW, spec))

    def test_dropping_raw_sha256_does_not_fall_back_to_sha256(self):
        spec = self._signed()
        record = dict(proof_identity(RAW, spec), spec=spec.obj(), sha256=RAW)
        record.pop('raw_sha256')
        # ``sha256`` would satisfy the generic fallback; a status must name the
        # proof ``raw_sha256`` itself.
        self.assertTrue(identity_matches(record, RAW, spec))
        self.assertFalse(status_identity_matches(record, RAW, spec))

    def test_partial_identity_is_rejected(self):
        spec = self._signed()
        record = dict(proof_identity(RAW, spec), spec=spec.obj())
        record.pop('spec_version')
        self.assertFalse(status_identity_matches(record, RAW, spec))


class OperandRolesTest(unittest.TestCase):
    def test_direct_and_swapped_layouts(self):
        rec, dat = operand_roles(legacy_unsigned(4, 3, 0, 0), False)
        self.assertEqual((rec.width, dat.width, rec.bits[0].index, dat.bits[0].index), (4, 3, 0, 4))
        rec, dat = operand_roles(legacy_unsigned(4, 3, 0, 0), True)
        self.assertEqual((rec.width, dat.width, rec.bits[0].index, dat.bits[0].index), (3, 4, 4, 0))


if __name__ == '__main__':
    unittest.main()
