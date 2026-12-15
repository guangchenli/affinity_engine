import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

REPO = Path(__file__).resolve().parents[1]

AIG = 'examples/mac/mac-u-2x3-c4.aig'


def run_mac(aig, a_width, b_width, *extra):
    """Run the MAC search for one bit and return the terminal result."""
    with TemporaryDirectory() as d:
        out = str(Path(d) / 'out')
        p = subprocess.run([sys.executable, str(REPO / 'search' / 'run_with_lean.py'), aig,
                            '--a-width', str(a_width), '--b-width', str(b_width),
                            *extra, '--jobs', '4', '--solver-seconds', '16', '--no-cert', '--out', out],
                           cwd=str(REPO), capture_output=True, text=True)
        result = Path(out) / 'search' / 'terminal' / 'result.json'
        if not result.is_file():
            raise AssertionError(f'rc={p.returncode}\n{p.stdout[-2000:]}\n{p.stderr[-2000:]}')
        return json.loads(result.read_text())


class MacNegativeTest(unittest.TestCase):
    def test_correct_mapping_screens(self):
        result = run_mac(AIG, 2, 3, '--c-width', '4', '--product-bit', '0', '--output-index', '0')
        self.assertTrue(result['closed_by_external_screen'])

    def test_wrong_output_mapping_produces_a_counterexample(self):
        # PO0 is result bit 0; claiming it is result bit 1 is false, so the
        # terminal must find a counterexample instead of closing.
        result = run_mac(AIG, 2, 3, '--c-width', '4', '--product-bit', '1', '--output-index', '0')
        self.assertFalse(result['closed_by_external_screen'])
        self.assertTrue(any('counterexample' in a.get('status', '') for a in result.get('attempts', [])),
                        result.get('attempts'))

    def test_wrong_c_claim_produces_a_counterexample(self):
        # Same 16 primary inputs as a 4x4 MAC with C=8, but the claim splits the
        # operands b=8, c=4, misplacing C, so the claimed A*B+C bit is false.
        # (A wrong C WIDTH instead (e.g. c=2) fails an input-count check and is
        # rejected at the spec layer, not by a counterexample.)
        result = run_mac('examples/mac/mac-u-4x4-c8.aig', 4, 8,
                         '--c-width', '4', '--product-bit', '0', '--output-index', '0')
        self.assertFalse(result['closed_by_external_screen'])
        self.assertTrue(any('counterexample' in a.get('status', '') for a in result.get('attempts', [])),
                        result.get('attempts'))


if __name__ == '__main__':
    unittest.main()
