import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

REPO = Path(__file__).resolve().parents[1]


def run_mac(*extra):
    """Run the MAC search for one bit and return the terminal result."""
    with TemporaryDirectory() as d:
        out = str(Path(d) / 'out')
        p = subprocess.run([sys.executable, str(REPO / 'search' / 'run_with_lean.py'),
                            'examples/mac/mac-u-2x3-c4.aig', '--a-width', '2', '--b-width', '3',
                            *extra, '--jobs', '4', '--solver-seconds', '16', '--no-cert', '--out', out],
                           cwd=str(REPO), capture_output=True, text=True)
        result = Path(out) / 'search' / 'terminal' / 'result.json'
        if not result.is_file():
            raise AssertionError(f'rc={p.returncode}\n{p.stdout[-2000:]}\n{p.stderr[-2000:]}')
        return json.loads(result.read_text())


class MacNegativeTest(unittest.TestCase):
    def test_correct_mapping_screens(self):
        result = run_mac('--c-width', '4', '--product-bit', '0', '--output-index', '0')
        self.assertTrue(result['closed_by_external_screen'])

    def test_wrong_output_mapping_produces_a_counterexample(self):
        # PO0 is result bit 0; claiming it is result bit 1 is false, so the
        # terminal must find a counterexample instead of closing.
        result = run_mac('--c-width', '4', '--product-bit', '1', '--output-index', '0')
        self.assertFalse(result['closed_by_external_screen'])
        self.assertTrue(any('counterexample' in a.get('status', '') for a in result.get('attempts', [])),
                        result.get('attempts'))


if __name__ == '__main__':
    unittest.main()
