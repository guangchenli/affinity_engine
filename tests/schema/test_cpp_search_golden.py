"""Python side of the M5 P2 search-core golden differential.

The C++ library ships an ``affinity-search-golden`` program that replays the
deterministic P2.1 checkpoints (frontier linear algebra, the carry-edge range
claim ``0 <= T < (width_b+1)*D - width_a``, the beam rewriter trace and the
terminal selection) against the Python oracles in
``tests/schema/golden/search_edge.json``.  This test (1) regenerates the oracle
with ``cpp/tests/gen_search_oracles.py`` and asserts the committed copy is in
sync, then (2) runs the C++ binary from the Python suite when it is built.

When the binary is absent the run-half skips; the oracle half still pins the
Python reference.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
GOLDEN = HERE / 'golden' / 'search_edge.json'
GENERATOR = REPO / 'cpp' / 'tests' / 'gen_search_oracles.py'


def find_binary():
    override = os.environ.get('AE_SEARCH_GOLDEN')
    if override:
        path = Path(override)
        return path if path.is_file() else None
    found = shutil.which('affinity-search-golden')
    if found:
        return Path(found)
    for candidate in (REPO / 'build' / 'cpp' / 'tests' / 'affinity-search-golden',
                      REPO / 'build' / 'affinity-search-golden',
                      REPO / 'cpp' / 'build' / 'tests' / 'affinity-search-golden'):
        if candidate.is_file():
            return candidate
    return None


class CppSearchGoldenTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.binary = find_binary()

    def test_oracle_is_current(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'search_edge.json'
            env = dict(os.environ)
            env['PYTHONPATH'] = str(REPO / 'search')
            result = subprocess.run([sys.executable, str(GENERATOR), str(target)],
                                    capture_output=True, text=True, env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(target.read_text()), json.loads(GOLDEN.read_text()),
                             'committed search oracle is stale; regenerate it')

    def test_search_golden(self):
        if self.binary is None:
            self.skipTest('affinity-search-golden not built (set AE_SEARCH_GOLDEN)')
        result = subprocess.run([str(self.binary), str(GOLDEN)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, f'{result.stdout}\n{result.stderr}')
        self.assertIn('OK', result.stdout)


if __name__ == '__main__':
    unittest.main()
