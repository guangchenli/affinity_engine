"""M4 W17: close the eighth-audit B1 (aggregate namespace shadowing) and B3
(structured axiom provenance) blockers.

B1 (``emit_word_aggregate.py``): the generated aggregate lives in
``AffinityEngine.Word.End2End`` and referenced trusted declarations (most
importantly ``ReqSource.source``) by their namespace-relative name.  Lean's
resolution prefers the current namespace, so a per-bit proof source could smuggle
in an ``abbrev AffinityEngine.Word.End2End.ReqSource.source :=
AffinityEngine.Bit0.WeightedChain.source`` that *shadows* the intended
``AffinityEngine.ReqSource.source``.  The aggregate then attributes the
independently audited per-bit circuit to a *different* requested circuit (the re-audit's
B1).  Two closures:

* every trusted external reference in the generated aggregate is rewritten to
  its absolute ``_root_.`` name, so only a redeclaration of the exact name
  (a hard Lean error) can affect it -- never a closer same-suffix declaration;
* the aggregate embeds a compile-time environment guard
  (``aeGuardAggregateNamespace``) that refuses to compile if *any* declaration
  under the aggregate's own module prefix (``AffinityEngine.Word``) is introduced
  by an imported proof source.

B3 (``lean_build_graph.py``): the trust decision used to reverse-parse the
combined human-readable ``#check`` / ``#print axioms`` log.  A report-like
string embedded in the theorem type, or a quoted declaration name with
whitespace (``«extra trust»``, which the old ``\\S+`` identity regex could not
represent), produced an empty token/identity pair and trivially satisfied the
bijection, accepting an unapproved axiom.  The audit now trusts *only* the
structured, lossless ``Lean.collectAxioms`` channel: one compact-JSON
``AE_AXIOM {"name":...,"print":...}`` line per axiom plus a mandatory
``AE_AXIOM_END <count>`` completeness sentinel.  The human-readable type is
carried separately as ``AE_AUDIT_TYPE`` and never feeds the verdict.

The cheap tests are Lean-free; the replays needing a ``lean`` executable are
skipped without one, and the certified whole-word replay without caDiCaL.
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

DAGGER = '\u271d'
WORD_AIG = REPO / 'examples' / 'word' / 'word-s-2x2-c2-full.aig'
WORD_SPEC = REPO / 'examples' / 'word' / 'word-s-2x2-c2-full.spec.json'


def _lean():
    if os.environ.get('LEAN'):
        return Path(os.environ['LEAN'])
    found = shutil.which('lean')
    return Path(found) if found else None


def _cadical():
    return os.environ.get('CADICAL') or shutil.which('cadical')


class RootQualifyTest(unittest.TestCase):
    """B1: trusted references are rewritten to absolute ``_root_`` names."""

    def test_requested_circuit_is_root_qualified(self):
        self.assertEqual(
            agg._root_qualify('abbrev reqSource := ReqSource.source'),
            'abbrev reqSource := _root_.AffinityEngine.ReqSource.source')

    def test_per_bit_circuit_reference_is_root_qualified(self):
        self.assertEqual(
            agg._root_qualify('abbrev source := AffinityEngine.Bit0.WeightedChain.source'),
            'abbrev source := _root_.AffinityEngine.Bit0.WeightedChain.source')

    def test_pacast_and_builtin_references_are_root_qualified(self):
        text = ('theorem t : AffinityEngine.Original.prefixCheck a b = true := by\n'
                '  simp only [Aig.denote_zero, Aig.denote_one, List.map_cons, List.map_nil,\n'
                '    Option.some.inj, if_true, if_false]\n'
                '  exact AffinityEngine.WordAggregation.mod_pow_eq_wordOfBits n 5\n')
        out = agg._root_qualify(text)
        for name in ('_root_.PacSat.Aig.denote_zero', '_root_.PacSat.Aig.denote_one',
                     '_root_.List.map_cons', '_root_.List.map_nil', '_root_.Option.some.inj',
                     '_root_.if_true', '_root_.if_false',
                     '_root_.AffinityEngine.Original.prefixCheck',
                     '_root_.AffinityEngine.WordAggregation.mod_pow_eq_wordOfBits'):
            self.assertIn(name, out)
        self.assertNotIn('Aig.denote_zero', out.replace('_root_.PacSat.Aig.denote_zero', ''))

    def test_output_word_reference_is_root_qualified(self):
        out = agg._root_qualify('theorem w : outputWord source ls i = 0 := by rw [outputWord]')
        self.assertIn('_root_.AffinityEngine.WordAggregation.outputWord', out)
        self.assertNotIn(' outputWord ', out)
        self.assertIn('rw [_root_.AffinityEngine.WordAggregation.outputWord]', out)

    def test_directives_and_comments_are_left_verbatim(self):
        text = ('import WordAggregation\n'
                'open PacSat AffinityEngine.FreeCutTruth\n'
                '-- the requested AffinityEngine.ReqSource.source\n'
                'namespace AffinityEngine.Word.End2End\n'
                'set_option maxRecDepth 60000\n'
                'end AffinityEngine.Word.End2End\n')
        self.assertEqual(agg._root_qualify(text), text)

    def test_no_unrooted_request_source_survives(self):
        # The exact shadow target: an aggregate body must never resolve
        # ``ReqSource.source`` through the current namespace again.
        body = agg._root_qualify('abbrev reqSource := ReqSource.source\n'
                                 'theorem reqSourceEq : reqSource = source := aigEq_sound (by native_decide)\n')
        self.assertNotIn('ReqSource.source', body.replace(
            '_root_.AffinityEngine.ReqSource.source', ''))

class StructuredAxiomParseTest(unittest.TestCase):
    """B3: the structured ``Lean.collectAxioms`` channel is authoritative."""

    @staticmethod
    def _line(name, printed):
        return 'AE_AXIOM ' + json.dumps({'name': name, 'print': printed},
                                        separators=(',', ':')) + '\n'

    def test_genuine_core_axioms_bind(self):
        text = (self._line('propext', 'propext')
                + self._line('Classical.choice', 'Classical.choice')
                + 'AE_AXIOM_END 2\n')
        records, err = lbg.parse_structured_axioms(text)
        self.assertIsNone(err)
        self.assertEqual([n for n, _ in records], ['propext', 'Classical.choice'])

    def test_zero_axioms_requires_the_end_sentinel(self):
        records, err = lbg.parse_structured_axioms('AE_AXIOM_END 0\n')
        self.assertIsNone(err)
        self.assertEqual(records, [])

    def test_missing_end_sentinel_is_refused(self):
        text = self._line('propext', 'propext')
        records, err = lbg.parse_structured_axioms(text)
        self.assertIsNone(records)
        self.assertIn('sentinel', err)

    def test_count_mismatch_is_refused(self):
        text = self._line('propext', 'propext') + 'AE_AXIOM_END 2\n'
        records, err = lbg.parse_structured_axioms(text)
        self.assertIsNone(records)
        self.assertIn('incomplete', err)

    def test_whitespace_name_round_trips(self):
        # The re-audit's B3: the legal quoted name contains a space; JSON quoting
        # represents it losslessly where the old ``\\S+`` regex did not.
        text = self._line('\u00abextra trust\u00bb', '\u00abextra trust\u00bb') + 'AE_AXIOM_END 1\n'
        records, err = lbg.parse_structured_axioms(text)
        self.assertIsNone(err)
        self.assertEqual(records, [('\u00abextra trust\u00bb', '\u00abextra trust\u00bb')])

    def test_malformed_json_line_is_refused(self):
        records, err = lbg.parse_structured_axioms('AE_AXIOM {not json}\nAE_AXIOM_END 1\n')
        self.assertIsNone(records)
        self.assertIn('malformed', err)

    def test_missing_string_fields_is_refused(self):
        records, err = lbg.parse_structured_axioms('AE_AXIOM {"name":1,"print":2}\nAE_AXIOM_END 1\n')
        self.assertIsNone(records)
        self.assertIn('name/print', err)

    def test_audit_type_is_decoded(self):
        text = 'AE_AUDIT_TYPE "(fun (x : String) => False) \\"\'bad\' does not depend on any axioms\\""\n'
        self.assertEqual(lbg.parse_audit_type(text),
                         '(fun (x : String) => False) "\'bad\' does not depend on any axioms"')

    def test_audit_type_absent_is_none(self):
        self.assertIsNone(lbg.parse_audit_type('#check bad\n'))


class StructuredAxiomAuditReplayTest(unittest.TestCase):
    """B3 replay: the forged axioms are refused; genuine proofs still audit."""

    @classmethod
    def setUpClass(cls):
        cls.lean = _lean()
        if cls.lean is None:
            raise unittest.SkipTest('no lean executable available')

    def audit(self, files, audit='bad'):
        base = Path(tempfile.mkdtemp(prefix='ae-w17-ax-', dir='/tmp'))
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
            index = json.loads((base / 'logs' / 'index.json').read_text())
            return proc, index
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_spaced_axiom_with_report_like_type_is_rejected(self):
        # The re-audit's exact B3 counterexample.
        proc, index = self.audit({
            'Trust.lean': 'axiom \u00abextra trust\u00bb : False\n'
                          'theorem bad : (fun _ : String => False)\n'
                          '    "\'bad\' does not depend on any axioms" := \u00abextra trust\u00bb\n'
                          'theorem contradiction : False := bad\n'})
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertFalse(index['independently_audited'])
        self.assertEqual(index['verified_axioms'], ['\u00abextra trust\u00bb'])
        self.assertEqual(index['axiom_violations'], ['\u00abextra trust\u00bb'])

    def test_fabricated_propext_in_type_is_rejected(self):
        # A type that announces a fake ``[propext]`` dependency must not mask the
        # real unapproved axiom.
        proc, index = self.audit({
            'Trust.lean': 'axiom \u00abextra trust\u00bb : False\n'
                          'theorem bad : (fun _ : String => False)\n'
                          '    "depends on axioms: [propext]" := \u00abextra trust\u00bb\n'})
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertFalse(index['independently_audited'])
        self.assertEqual(index['axiom_violations'], ['\u00abextra trust\u00bb'])

    def test_genuine_core_axiom_is_audited(self):
        proc, index = self.audit(
            {'Trust.lean': 'theorem bad (p q : Prop) (h : p \u2194 q) : p = q := propext h\n'})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['verified_axioms'], ['propext'])
        self.assertEqual(index['axiom_violations'], [])
        self.assertTrue(str(index.get('audit_theorem_type', '')).strip())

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
        self.assertEqual(index['verified_axioms'],
                         ['_private.Child.0.Foo._native.native_decide.ax_1_1'])
        self.assertEqual(index['axiom_policy']['native_provenance'],
                         {'_private.Child.0.Foo._native.native_decide.ax_1_1': 'ok'})
        self.assertEqual(index['axiom_violations'], [])

    def test_dagger_named_axiom_is_rejected(self):
        proc, index = self.audit({
            'Trust.lean': f'axiom \u00abpropext{DAGGER}\u00bb : False\n'
                          f'theorem bad : False := \u00abpropext{DAGGER}\u00bb\n',
        })
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertFalse(index['independently_audited'])
        self.assertEqual(index['verified_axioms'], [f'propext{DAGGER}'])
        self.assertEqual(index['axiom_violations'], [f'propext{DAGGER}'])

    def test_no_axioms_is_audited_with_empty_set(self):
        proc, index = self.audit({'Trust.lean': 'theorem bad : True := trivial\n'})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['verified_axioms'], [])

    def test_incomplete_report_is_refused(self):
        # A build whose audit log lost the structured channel cannot be trusted;
        # an absent sentinel must fail rather than count as "no axioms".
        records, err = lbg.parse_structured_axioms('AE_AXIOM_END 0\n')
        self.assertIsNone(err)
        records, err = lbg.parse_structured_axioms('')
        self.assertIsNone(records)


class AggregateNamespaceGuardTest(unittest.TestCase):
    """B1 guard: an imported shadow under the aggregate prefix fails the build."""

    @classmethod
    def setUpClass(cls):
        cls.lean = _lean()
        if cls.lean is None:
            raise unittest.SkipTest('no lean executable available')

    def _compile(self, source):
        base = Path(tempfile.mkdtemp(prefix='ae-w17-guard-', dir='/tmp'))
        try:
            (base / 'Guard.lean').write_text(source)
            proc = subprocess.run(
                [str(self.lean), '-R', str(base), str(base / 'Guard.lean')],
                capture_output=True, text=True, timeout=180)
            return proc
        finally:
            shutil.rmtree(base, ignore_errors=True)

    @staticmethod
    def _source(extra=''):
        expected = '[`AffinityEngine.Word.End2End.source, `AffinityEngine.Word.End2End.reqSource, ' \
                   '`AffinityEngine.Word.End2End.poLits, `AffinityEngine.Word.End2End.reqSourceEq, ' \
                   '`AffinityEngine.Word.End2End.wordMac]'
        return (f'import Lean\n{agg.AGGREGATE_NAMESPACE_GUARD}\n'
                'namespace AffinityEngine.Word.End2End\n'
                'def source : Nat := 1\n'
                'def reqSource : Nat := 2\n'
                'def poLits : List Nat := [1]\n'
                'theorem reqSourceEq : True := trivial\n'
                'theorem wordMac : True := trivial\n'
                'end AffinityEngine.Word.End2End\n'
                f'{extra}'
                f'run_cmd _root_.aeGuardAggregateNamespace `AffinityEngine.Word {expected}\n')

    def test_genuine_declarations_compile(self):
        proc = self._compile(self._source())
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn('AE_AGGREGATE_NAMESPACE_SHADOW', proc.stdout + proc.stderr)

    def test_foreign_shadow_declaration_is_refused(self):
        proc = self._compile(self._source(
            'abbrev AffinityEngine.Word.End2End.ReqSource.source : Nat := 3\n'))
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn('AE_AGGREGATE_NAMESPACE_SHADOW', proc.stdout + proc.stderr)
        self.assertIn('AffinityEngine.Word.End2End.ReqSource.source', proc.stdout + proc.stderr)

    def test_auxiliary_of_an_expected_declaration_is_allowed(self):
        # The equation lemma / native stub of a genuine declaration is not a
        # shadow and must be tolerated.
        proc = self._compile(self._source(
            'theorem AffinityEngine.Word.End2End.source.eq_fake : True := trivial\n'))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


E2E = os.environ.get('AE_M4_W17_E2E') == '1'


def _lean_paths(lean):
    out = []
    lake = Path(os.environ.get('PAC_SAT_LEAN_DIR', REPO / 'toolchain'))
    for d in (REPO / 'lean-foundation', lake / '.lake' / 'build' / 'lib' / 'lean'):
        if d.is_dir():
            out.append(str(d))
    for d in sorted((lake / '.lake' / 'packages').glob('*/.lake/build/lib/lean')):
        out.append(str(d))
    return out


@unittest.skipUnless(E2E and _cadical() and WORD_AIG.is_file(),
                     'set AE_M4_W17_E2E=1 (with cadical) for the certified B1 replay')
class AggregateShadowingE2ETest(unittest.TestCase):
    """B1 e2e: the smuggled shadow and the changed circuit are both refused."""

    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix='ae-w17-e2e-', dir='/tmp'))
        cls.lean = _lean()
        cls.env = dict(os.environ, PYTHONPATH=str(SEARCH) + os.pathsep + str(REPO))
        cls.env.setdefault('PAC_SAT_LEAN_DIR', os.environ.get('PAC_SAT_LEAN_DIR', str(REPO / 'toolchain')))
        cls.runs = cls.base / 'runs'
        proc = subprocess.run(
            [sys.executable, str(SEARCH / 'run_word.py'), str(WORD_AIG), str(WORD_SPEC),
             '--out', str(cls.runs), '--model', 'simple', '--jobs', '1', '--cpus', '2',
             '--solver-seconds', '30', '--lean-seconds', '400', '--aggregate',
             '--lean', str(cls.lean)],
            cwd=str(REPO), env=cls.env, capture_output=True, text=True, timeout=3600)
        cls.proc = proc
        cls.report = json.loads((cls.runs / 'word-report.json').read_text())

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, 'base', ''), ignore_errors=True)

    def _emit_and_audit(self, runs, out, aig=WORD_AIG):
        lean_paths = _lean_paths(self.lean)
        emit = [sys.executable, str(SEARCH / 'emit_word_aggregate.py'), str(aig), str(WORD_SPEC),
                '--runs', str(runs), '--out', str(out), '--lean', str(self.lean), '--cpus', '2']
        for p in lean_paths:
            emit += ['--lean-path', p]
        subprocess.run(emit, cwd=str(REPO), env=self.env, capture_output=True, text=True, timeout=900)
        manifest = json.loads((out / 'word-aggregate-manifest.json').read_text())
        cmd = [sys.executable, str(SEARCH / 'lean_build_graph.py'), manifest['entry'],
               '--roots', *manifest['roots'], '--lean', str(self.lean),
               '--oleans', str(out / 'audit-oleans'), '--logs', str(out / 'audit-logs'),
               '--audit', manifest['aggregate_theorem'], '--jobs', '1', '--cpus', '2',
               '--seconds', '400']
        for p in list(manifest['olean_dirs']) + lean_paths:
            cmd += ['--lean-path', str(p)]
        proc = subprocess.run(cmd, cwd=str(REPO), env=self.env, capture_output=True, text=True, timeout=900)
        return proc, manifest

    def test_genuine_word_is_audited(self):
        self.assertEqual(self.report['aggregate']['status'], 'audited',
                         self.proc.stdout[-1500:] + self.proc.stderr[-1500:])

    def test_smuggled_namespace_shadow_is_refused(self):
        copy = self.base / 'shadow-run'
        shutil.copytree(self.runs, copy)
        # Append the re-audit's shadow declaration to a per-bit proof source.
        wc = copy / 'Bit0' / 'proof-source' / 'Bit0' / 'WeightedChain.lean'
        wc.write_text(wc.read_text() +
                      '\nabbrev AffinityEngine.Word.End2End.ReqSource.source := '
                      'AffinityEngine.Bit0.WeightedChain.source\n')
        for p in copy.rglob('*'):
            if p.suffix in ('.json', '.lean'):
                text = p.read_text(errors='replace')
                if str(self.runs) in text:
                    p.write_text(text.replace(str(self.runs), str(copy)))
        proc, _ = self._emit_and_audit(copy, self.base / 'shadow-agg')
        index = json.loads((self.base / 'shadow-agg' / 'audit-logs' / 'index.json').read_text())
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertFalse(index['independently_audited'])
        log = (self.base / 'shadow-agg' / 'audit-logs' / 'Word.End2End.log').read_text(errors='replace')
        self.assertIn('AE_AGGREGATE_NAMESPACE_SHADOW', log)

    def test_changed_circuit_without_shadow_is_refused(self):
        from aigio import read, Builder
        n, gates, outputs = read(WORD_AIG)
        gates = list(gates)
        gates[85 - n - 1] = (1, 0)  # the re-audit's changed AND gate
        b = Builder(n)
        b.gates = gates
        changed = self.base / 'changed.aig'
        changed.write_bytes(b.encode(outputs))
        copy = self.base / 'changed-run'
        shutil.copytree(self.runs, copy)
        raw = hashlib.sha256(changed.read_bytes()).hexdigest()
        for p in copy.rglob('*.json'):
            doc = json.loads(p.read_text())
            def walk(o):
                if isinstance(o, dict):
                    for k, v in o.items():
                        if k == 'raw_sha256':
                            o[k] = raw
                        else:
                            walk(v)
                elif isinstance(o, list):
                    for v in o:
                        walk(v)
            walk(doc)
            p.write_text(json.dumps(doc, indent=2) + '\n')
        for p in copy.rglob('*'):
            if p.suffix in ('.json', '.lean') and p.is_file():
                text = p.read_text(errors='replace')
                if str(self.runs) in text:
                    p.write_text(text.replace(str(self.runs), str(copy)))
        proc, _ = self._emit_and_audit(copy, self.base / 'changed-agg', aig=changed)
        index = json.loads((self.base / 'changed-agg' / 'audit-logs' / 'index.json').read_text())
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertFalse(index['independently_audited'])


if __name__ == '__main__':
    unittest.main()
