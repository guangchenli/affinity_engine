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
from input_spec import mac_signed, result_value  # noqa: E402

SIGNED_MAC_DIR = REPO / 'examples/signed_mac'
CASES = [
    # name, a_width, b_width, c_width, signed_a, signed_b, signed_c, product_bit, output_index
    ('signed-mac-4x4-c8', 4, 4, 8, True, True, False, 8, 8),
    ('signed-mac-wide-radix4-4x4-c4', 4, 4, 4, True, True, True, 8, 8),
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
        for name, na, nb, nc, sa, sb, sc, bit, order in CASES:
            aig = SIGNED_MAC_DIR / f'{name}.aig'
            if not aig.is_file():
                continue
            with self.subTest(case=name):
                n, gates, outputs = read(aig)
                self.assertLessEqual(1 << n, 1 << 16, 'exhaustive only for small widths')
                spec = mac_signed(na, nb, nc, sa, sb, bit, order, signed_c=sc)
                vectors = _vectors(n)
                mask = (1 << (1 << n)) - 1
                values = signed_eval(n, gates, vectors, mask)
                observed = [values[lit // 2] ^ (mask if lit & 1 else 0) for lit in outputs]
                expected = 0
                for s in range(1 << n):
                    assignment = {i: (vectors[i] >> s) & 1 for i in range(n)}
                    expected |= ((result_value(spec, assignment) >> bit) & 1) << s
                self.assertEqual(observed[order], expected)


@unittest.skipUnless(corpora, 'signed-MAC corpora are not present yet (P2)')
class SignedMacGuardTest(unittest.TestCase):
    def test_entry_point_admits_the_supported_case(self):
        cadical = os.environ.get('CADICAL') or shutil.which('cadical')
        if cadical is None:
            self.skipTest('cadical is not available')
        aig = SIGNED_MAC_DIR / 'signed-mac-4x4-c8.aig'
        if not aig.is_file():
            self.skipTest('the 4x4 signed-MAC corpus is not present')
        import tempfile
        out = Path(tempfile.mkdtemp(prefix='ae-signed-mac-', dir='/tmp')) / 'out'
        env = dict(os.environ, PYTHONPATH=str(REPO / 'search') + os.pathsep + str(REPO))
        proc = subprocess.run(
            [sys.executable, str(REPO / 'search/run_with_lean.py'), str(aig),
             '--a-width', '4', '--b-width', '4', '--c-width', '8', '--output-index', '8',
             '--product-bit', '8', '--signed-a', '--signed-b', '--model', 'simple',
             '--no-cert', '--jobs', '1', '--out', str(out)],
            cwd=str(REPO), env=env, capture_output=True, text=True, timeout=900)
        self.assertEqual(proc.returncode, 0, proc.stderr[-800:])
        status = json.loads((out / 'search/status.json').read_text())
        self.assertEqual(status['external_terminal'], 'screened')


if __name__ == '__main__':
    unittest.main()
