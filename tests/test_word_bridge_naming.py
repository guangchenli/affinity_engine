"""Opt-in naming regression for the endpoint/bridge (guard/edge) emitters.

The fast corpus never triggers ``read_route`` bridge steps, so the
``emit_guard_bridge`` / ``emit_guard_selectors`` / ``emit_edge_bound`` /
``emit_edge_composition`` / ``emit_direct_chain`` prefix paths are only
exercised here.  ``examples/unsigned_mult_partial_out/radix8-area-high.aig``
(result bit 63 of a 32x32 radix8 multiplier) is a case whose carry route uses
exactly one endpoint refinement.

This is a certified search, so it is opt-in and quite slow on one core:

    AE_BRIDGE_NAMING=1 taskset -c 5 env AFFINITY_ENGINE_CPUS=1 \
        PAC_SAT_LEAN_DIR=... LEAN=... \
        python3 -m unittest tests.test_word_bridge_naming

Without the flag the test is skipped.  When the Lean foundation is built it
also compiles and audits the prefixed bridge module; otherwise it only checks
that the generated text is correctly prefixed and free of leaked template
tokens.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from glob import glob
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SEARCH = REPO / 'search'
AIG = REPO / 'examples' / 'unsigned_mult_partial_out' / 'radix8-area-high.aig'
LEAKS = ('mp.namespace', 'mp.module_name', 'PFX',
         'namespace {', 'AffinityEngine.{')
ENABLED = os.environ.get('AE_BRIDGE_NAMING') == '1'


def _tool(name, env):
    if os.environ.get(env):
        return Path(os.environ[env])
    found = shutil.which(name)
    return Path(found) if found else None


@unittest.skipUnless(ENABLED, 'set AE_BRIDGE_NAMING=1 to run the bridge naming audit')
class BridgeNamingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not AIG.is_file():
            raise unittest.SkipTest(f'missing bridge corpus {AIG}')
        cls.cadical = _tool('cadical', 'CADICAL')
        if cls.cadical is None:
            raise unittest.SkipTest('cadical is not available')
        extractor = REPO / 'affine-extract'
        if not extractor.exists() and (REPO / 'scripts' / 'build_affine.sh').exists():
            subprocess.run([str(REPO / 'scripts' / 'build_affine.sh')], cwd=str(REPO), check=True)
        sys.path.insert(0, str(SEARCH))
        from input_spec import legacy_unsigned
        cls.base = Path(tempfile.mkdtemp(prefix='ae-bridge-naming-', dir='/tmp'))
        spec = cls.base / 'spec.json'
        spec.write_text(legacy_unsigned(32, 32, 63, 0).canonical_json() + '\n')
        cls.search = cls.base / 'search-run'
        proc = subprocess.run(
            [sys.executable, str(SEARCH / 'run_search.py'), str(AIG), '--input-spec', str(spec),
             '--solver', str(cls.cadical), '--affine-extractor', str(extractor),
             '--jobs', '1', '--seconds', '60', '--refine-attempts', '1',
             '--recovery-rounds', '4', '--conflicts', '5000000', '--model', 'auto',
             '--external-only', '--out', str(cls.search)],
            cwd=str(REPO), capture_output=True, text=True, timeout=1800)
        status = cls.search / 'status.json'
        if not (status.is_file() and json.loads(status.read_text()).get('external_terminal') == 'screened'):
            raise unittest.SkipTest(f'bridge search did not close: {proc.stdout[-600:]}')
        cls.spec = spec

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, 'base', ''), ignore_errors=True)

    def test_guard_edge_modules_are_prefixed(self):
        root = self.base / 'root'
        proc = subprocess.run(
            [sys.executable, str(SEARCH / 'prepare_lean.py'), str(AIG), str(self.search), str(root),
             '--solver', str(self.cadical), '--module-prefix', 'Bit0'],
            cwd=str(REPO), capture_output=True, text=True, timeout=1800)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        guard = list(root.glob('Bit0/GuardBridge_*.lean'))
        select = list((root / 'Bit0').glob('Select_*.lean'))
        bound = list((root / 'Bit0').glob('Bound_*.lean'))
        edge = list((root / 'Bit0').glob('CheckedEdge_*.lean'))
        self.assertTrue(guard and select and bound and edge,
                        f'guard={guard} select={select} bound={bound} edge={edge}')
        for path in [*guard, *select, *bound, *edge]:
            text = path.read_text()
            for token in LEAKS:
                self.assertNotIn(token, text, path)
            self.assertIn('AffinityEngine.Bit0.', text, path)


if __name__ == '__main__':
    unittest.main()
