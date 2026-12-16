"""C-PR1: ``--module-prefix`` naming isolation.

Two bit products generated under different prefixes must coexist and compile in
a single Lean root, and the empty prefix must reproduce the legacy module names
byte for byte (modulo the CaDiCaL solver log, which is nondeterministic even in
the legacy pipeline).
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

AIG = 'examples/unsigned_irregular_shape/simple-1x1.aig'
CASE = ['--a-width', '1', '--b-width', '1', '--output-index', '0', '--product-bit', '0', '--model', 'simple']
# File suffixes that must match exactly between the legacy and empty-prefix runs.
STABLE = ('.lean', '.json', '.hex', '.cnf')


def _tool(name, env):
    if os.environ.get(env):
        return Path(os.environ[env])
    found = shutil.which(name)
    return Path(found) if found else None


def solver():
    return _tool('cadical', 'CADICAL')


def lean_ready():
    lean = _tool('lean', 'LEAN')
    if lean is None or not lean.is_file():
        return None, []
    if not (REPO / 'lean-foundation' / 'OriginalAIG.olean').is_file():
        return None, []
    lake = Path(os.environ['PAC_SAT_LEAN_DIR']) if os.environ.get('PAC_SAT_LEAN_DIR') else REPO / 'toolchain'
    core = lake / '.lake' / 'build' / 'lib' / 'lean'
    if not (core / 'PacSat.olean').is_file():
        return None, []
    paths = [REPO / 'lean-foundation', core]
    paths += sorted(Path(x) for x in glob(str(lake / '.lake' / 'packages' / '*' / '.lake' / 'build' / 'lib' / 'lean')))
    return lean, paths


def run(cmd, timeout=1200):
    return subprocess.run([sys.executable, *map(str, cmd)], cwd=str(REPO),
                          capture_output=True, text=True, timeout=timeout)


def cpus():
    try:
        return max(1, int(os.environ.get('AFFINITY_ENGINE_CPUS', '1') or 1))
    except ValueError:
        return 1


class WordNamingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cadical = solver()
        if cls.cadical is None:
            raise unittest.SkipTest('cadical is not available')
        extractor = REPO / 'affine-extract'
        if not extractor.exists() and (REPO / 'scripts' / 'build_affine.sh').exists():
            subprocess.run([str(REPO / 'scripts' / 'build_affine.sh')], cwd=str(REPO), check=True)
        sys.path.insert(0, str(SEARCH))
        from input_spec import legacy_unsigned
        cls.base = Path(tempfile.mkdtemp(prefix='ae-word-naming-', dir='/tmp'))
        spec = cls.base / 'spec.json'
        spec.write_text(legacy_unsigned(1, 1, 0, 0).canonical_json() + '\n')
        cls.search = cls.base / 'search-run'
        proc = run([SEARCH / 'run_search.py', REPO / AIG, '--input-spec', spec,
                    '--solver', cls.cadical, '--affine-extractor', extractor,
                    '--jobs', '1', '--seconds', '16', '--refine-attempts', '1',
                    '--recovery-rounds', '4', '--conflicts', '5000000', '--model', 'simple',
                    '--external-only', '--out', cls.search])
        status = cls.search / 'status.json'
        closed = status.is_file() and json.loads(status.read_text()).get('external_terminal') == 'screened'
        if not closed or not (cls.search / 'terminal' / 'result.json').is_file():
            shutil.rmtree(cls.base, ignore_errors=True)
            raise unittest.SkipTest(f'search did not close: {proc.stdout[-800:]}\n{proc.stderr[-800:]}')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, 'base', ''), ignore_errors=True)

    def prepare(self, out, *extra):
        proc = run([SEARCH / 'prepare_lean.py', REPO / AIG, self.search, out,
                    '--solver', self.cadical, *extra])
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return json.loads(self.manifest(out).read_text())

    def manifest(self, out):
        # The manifest follows the module prefix into its subdirectory.
        return next(out.rglob('build-manifest.json'))

    def stable_files(self, root):
        snap = {}
        for path in sorted(root.rglob('*')):
            if path.is_file() and path.suffix in STABLE:
                snap[str(path.relative_to(root))] = path.read_bytes()
        return snap

    def test_empty_prefix_reproduces_the_legacy_names(self):
        # Run both into the *same* directory path so the embedded absolute
        # paths match and only the flag differs.
        path = self.base / 'legacy'
        m0 = self.prepare(path)
        snap0 = self.stable_files(path)
        shutil.rmtree(path)
        m1 = self.prepare(path, '--module-prefix', '')
        snap1 = self.stable_files(path)
        self.assertEqual(sorted(snap0), sorted(snap1))
        for key in snap0:
            self.assertEqual(snap0[key], snap1[key], key)
        # The legacy theorem name is unprefixed.
        self.assertEqual(m0['audit_theorem'], 'AffinityEngine.End2End.mult')
        self.assertEqual(m1['audit_theorem'], 'AffinityEngine.End2End.mult')
        self.assertTrue((path / 'End2End.lean').is_file())
        text = (path / 'End2End.lean').read_text()
        self.assertIn('namespace AffinityEngine.End2End', text)
        self.assertIn('import WeightedChain', text)

    def test_prefixed_names_are_isolated(self):
        root = self.base / 'shared'
        m0 = self.prepare(root, '--module-prefix', 'Bit0')
        m1 = self.prepare(root, '--module-prefix', 'Bit1')
        for k, man in (('Bit0', m0), ('Bit1', m1)):
            entry = Path(man['entry'])
            self.assertTrue(entry.is_file(), entry)
            self.assertEqual(entry, root / k / 'End2End.lean')
            text = entry.read_text()
            self.assertIn(f'namespace AffinityEngine.{k}.End2End', text)
            self.assertIn(f'import {k}.WeightedChain', text)
            self.assertIn(f'import {k}.InputSpec', text)
            self.assertEqual(man['audit_theorem'], f'AffinityEngine.{k}.End2End.mult')
            # Cross-module references in the rows root are prefixed too.
            self.assertTrue((root / 'rows' / k / 'FreshRow0.lean').is_file())
            self.assertIn(f'import {k}.FreshWord', (root / 'rows' / k / 'FreshRow0.lean').read_text())

    def test_two_prefixes_compile_in_one_root(self):
        lean, lean_paths = lean_ready()
        if lean is None:
            self.skipTest('the Lean toolchain/foundation is not built')
        root = self.base / 'compile'
        manifests = [self.prepare(root, '--module-prefix', k) for k in ('Bit0', 'Bit1')]
        for man in manifests:
            audit = man['audit_theorem']
            oleans = self.base / ('oleans-' + audit)
            logs = self.base / ('logs-' + audit)
            cmd = [SEARCH / 'lean_build_graph.py', man['entry'], '--roots', *man['roots'],
                   '--lean', lean, '--oleans', oleans, '--logs', logs, '--audit', audit,
                   '--jobs', '1', '--cpus', str(cpus())]
            for p in lean_paths:
                cmd += ['--lean-path', p]
            proc = run(cmd)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            index = json.loads((logs / 'index.json').read_text())
            self.assertTrue(index['independently_audited'], index)


if __name__ == '__main__':
    unittest.main()
