"""Python side of the M5 P1 golden differential (Python/C++ cross-check).

The C++ library ships a ``affinity-golden-diff`` program that validates the C++
AIGER/DIMACS, affine, specification and semantic behaviour against the frozen
oracles in ``tests/schema/golden/``.  This test runs that same binary from the
Python suite when it has been built, so both entry points (CTest and
``unittest``) exercise one differential.  When the binary is absent (the C++
library not built) the test skips rather than failing: the in-tree Python golden
suites still pin the Python oracle.

Build the binary with::

    cmake -S . -B build && cmake --build build --target affinity-golden-diff

or set ``AE_GOLDEN_DIFF`` to its path.
"""
import os
import shutil
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
GOLDEN = HERE / 'golden'

CASES = {
    'aiger': GOLDEN / 'aiger_cases.json',
    'affine': GOLDEN / 'affine_linear.json',
    'spec': GOLDEN / 'legacy_fixtures.json',
    'diff': GOLDEN / 'python_cpp_diff.json',
}


def find_binary():
    override = os.environ.get('AE_GOLDEN_DIFF')
    if override:
        path = Path(override)
        return path if path.is_file() else None
    found = shutil.which('affinity-golden-diff')
    if found:
        return Path(found)
    for candidate in (REPO / 'build' / 'cpp' / 'tests' / 'affinity-golden-diff',
                      REPO / 'build' / 'affinity-golden-diff',
                      REPO / 'cpp' / 'build' / 'tests' / 'affinity-golden-diff'):
        if candidate.is_file():
            return candidate
    return None


class CppGoldenDiffTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.binary = find_binary()

    def _run(self, mode, path):
        if self.binary is None:
            self.skipTest('affinity-golden-diff not built (set AE_GOLDEN_DIFF)')
        result = subprocess.run([str(self.binary), mode, str(path)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         f'{mode}: {result.stdout}\n{result.stderr}')
        self.assertIn('OK', result.stdout, mode)

    def test_aiger_golden(self):
        self._run('aiger', CASES['aiger'])

    def test_affine_golden(self):
        self._run('affine', CASES['affine'])

    def test_spec_golden(self):
        self._run('spec', CASES['spec'])

    def test_python_cpp_diff(self):
        self._run('diff', CASES['diff'])


if __name__ == '__main__':
    unittest.main()
