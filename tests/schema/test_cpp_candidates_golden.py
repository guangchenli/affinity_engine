"""Python side of the M5 G candidate-discovery golden differential.

The C++ library ships an ``affinity-candidates-golden`` program that replays the
frozen Python oracles in ``tests/schema/golden/candidates.json``: the byte-exact
CPython ``random.Random.getrandbits`` sequence (the C++ fitter now samples the
same training/validation vectors as the Python roster) and the structural
zero-carry bound of ``carry_bound.py``.  This test (1) regenerates the oracle
with ``cpp/tests/gen_candidates_oracles.py`` and asserts the committed copy is in
sync, then (2) runs the C++ binary from the Python suite when it is built.

The end-to-end *roster* differential (C++ ``ae-discover`` vs
``run_carry_discovery.py`` on a frozen frontier package) lives in
``scripts/m5_g_candidate_diff.py``; it is heavier and is run explicitly rather
than in the default suite.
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
GOLDEN = HERE / 'golden' / 'candidates.json'
GENERATOR = REPO / 'cpp' / 'tests' / 'gen_candidates_oracles.py'


def find_binary():
    override = os.environ.get('AE_CANDIDATES_GOLDEN')
    if override:
        path = Path(override)
        return path if path.is_file() else None
    found = shutil.which('affinity-candidates-golden')
    if found:
        return Path(found)
    for candidate in (REPO / 'build' / 'cpp' / 'tests' / 'affinity-candidates-golden',
                      REPO / 'build' / 'affinity-candidates-golden',
                      REPO / 'cpp' / 'build' / 'tests' / 'affinity-candidates-golden'):
        if candidate.is_file():
            return candidate
    return None


class CppCandidatesGoldenTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.binary = find_binary()

    def test_oracle_is_current(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'candidates.json'
            env = dict(os.environ)
            env['PYTHONPATH'] = str(REPO / 'search')
            result = subprocess.run([sys.executable, str(GENERATOR), str(target)],
                                    capture_output=True, text=True, env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(target.read_text()), json.loads(GOLDEN.read_text()),
                             'committed candidate oracle is stale; regenerate it')

    def test_candidates_golden(self):
        if self.binary is None:
            self.skipTest('affinity-candidates-golden not built (set AE_CANDIDATES_GOLDEN)')
        result = subprocess.run([str(self.binary), str(GOLDEN)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, f'{result.stdout}\n{result.stderr}')
        self.assertIn('pass', result.stdout)


if __name__ == '__main__':
    unittest.main()
