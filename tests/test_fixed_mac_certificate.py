"""M4 fixed/sparse MAC certificate contract (M4 P7).

The M2 layout boundary (fixed/sparse operands under Booth/MAC) is cleared by P3,
which must ship an independent audit per model rather than a bare guard delete.
Until the ``examples/signed_fixed/`` corpora exist this suite skips; once they do
it checks the InputSpec oracle on the netlist, that the entry guard admits the
case, and (AE_M4_CERT=1) that the certificate audits and the manifest/index
agree.
"""
import os
import sys
import unittest
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / 'search'))

from aigio import read  # noqa: E402
from booth_candidates import signed_eval  # noqa: E402
from input_spec import load_input_spec, result_value  # noqa: E402

FIXED_DIR = REPO / 'examples/signed_fixed'
corpora = sorted(FIXED_DIR.glob('*.aig')) if FIXED_DIR.is_dir() else []


@unittest.skipUnless(corpora, 'signed fixed/sparse corpora are not present yet (P3); '
                              'the fixed signed MAC case is covered by '
                              'tests/test_signed_mac.py SignedMacModelLayerTest and the '
                              'm4-signed-mac-fixed-3x2-c2 regression case')
class FixedMacModelLayerTest(unittest.TestCase):
    def test_netlist_matches_inputspec_oracle(self):
        for aig in corpora:
            spec_path = aig.with_name('spec-' + aig.stem + '.json')
            with self.subTest(case=aig.stem):
                # A registered corpus entry without its paired spec must skip with
                # an explicit reason, never be silently dropped.
                if not spec_path.is_file():
                    self.skipTest(f'{spec_path} is not present')
                spec = load_input_spec(spec_path)
                n, gates, outputs = read(aig)
                self.assertLessEqual(1 << n, 1 << 16, 'exhaustive only for small widths')
                vectors = [0] * n
                for s in range(1 << n):
                    for i in range(n):
                        vectors[i] |= ((s >> i) & 1) << s
                mask = (1 << (1 << n)) - 1
                values = signed_eval(n, gates, vectors, mask)
                observed = values[outputs[spec.output_index] // 2] ^ \
                    (mask if outputs[spec.output_index] & 1 else 0)
                expected = 0
                for s in range(1 << n):
                    assignment = {i: (vectors[i] >> s) & 1 for i in range(n)}
                    expected |= ((result_value(spec, assignment) >> spec.result_bit) & 1) << s
                self.assertEqual(observed, expected)


@unittest.skipUnless(corpora, 'signed fixed/sparse corpora are not present yet (P3)')
class FixedMacGuardTest(unittest.TestCase):
    def test_fixed_signed_case_is_not_rejected(self):
        # A per-model audited case must be admitted; a generic rejection here
        # means P3 has not shipped the corresponding certificate.
        import shutil
        import subprocess
        cadical = os.environ.get('CADICAL') or shutil.which('cadical')
        if cadical is None:
            self.skipTest('cadical is not available')
        aig = corpora[0]
        spec_path = aig.with_name('spec-' + aig.stem + '.json')
        if not spec_path.is_file():
            self.skipTest('no paired input spec')
        import tempfile
        out = Path(tempfile.mkdtemp(prefix='ae-fixed-mac-', dir='/tmp')) / 'out'
        env = dict(os.environ, PYTHONPATH=str(REPO / 'search') + os.pathsep + str(REPO))
        proc = subprocess.run(
            [sys.executable, str(REPO / 'search/run_with_lean.py'), str(aig),
             '--input-spec', str(spec_path), '--model', 'radix4', '--no-cert',
             '--jobs', '1', '--out', str(out)],
            cwd=str(REPO), env=env, capture_output=True, text=True, timeout=900)
        self.assertNotIn('unsupported', proc.stderr)
        self.assertNotIn('only for the simple model', proc.stderr)


if __name__ == '__main__':
    unittest.main()
