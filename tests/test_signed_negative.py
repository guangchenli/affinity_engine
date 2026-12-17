"""Signedness soundness gate (line A / A-PR2): wrong signedness cannot pass.

Declaring the wrong operand signedness on a real netlist must not close: the
terminal finds a counterexample instead. The positive control confirms that the
correct signedness does close on the same output.
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

REPO = Path(__file__).resolve().parents[1]

AIG = 'examples/signed_multipliers/signed-genmul_4x4_signed.aig'
CASE = ['--a-width', '4', '--b-width', '4', '--product-bit', '7', '--output-index', '7']


def run_case(*extra):
    with TemporaryDirectory(dir='/tmp') as d:
        out = str(Path(d) / 'out')
        proc = subprocess.run(
            [sys.executable, str(REPO / 'search' / 'run_with_lean.py'), AIG, *CASE,
             '--model', 'simple', *extra, '--no-cert', '--jobs', '1',
             '--solver-seconds', '16', '--out', out],
            cwd=str(REPO), capture_output=True, text=True)
        result = Path(out) / 'search' / 'terminal' / 'result.json'
        if not result.is_file():
            raise AssertionError(f'rc={proc.returncode}\n{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}')
        return json.loads(result.read_text())


class SignedNegativeTest(unittest.TestCase):
    def test_correct_signedness_screens(self):
        result = run_case('--signed-a', '--signed-b')
        self.assertTrue(result['closed_by_external_screen'])

    def test_wrong_signedness_produces_a_counterexample(self):
        # The netlist is a signed multiplier; claiming the unsigned product
        # must fail with a counterexample, never close.
        result = run_case()
        self.assertFalse(result['closed_by_external_screen'])
        self.assertTrue(any('counterexample' in a.get('status', '')
                            for a in result.get('attempts', [])),
                        result.get('attempts'))


class SignedResumeTest(unittest.TestCase):
    def test_resume_rejects_a_signedness_mismatch(self):
        with TemporaryDirectory(dir='/tmp') as d:
            out = str(Path(d) / 'out')
            first = subprocess.run(
                [sys.executable, str(REPO / 'search' / 'run_with_lean.py'), AIG, *CASE,
                 '--signed-a', '--signed-b', '--model', 'simple', '--no-cert',
                 '--jobs', '1', '--solver-seconds', '16', '--out', out],
                cwd=str(REPO), capture_output=True, text=True)
            self.assertEqual(first.returncode, 0, first.stderr)
            resume = subprocess.run(
                [sys.executable, str(REPO / 'search' / 'run_with_lean.py'), AIG, *CASE,
                 '--model', 'simple', '--resume-lean', '--signed-a', '--out', out],
                cwd=str(REPO), capture_output=True, text=True)
            self.assertNotEqual(resume.returncode, 0)
            self.assertIn('do not match the saved search specification', resume.stderr)


if __name__ == '__main__':
    unittest.main()
