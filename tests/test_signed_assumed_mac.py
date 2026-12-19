"""M4 signed x assume x MAC contract (M4 P7) -- SEARCH-ONLY front-end check.

Scenario B (``--assume``) with signed operands and an addend is delivered by P4:
the transfer RHS must read the original signed A/B/C semantics and a good-outer
counterexample must exist.  A dedicated ``examples/assumed_bits/assumed-signed-*``
corpus does not exist, so the suite uses the checked-in signed-MAC corpora
(``examples/signed_mac/signed-mac-*.aig`` paired with their ``spec-*.json``) as
the signed operand source.  When no paired corpus is present it skips with an
explicit reason; when present it checks that the signed+assumed front end is
admitted (no parse-time refusal), reaches execution, and records an assumption
whose base specification is the requested *signed* one.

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

from assumed_spec import load_assumed_spec  # noqa: E402
from input_spec import load_input_spec  # noqa: E402

SIGNED_MAC = REPO / 'examples/signed_mac'


def _corpora():
    if not SIGNED_MAC.is_dir():
        return []
    return [aig for aig in sorted(SIGNED_MAC.glob('signed-mac-*.aig'))
            if aig.with_name('spec-' + aig.stem + '.json').is_file()]


CORPORA = _corpora()


@unittest.skipUnless(CORPORA, 'no signed MAC corpus with a paired input spec is '
                              'present; certified coverage: '
                              'tests/test_conditional_end_to_end.py '
                              'test_signed_mac_assuming_audits (AE_SIGNED_ASSUME=1)')
class SignedAssumedMacTest(unittest.TestCase):
    def test_signed_assume_search_only_is_admitted(self):
        """Search/cofactor front end only -- this does not certify ``macAssuming``."""
        cadical = os.environ.get('CADICAL') or shutil.which('cadical')
        if cadical is None:
            self.skipTest('cadical is not available')
        aig = CORPORA[0]
        spec_path = aig.with_name('spec-' + aig.stem + '.json')
        out = Path(tempfile.mkdtemp(prefix='ae-signed-assume-', dir='/tmp')) / 'out'
        env = dict(os.environ, PYTHONPATH=str(REPO / 'search') + os.pathsep + str(REPO))
        proc = subprocess.run(
            [sys.executable, str(REPO / 'search/run_with_lean.py'), str(aig),
             '--input-spec', str(spec_path), '--assume', 'a:0=0',
             '--model', 'simple', '--no-cert', '--jobs', '1', '--out', str(out)],
            cwd=str(REPO), env=env, capture_output=True, text=True, timeout=900)
        # The signed+assumed front end must be admitted (no parse-time refusal).
        self.assertNotIn('cannot be combined', proc.stderr)
        self.assertNotIn('conflict', proc.stderr)
        self.assertIn(proc.returncode, (0, 2), proc.stdout + proc.stderr)
        # The cofactor front end must still produce the assumption artifact, and
        # its base specification must be the requested *signed* one -- never the
        # unsigned fallback.
        assumption = out / 'cofactor' / 'assumption.json'
        self.assertTrue(assumption.is_file(), 'the cofactor assumption was not produced')
        assumed = load_assumed_spec(assumption)
        self.assertEqual(list(assumed.picks), [('a', 0, 0)])
        self.assertTrue(assumed.base.any_signed())
        self.assertEqual(assumed.base.obj(), load_input_spec(spec_path).obj())
        if proc.returncode == 0:
            status = json.loads((out / 'status.json').read_text())
            self.assertEqual(status['scenario'], 'B')
            self.assertEqual(status['spec'], load_input_spec(spec_path).obj())


if __name__ == '__main__':
    unittest.main()
