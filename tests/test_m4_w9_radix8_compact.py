"""M4 W9 regression: a radix8 fixed compact MAC searches and audits.

``fixed_signed(2, 2, ['a:0=0'], True, True, c_width=2, signed_c=True,
layout='compact')`` generates a ``radix8`` reference whose row reuses one
synthesized reference literal (``2``) at several slots while the augmented AIG
carries different physical literals there (a const-folded gate).  ``column_peel``
resolved the slots positionally; ``run_raw_frontier`` reinterpreted a reference
literal globally through ``dict(aliases)``, so the first compressor step
consumed ``[2, 30]`` at column 4 while the frontier had already rewritten that
``2`` to ``67`` -- ``ValueError: Compressor consumes unavailable token``.

Both sides now build the frontier through the one shared
``column_peel.frontier_tokens`` map, so the compressor trace and the Lean
``wpLinear`` frontier share a single reference-literal semantics.

The end-to-end kernel audit is opt-in::

    AE_M4_W9_RADIX8=1 PAC_SAT_LEAN_DIR=... LEAN=... \
        python3 -m unittest tests.test_m4_w9_radix8_compact
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SEARCH = REPO / 'search'
sys.path.insert(0, str(SEARCH))
sys.path.insert(0, str(REPO))

ENABLED = os.environ.get('AE_M4_W9_RADIX8') == '1'


def _case(directory):
    from tests.test_signed_mac import _synthetic_aig
    from input_spec import fixed_signed
    spec = fixed_signed(2, 2, ['a:0=0'], True, True, c_width=2, signed_c=True,
                        layout='compact')
    return _synthetic_aig(spec, 'radix8', False, directory), spec


def _cadical():
    return os.environ.get('CADICAL') or shutil.which('cadical')


class FrontendAliasSharedTest(unittest.TestCase):
    """The peel and the frontier builder share one token map."""

    def test_run_raw_frontier_imports_shared_builder(self):
        source = (SEARCH / 'run_raw_frontier.py').read_text()
        self.assertIn('from column_peel import frontier_tokens', source)


class Radix8CompactSearchTest(unittest.TestCase):
    """The search closes instead of raising the alias mismatch."""

    def test_fixed_compact_radix8_searches(self):
        if _cadical() is None:
            self.skipTest('cadical is not available')
        with tempfile.TemporaryDirectory(dir='/tmp') as directory:
            (aig, specfile), spec = _case(directory)
            out = Path(directory) / 'out'
            env = dict(os.environ, PYTHONPATH=str(SEARCH) + os.pathsep + str(REPO))
            proc = subprocess.run(
                [sys.executable, str(SEARCH / 'run_with_lean.py'), str(aig),
                 '--input-spec', str(specfile), '--model', 'radix8', '--no-cert',
                 '--jobs', '1', '--cpus', '2', '--solver-seconds', '30',
                 '--out', str(out)],
                cwd=str(REPO), env=env, capture_output=True, text=True, timeout=900)
            status = out / 'status.json'
            self.assertTrue(status.is_file(),
                            proc.stdout[-1500:] + proc.stderr[-1500:])
            data = json.loads(status.read_text())
            self.assertEqual(data['external_terminal'], 'screened')


@unittest.skipUnless(ENABLED, 'set AE_M4_W9_RADIX8=1 for the certified radix8 audit')
class Radix8CompactAuditTest(unittest.TestCase):
    """Opt-in end-to-end LRAT + independent Lean audit for the counterexample."""

    def test_fixed_compact_radix8_audits(self):
        if _cadical() is None:
            self.skipTest('cadical is not available')
        core = Path(os.environ.get('PAC_SAT_LEAN_DIR', REPO / 'toolchain')) / \
            '.lake' / 'build' / 'lib' / 'lean'
        if not (core / 'PacSat.olean').is_file():
            self.skipTest('the Lean toolchain is not built')
        with tempfile.TemporaryDirectory(dir='/tmp') as directory:
            (aig, specfile), spec = _case(directory)
            out = Path(directory) / 'out'
            env = dict(os.environ, PYTHONPATH=str(SEARCH) + os.pathsep + str(REPO),
                       LEAN=os.environ.get('LEAN', 'lean'))
            proc = subprocess.run(
                [sys.executable, str(SEARCH / 'run_with_lean.py'), str(aig),
                 '--input-spec', str(specfile), '--model', 'radix8',
                 '--jobs', '1', '--cpus', '2', '--solver-seconds', '30',
                 '--lean-seconds', '900', '--out', str(out)],
                cwd=str(REPO), env=env, capture_output=True, text=True, timeout=2400)
            status = out / 'status.json'
            self.assertTrue(status.is_file(),
                            proc.stdout[-1500:] + proc.stderr[-1500:])
            data = json.loads(status.read_text())
            self.assertEqual(data['lean_end_to_end'], 'audited', data)
            index = json.loads((out / 'lean-audit' / 'index.json').read_text())
            self.assertTrue(index['independently_audited'])
            self.assertEqual(index.get('blocked'), {})


if __name__ == '__main__':
    unittest.main()
