"""M4 W14: close the fifth-audit B3 (private/public name collision) and B1
(source-root shadowing) blockers.

B3 (``lean_build_graph.py``): the native-provenance introspection now records
each verdict keyed by the stub's *complete* Lean declaration name instead of the
``privateToUserName`` fold, so a hand-written public ``Foo._native...ax_1_1 :
False`` and a genuine private ``_private.Child.0.Foo._native...ax_1_1`` are
distinct records.  A user-name ambiguity (more than one distinct declaration
folding onto the queried name), a repeated complete name with conflicting
verdicts, and a ``#print axioms`` set whose distinct printed tokens fold to one
user name are all refused rather than last-wins/collapsed.  The genuine
``by native_decide`` -- public or private -- still audits.

B1 (``emit_word_aggregate.py`` / ``lean_build_graph.py``): a logical module may
no longer resolve to two generated sources under the ordered roots (the compiler
would silently pick the first while a fixed-location verifier read a different
one).  The verifier resolves each spec module through the same ordered roots the
rebuild compiles, verifies the *resolved* path's content against the requested
regeneration, and compares the rebuild's recorded source hashes against those
expectations.

The cheap tests are Lean-free; the counterexample replays that need Lean are
skipped when no ``lean`` executable is on the path.
"""
import hashlib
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

import emit_word_aggregate as agg          # noqa: E402
import lean_build_graph as lbg             # noqa: E402
from word_spec import load_word_spec       # noqa: E402

WORD_SPEC = REPO / 'examples' / 'word' / 'word-s-2x2-c2-full.spec.json'


def _lean():
    if os.environ.get('LEAN'):
        return Path(os.environ['LEAN'])
    found = shutil.which('lean')
    return Path(found) if found else None


class ProvenanceCollisionParsingTest(unittest.TestCase):
    """B3: parsing must preserve full identities and refuse collapsed ones."""

    def test_verdict_is_ambiguity_aware(self):
        # The exact re-audit collision: a hand-written public stub (fail) and a
        # genuine private stub (ok) share the printed user name.  The query must
        # be refused, not resolved by an exact/suffix short-circuit, in *either*
        # line order.
        for report in (
                {'Foo._native.native_decide.ax_1_1': 'fail:parent-Foo-missing',
                 '_private.Child.0.Foo._native.native_decide.ax_1_1': 'ok'},
                {'_private.Child.0.Foo._native.native_decide.ax_1_1': 'ok',
                 'Foo._native.native_decide.ax_1_1': 'fail:parent-Foo-missing'}):
            self.assertEqual(
                lbg.native_provenance_verdict('Foo._native.native_decide.ax_1_1', report),
                'ambiguous')

    def test_unique_private_and_public_entries_still_resolve(self):
        self.assertEqual(
            lbg.native_provenance_verdict(
                'AffinityEngine.Bit0.X.ax_1_1',
                {'_private.rows.Bit0.0.AffinityEngine.Bit0.X.ax_1_1': 'ok'}),
            'ok')
        self.assertEqual(
            lbg.native_provenance_verdict(
                'Foo._native.native_decide.ax_1_1',
                {'Foo._native.native_decide.ax_1_1': 'ok'}),
            'ok')
        self.assertEqual(
            lbg.native_provenance_verdict('Z.ax_1_1', {}), 'missing')

    def test_conflicting_full_name_records_are_marked(self):
        report = lbg.parse_native_provenance(
            'NATIVE_PROVENANCE X ok\nNATIVE_PROVENANCE X fail:parent-X-missing\n')
        self.assertEqual(report['X'], 'ambiguous:conflicting')

    def test_folded_print_tokens_are_unparsable(self):
        # ``Foo...ax_1_1`` (public) and ``Foo...ax_1_1✝`` (private) are two
        # distinct declarations; collapsing them into a frozenset would drop one.
        name, axioms, _ = lbg.parse_axiom_report(
            "'bad' depends on axioms: [Foo._native.native_decide.ax_1_1,\n"
            " Foo._native.native_decide.ax_1_1\u271d]\n")
        self.assertIsNone(axioms)

    def test_single_marked_token_is_still_parsed(self):
        _, axioms, _ = lbg.parse_axiom_report(
            "'x' depends on axioms: [AffinityEngine.Bit0.FreshRow0.localOK."
            "_native.native_decide.ax_1_1\u271d]\n")
        self.assertEqual(axioms,
                         frozenset({'AffinityEngine.Bit0.FreshRow0.localOK.'
                                    '_native.native_decide.ax_1_1'}))


class DuplicateResolutionTest(unittest.TestCase):
    """B1: one logical module must resolve to exactly one source path."""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix='ae-w14-dup-', dir='/tmp'))

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def _roots_with(self, modules, roots):
        for rel, root in roots:
            d = self.base / root / 'Bit0'
            d.mkdir(parents=True, exist_ok=True)
            for name in modules:
                (d / f'{name}.lean').write_text(f'-- {root} {name}\n')

    def test_unique_resolution_returns_the_source(self):
        self._roots_with(['FreshWord'], [('FreshWord', 'rows')])
        resolved = lbg.find_source('Bit0.FreshWord', [self.base, self.base / 'rows'])
        self.assertEqual(resolved, (self.base / 'rows' / 'Bit0' / 'FreshWord.lean'))

    def test_shadowing_duplicate_is_refused(self):
        self._roots_with(['FreshWord'], [('FreshWord', ''), ('FreshWord', 'rows')])
        with self.assertRaises(lbg.AmbiguousModule):
            lbg.find_source('Bit0.FreshWord', [self.base, self.base / 'rows'])

    def test_build_plan_refuses_shadowed_module(self):
        self._roots_with(['End2End', 'FreshWord', 'FreshRow0'],
                         [('End2End', ''), ('FreshRow0', ''), ('FreshWord', ''),
                          ('FreshWord', 'rows'), ('FreshRow0', 'rows')])
        (self.base / 'Bit0' / 'End2End.lean').write_text(
            'import Bit0.FreshWord\nimport Bit0.FreshRow0\n')
        with self.assertRaises(lbg.AmbiguousModule):
            lbg.build_plan('Bit0.End2End', [self.base, self.base / 'rows'])


class BuilderDuplicateResolutionTest(unittest.TestCase):
    """B1: the builder CLI refuses an ambiguous module resolution."""

    @classmethod
    def setUpClass(cls):
        cls.lean = _lean()
        if cls.lean is None:
            raise unittest.SkipTest('no lean executable available')

    def test_shadowed_module_fails_the_build(self):
        base = Path(tempfile.mkdtemp(prefix='ae-w14-cli-', dir='/tmp'))
        try:
            (base / 'A.lean').write_text('import B\n')
            (base / 'B.lean').write_text('def b : Nat := 1\n')
            (base / 'rows').mkdir()
            (base / 'rows' / 'B.lean').write_text('def b : Nat := 2\n')
            env = dict(os.environ, PYTHONPATH=str(SEARCH) + os.pathsep + str(REPO))
            env.setdefault('PAC_SAT_LEAN_DIR', str(REPO / 'toolchain'))
            proc = subprocess.run(
                [sys.executable, str(SEARCH / 'lean_build_graph.py'), str(base / 'A.lean'),
                 '--roots', str(base), str(base / 'rows'), '--lean', str(self.lean),
                 '--oleans', str(base / 'oleans'), '--logs', str(base / 'logs'),
                 '--audit', 'b', '--seconds', '240'],
                cwd=str(REPO), env=env, capture_output=True, text=True, timeout=300)
            self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn('resolves to', proc.stderr + proc.stdout)
        finally:
            shutil.rmtree(base, ignore_errors=True)


class BindResolvedSourceTest(unittest.TestCase):
    """B1: the verifier resolves the same path the rebuild will compile."""

    MODULES = ('FreshWord', 'FreshRow0', 'InputSpec')

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix='ae-w14-bind-', dir='/tmp'))
        self.run = self.base / 'run'
        (self.run / 'search' / 'frontier').mkdir(parents=True)
        (self.run / 'search' / 'frontier' / 'augmented.aig').write_bytes(b'aug')
        (self.run / 'proof-source' / 'Bit0').mkdir(parents=True)
        (self.run / 'proof-source' / 'Bit0' / 'arithmetic-rows.json').write_text('[]')
        spec = load_word_spec(WORD_SPEC)
        self.per = spec.per_bit(spec.po_map[0].result_bit)
        self.meta = ('simple', False, ())
        self._orig_emitter = agg._emitter
        agg._emitter = self._fake_emitter

    def tearDown(self):
        agg._emitter = self._orig_emitter
        shutil.rmtree(self.base, ignore_errors=True)

    def _fake_emitter(self, cmd, prefix, what):
        if cmd[1].endswith('emit_booth_math.py'):
            d = Path(cmd[4])
        else:
            d = Path(cmd[2]).parent
        d.mkdir(parents=True, exist_ok=True)
        for name in self.MODULES:
            (d / f'{name}.lean').write_text(f'-- regenerated {name}\n')

    def _write(self, root, name, content):
        d = self.run / root / 'Bit0'
        d.mkdir(parents=True, exist_ok=True)
        path = d / f'{name}.lean'
        path.write_text(content)
        return path

    def _audit(self):
        digests = {}
        # The regenerated bytes are deterministic; reproduce them for the index.
        for name in self.MODULES:
            digests[f'Bit0.{name}'] = hashlib.sha256(
                f'-- regenerated {name}\n'.encode()).hexdigest()
        return {'proof_artifacts': {k: {'source_sha256': v} for k, v in digests.items()}}

    def test_resolved_path_content_is_verified(self):
        for name in self.MODULES:
            self._write('proof-source/rows', name, f'-- regenerated {name}\n')
        expected = agg.bind_imported_sources(
            self.run, 'Bit0', self.per, self.meta, self._audit(),
            [str(self.run / 'proof-source'), str(self.run / 'proof-source' / 'rows')])
        self.assertEqual(set(expected), set(self.MODULES))

    def test_shadowed_genuine_source_is_refused(self):
        # Genuine (original) modules under the *first* root and regenerated under
        # the second: the old fixed-location verifier checked the second and the
        # compiler silently used the first.  Now the duplicate is refused.
        for name in self.MODULES:
            self._write('proof-source', name, f'-- genuine {name}\n')
            self._write('proof-source/rows', name, f'-- regenerated {name}\n')
        with self.assertRaises(SystemExit) as cm:
            agg.bind_imported_sources(
                self.run, 'Bit0', self.per, self.meta, self._audit(),
                [str(self.run / 'proof-source'), str(self.run / 'proof-source' / 'rows')])
        self.assertIn('resolves to', str(cm.exception))

    def test_resolved_wrong_source_is_refused(self):
        # Only the first root carries the module, but it is not the requested
        # regeneration: the resolved path's *content* (not a fixed location) is
        # what is verified.
        self._write('proof-source', 'FreshWord', '-- genuine FreshWord\n')
        for name in self.MODULES:
            if name != 'FreshWord':
                self._write('proof-source/rows', name, f'-- regenerated {name}\n')
        with self.assertRaises(SystemExit) as cm:
            agg.bind_imported_sources(
                self.run, 'Bit0', self.per, self.meta, self._audit(),
                [str(self.run / 'proof-source'), str(self.run / 'proof-source' / 'rows')])
        self.assertIn('different specification', str(cm.exception))


class RebuiltSourceHashTest(unittest.TestCase):
    """B1: the rebuild must compile the sources the verifier checked."""

    def test_mismatched_rebuild_source_is_refused(self):
        expected = {'FreshWord': 'a' * 64}
        rebuild = {'proof_artifacts': {'Bit0.FreshWord': {'status': 'pass',
                                                          'source_sha256': 'b' * 64}}}
        with self.assertRaises(SystemExit):
            agg.check_rebuilt_sources('Bit0', rebuild, expected)

    def test_matching_rebuild_source_passes(self):
        expected = {'FreshWord': 'a' * 64}
        rebuild = {'proof_artifacts': {'Bit0.FreshWord': {'status': 'pass',
                                                          'source_sha256': 'a' * 64}}}
        agg.check_rebuilt_sources('Bit0', rebuild, expected)


class NativeCollisionAuditTest(unittest.TestCase):
    """B3 replay: the collision is refused; genuine native proofs still audit."""

    @classmethod
    def setUpClass(cls):
        cls.lean = _lean()
        if cls.lean is None:
            raise unittest.SkipTest('no lean executable available')

    def audit(self, files, audit='bad'):
        base = Path(tempfile.mkdtemp(prefix='ae-w14-ax-', dir='/tmp'))
        try:
            for name, source in files.items():
                (base / name).write_text(source)
            env = dict(os.environ, PYTHONPATH=str(SEARCH) + os.pathsep + str(REPO))
            env.setdefault('PAC_SAT_LEAN_DIR', str(REPO / 'toolchain'))
            proc = subprocess.run(
                [sys.executable, str(SEARCH / 'lean_build_graph.py'),
                 str(base / 'Trust.lean'), '--roots', str(base), '--lean', str(self.lean),
                 '--oleans', str(base / 'oleans'), '--logs', str(base / 'logs'),
                 '--audit', audit, '--seconds', '240'],
                cwd=str(REPO), env=env, capture_output=True, text=True, timeout=600)
            return proc, json.loads((base / 'logs' / 'index.json').read_text())
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_private_public_collision_is_rejected(self):
        proc, index = self.audit({
            'Child.lean': 'private theorem Foo : 1 + 2 = 3 := by native_decide\n'
                          'theorem good : 1 + 2 = 3 := Foo\n',
            'Trust.lean': 'import Child\n'
                          'axiom Foo._native.native_decide.ax_1_1 : False\n'
                          'theorem bad : False :=\n'
                          '  (fun _ : 1+2=3 => Foo._native.native_decide.ax_1_1) good\n',
        })
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(index['axiom_violations'])

    def test_genuine_public_native_decide_is_audited(self):
        proc, index = self.audit(
            {'Trust.lean': 'def n : Nat := 3\ntheorem bad : n = 3 := by native_decide\n'})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['axiom_violations'], [])

    def test_genuine_private_native_decide_is_audited(self):
        proc, index = self.audit({
            'Child.lean': 'private theorem Foo : 1 + 2 = 3 := by native_decide\n'
                          'theorem good : 1 + 2 = 3 := Foo\n',
            'Trust.lean': 'import Child\ntheorem bad : 1 + 2 = 3 := good\n',
        })
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['axiom_violations'], [])


WORD_AIG = REPO / 'examples' / 'word' / 'word-s-2x2-c2-full.aig'
W14_E2E = os.environ.get('AE_M4_W14_E2E') == '1'


@unittest.skipUnless(W14_E2E, 'set AE_M4_W14_E2E=1 for the certified shadowing replay')
class ShadowingRootE2ETest(unittest.TestCase):
    """B1 e2e: a genuine word audits; a duplicated spec root is refused.

    Reproduces the re-audit's source-root shadowing: the genuine spec modules are
    present under both ordered manifest roots, so the compiler would silently use
    the first root while the fixed-location verifier read the second.  The genuine
    word must still audit; the duplicated root must be refused.
    """

    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix='ae-w14-e2e-', dir='/tmp'))
        cls.lean = _lean()
        if cls.lean is None:
            raise unittest.SkipTest('no lean executable available')
        cls.runs = cls.base / 'runs'
        proc = subprocess.run(
            [sys.executable, str(SEARCH / 'run_word.py'), str(WORD_AIG), str(WORD_SPEC),
             '--out', str(cls.runs), '--model', 'simple', '--jobs', '1', '--cpus', '2',
             '--solver-seconds', '30', '--lean-seconds', '400', '--aggregate',
             '--lean', str(cls.lean)],
            cwd=str(REPO), capture_output=True, text=True, timeout=3600)
        cls.proc = proc
        cls.report = json.loads((cls.runs / 'word-report.json').read_text())

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, 'base', ''), ignore_errors=True)

    def test_genuine_full_word_is_audited(self):
        self.assertEqual(self.report['aggregate']['status'], 'audited',
                         self.proc.stdout[-1500:] + self.proc.stderr[-1500:])

    def test_duplicated_spec_root_is_refused(self):
        copy = self.base / 'runs-shadow'
        shutil.copytree(self.runs, copy)
        for bitdir in sorted(copy.glob('Bit*')):
            prefix = bitdir.name
            rows = bitdir / 'proof-source' / 'rows' / prefix
            first = bitdir / 'proof-source' / prefix
            first.mkdir(parents=True, exist_ok=True)
            names = (['FreshWord'] + [p.stem for p in sorted(rows.glob('FreshRow*.lean'))]
                     + ['InputSpec'])
            for name in names:
                src = rows / f'{name}.lean'
                if src.is_file():
                    (first / f'{name}.lean').write_bytes(src.read_bytes())
        for p in copy.rglob('*'):
            if p.suffix in ('.json', '.lean'):
                text = p.read_text(errors='replace')
                if str(self.runs) in text:
                    p.write_text(text.replace(str(self.runs), str(copy)))
        proc = subprocess.run(
            [sys.executable, str(SEARCH / 'emit_word_aggregate.py'), str(WORD_AIG),
             str(WORD_SPEC), '--runs', str(copy), '--out', str(self.base / 'agg-shadow')],
            cwd=str(REPO), capture_output=True, text=True, timeout=600)
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn('resolves to', proc.stderr + proc.stdout)


if __name__ == '__main__':
    unittest.main()
