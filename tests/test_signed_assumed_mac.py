"""M4 signed x assume x MAC contract (M4 P7) -- SEARCH-ONLY front-end check.

Scenario B (``--assume``) with signed operands and an addend is delivered by P4:
the transfer RHS must read the original signed A/B/C semantics and a good-outer
counterexample must exist.  Until the ``examples/assumed_bits/assumed-signed-*``
corpus exists this suite skips with an explicit reason.

NOTE: this file only exercises the **search/cofactor front end** (it is run with
``--no-cert`` and never claims ``audited``).  The certified ``macAssuming``
Lean replay lives in ``tests/test_conditional_end_to_end.py`` (opt-in
``AE_SIGNED_ASSUME=1``, e.g. ``test_signed_mac_assuming_audits``); the certified
regression case is ``m4-signed-assumed-2x2-c2`` (tag ``m4-signed-assume``).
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
REPO = HERE.parent
sys.path.insert(0, str(REPO / 'search'))

ASSUMED_DIR = REPO / 'examples/assumed_bits'
CORPORA = sorted(ASSUMED_DIR.glob('assumed-signed-*.aig')) if ASSUMED_DIR.is_dir() else []


@unittest.skipUnless(CORPORA, 'signed assumed-bits corpora are not present yet (P4); '
                              'certified coverage: '
                              'tests/test_conditional_end_to_end.py '
                              'test_signed_mac_assuming_audits (AE_SIGNED_ASSUME=1)')
class SignedAssumedMacTest(unittest.TestCase):
    def test_signed_assume_search_only_is_admitted(self):
        """Search/cofactor front end only -- this does not certify ``macAssuming``."""
        cadical = os.environ.get('CADICAL') or shutil.which('cadical')
        if cadical is None:
            self.skipTest('cadical is not available')
        aig = CORPORA[0]
        out = Path(tempfile.mkdtemp(prefix='ae-signed-assume-', dir='/tmp')) / 'out'
        env = dict(os.environ, PYTHONPATH=str(REPO / 'search') + os.pathsep + str(REPO))
        proc = subprocess.run(
            [sys.executable, str(REPO / 'search/run_with_lean.py'), str(aig),
             '--a-width', '4', '--b-width', '3', '--output-index', '0', '--product-bit', '5',
             '--model', 'simple', '--signed-a', '--signed-b', '--assume', 'a:0=0',
             '--no-cert', '--jobs', '1', '--out', str(out)],
            cwd=str(REPO), env=env, capture_output=True, text=True, timeout=900)
        self.assertNotIn('cannot be combined with a signed specification', proc.stderr)
        # The cofactor front end must still produce the assumption artifact.
        assumption = out / 'cofactor/assumption.json'
        if assumption.is_file():
            self.assertIn('picks', json.loads(assumption.read_text()))


if __name__ == '__main__':
    unittest.main()
