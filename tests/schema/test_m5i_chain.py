"""M5 line I: the pure-C++-chain front-end fixtures and drivers.

Dependency-free checks of the committed frozen front-end records and the
``scripts/run_cpp.py`` / ``scripts/m5_i_clean_env.sh`` chain drivers.  The
end-to-end differential (frontier artefacts, roster semantics and generated
proof source versus the Python reference) and the clean-environment run are
exercised by ``scripts/m5_i_chain_diff.py`` and ``scripts/m5_i_clean_env.sh``
(gated on CaDiCaL/Python/Lean; see ``docs/M5-I-status.md``).
"""
import hashlib
import json
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / 'tests' / 'fixtures' / 'm5i'
CASES = ('irr-simple-1x1-b0', 'fixed-simple-4x3-a0-b5', 'signed-mac-2x2-c2')


class M5iFixtureTest(unittest.TestCase):
    def test_cases_have_the_three_records(self):
        for case in CASES:
            d = FIXTURES / case
            self.assertTrue((d / 'input-spec.json').is_file(), case)
            self.assertTrue((d / 'splice.json').is_file(), case)
            self.assertTrue((d / 'repairs.json').is_file(), case)

    def test_canonical_spec_sha_matches_recorded_identity(self):
        # input-spec.json is the canonical serialisation (no trailing newline),
        # so its sha256 equals the recorded spec_sha256 the C++ front end binds.
        for case in CASES:
            d = FIXTURES / case
            spec = (d / 'input-spec.json').read_bytes()
            self.assertFalse(spec.endswith(b'\n'), case)
            meta = json.loads((d / 'records.json').read_text())
            self.assertEqual(hashlib.sha256(spec).hexdigest(), meta['spec_sha256'], case)

    def test_splice_and_repairs_parse(self):
        for case in CASES:
            splice = json.loads((FIXTURES / case / 'splice.json').read_text())
            repairs = json.loads((FIXTURES / case / 'repairs.json').read_text())
            self.assertIn('group_records', splice, case)
            self.assertIn('candidates', repairs, case)

    def test_chain_drivers_present(self):
        for name in ('run_cpp.py', 'm5_i_freeze_frontend.py', 'm5_i_clean_env.sh',
                     'm5_i_chain_diff.py'):
            self.assertTrue((REPO / 'scripts' / name).is_file(), name)


if __name__ == '__main__':
    unittest.main()
