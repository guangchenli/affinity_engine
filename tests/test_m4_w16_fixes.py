"""M4 W16: close the sixth-audit B3 explicit-``✝`` bypass and the conditional
resume bool-type hole.

B3 (``lean_build_graph.py``): the ``#print axioms`` displayed names are no longer
normalized by stripping an arbitrary trailing ``✝``.  ``Lean.collectAxioms`` now
reports the exact environment name for every axiom as
``AE_AXIOM <env-name>\\t<displayed-name>``, and the displayed names must bind back
to those identities as a bijection before the *environment* names are classified
against the axiom policy.  The ordinary module

    axiom «propext✝» : False
    theorem bad : False := «propext✝»

declares an environment name ``propext✝`` that merely *prints* like the annotated
core axiom ``propext``; the binding keeps them apart so the axiom is refused,
while the genuine core ``propext`` and a genuine private ``native_decide`` stub
still audit.

Conditional resume (``input_spec.py``): ``status_identity_matches`` and
``identity_matches`` now enforce the schema's types (``spec_version`` an ``int``
that is not a ``bool``; the sha256 fields strings) and compare strictly, so a
saved ``spec_version: true`` no longer satisfies ``True == 1``.

The pure tests are Lean-free; the audit replays are skipped without a ``lean``
executable, and the conditional-resume replays without caDiCaL / the corpus.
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

import lean_build_graph as lbg                                  # noqa: E402
from input_spec import (identity_matches, legacy_unsigned,      # noqa: E402
                        mac_signed, proof_identity, status_identity_matches)

DAGGER = '\u271d'
RAW = 'e1c510458a707e1f16c75255fe44895f585cb56d29e3d4e4b87d4c244bf3c5e9'


def _lean():
    if os.environ.get('LEAN'):
        return Path(os.environ['LEAN'])
    found = shutil.which('lean')
    return Path(found) if found else None


def _cadical():
    return os.environ.get('CADICAL') or shutil.which('cadical')


def _identity_line(env, displayed):
    return f'AE_AXIOM {env}\t{displayed}\n'


class AxiomIdentityBindingTest(unittest.TestCase):
    """B3: displayed ``#print axioms`` names bind to exact environment names."""

    def test_core_axiom_binds_to_its_environment_name(self):
        identities = lbg.parse_axiom_identities(_identity_line('propext', 'propext'))
        self.assertEqual(lbg.bind_axiom_identities(('propext',), identities), ['propext'])

    def test_private_annotation_binds_to_the_private_environment_name(self):
        env = ('_private.rows.Bit0.0.AffinityEngine.Bit0.FreshRow0.localOK.'
               '_native.native_decide.ax_1_1')
        displayed = ('AffinityEngine.Bit0.FreshRow0.localOK.'
                     f'_native.native_decide.ax_1_1{DAGGER}')
        identities = lbg.parse_axiom_identities(_identity_line(env, displayed))
        self.assertEqual(lbg.bind_axiom_identities((displayed,), identities), [env])

    def test_literal_dagger_name_stays_its_own_identity(self):
        # The re-audit counterexample: the environment name is ``propext✝`` and
        # it displays as ``propext✝``.  It must bind to ``propext✝`` -- never to
        # ``propext`` -- so the policy classifies it as an unapproved axiom.
        identities = lbg.parse_axiom_identities(_identity_line(f'propext{DAGGER}',
                                                               f'propext{DAGGER}'))
        bound = lbg.bind_axiom_identities((f'propext{DAGGER}',), identities)
        self.assertEqual(bound, [f'propext{DAGGER}'])
        _, violations = lbg.classify_axioms(bound, lbg.load_axiom_policy())
        self.assertEqual(violations, [f'propext{DAGGER}'])

    def test_folded_public_private_pair_binds_distinctly(self):
        # A public stub whose name is not a dagger and a genuine private stub
        # display as ``Foo...`` and ``Foo...✝``; the two identities must stay
        # distinct rather than fold onto one user name.
        public = 'Foo._native.native_decide.ax_1_1'
        private = '_private.Child.0.Foo._native.native_decide.ax_1_1'
        identities = lbg.parse_axiom_identities(
            _identity_line(public, public) + _identity_line(private, public + DAGGER))
        bound = lbg.bind_axiom_identities((public, public + DAGGER), identities)
        self.assertEqual(bound, [public, private])

    def test_displayed_name_with_two_identities_is_refused(self):
        # Two environment declarations that print identically are inherently
        # ambiguous; binding must refuse rather than pick one.
        identities = {f'X{DAGGER}': ['A', 'B']}
        self.assertIsNone(lbg.bind_axiom_identities((f'X{DAGGER}',), identities))

    def test_unresolved_displayed_name_is_refused(self):
        identities = lbg.parse_axiom_identities(_identity_line('propext', 'propext'))
        self.assertIsNone(lbg.bind_axiom_identities(('extraTrust',), identities))

    def test_environment_axiom_without_a_displayed_token_is_refused(self):
        identities = lbg.parse_axiom_identities(
            _identity_line('propext', 'propext') + _identity_line('sorryAx', 'sorryAx'))
        self.assertIsNone(lbg.bind_axiom_identities(('propext',), identities))

    def test_no_axioms_binds_to_the_empty_set(self):
        self.assertEqual(lbg.bind_axiom_identities((), {}), [])

    def test_verbatim_report_keeps_the_marker(self):
        _, tokens, _ = lbg.parse_axiom_report_tokens(
            f"'x' depends on axioms: [propext{DAGGER}, propext]\n")
        self.assertEqual(tokens, (f'propext{DAGGER}', 'propext'))


class DaggerSuffixAuditE2ETest(unittest.TestCase):
    """B3 replay: the explicit-``✝`` collision is refused; genuine proofs audit."""

    @classmethod
    def setUpClass(cls):
        cls.lean = _lean()
        if cls.lean is None:
            raise unittest.SkipTest('no lean executable available')

    def audit(self, files, audit='bad'):
        base = Path(tempfile.mkdtemp(prefix='ae-w16-ax-', dir='/tmp'))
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

    def test_explicit_dagger_axiom_collision_is_rejected(self):
        proc, index = self.audit({
            'Trust.lean': f'axiom «propext{DAGGER}» : False\n'
                          f'theorem bad : False := «propext{DAGGER}»\n',
        })
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertFalse(index['independently_audited'], index)
        self.assertEqual(index['verified_axioms'], [f'propext{DAGGER}'])
        self.assertEqual(index['axiom_violations'], [f'propext{DAGGER}'])

    def test_genuine_core_axiom_is_audited(self):
        proc, index = self.audit(
            {'Trust.lean': 'theorem bad (p q : Prop) (h : p ↔ q) : p = q := propext h\n'})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['verified_axioms'], ['propext'])
        self.assertEqual(index['axiom_violations'], [])

    def test_genuine_private_native_decide_is_audited(self):
        proc, index = self.audit({
            'Child.lean': 'private theorem Foo : 1 + 2 = 3 := by native_decide\n'
                          'theorem good : 1 + 2 = 3 := Foo\n',
            'Trust.lean': 'import Child\ntheorem bad : 1 + 2 = 3 := good\n',
        })
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(
            index['verified_axioms'],
            ['_private.Child.0.Foo._native.native_decide.ax_1_1'])
        self.assertEqual(index['axiom_policy']['native_provenance'],
                         {'_private.Child.0.Foo._native.native_decide.ax_1_1': 'ok'})
        self.assertEqual(index['axiom_violations'], [])

    def test_genuine_public_native_decide_is_audited(self):
        proc, index = self.audit(
            {'Trust.lean': 'def n : Nat := 3\ntheorem bad : n = 3 := by native_decide\n'})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['axiom_violations'], [])

    def test_public_private_native_collision_is_rejected(self):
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


class ResumeTypeStrictnessTest(unittest.TestCase):
    """Conditional resume: the identity triple is checked with exact JSON types."""

    def _signed(self):
        return mac_signed(2, 2, 2, True, True, 0, 0, signed_c=True)

    def _record(self, spec):
        return dict(proof_identity(RAW, spec), spec=spec.obj())

    def test_genuine_status_identity_is_accepted(self):
        spec = self._signed()
        record = self._record(spec)
        self.assertTrue(identity_matches(record, RAW, spec))
        self.assertTrue(status_identity_matches(record, RAW, spec))

    def test_bool_spec_version_is_rejected(self):
        spec = self._signed()
        record = self._record(spec)
        record['spec_version'] = True
        self.assertFalse(identity_matches(record, RAW, spec))
        self.assertFalse(status_identity_matches(record, RAW, spec))

    def test_float_spec_version_is_rejected(self):
        spec = self._signed()
        record = self._record(spec)
        record['spec_version'] = 1.0
        self.assertFalse(identity_matches(record, RAW, spec))
        self.assertFalse(status_identity_matches(record, RAW, spec))

    def test_non_string_sha_fields_are_rejected(self):
        spec = self._signed()
        record = self._record(spec)
        record['spec_sha256'] = True
        self.assertFalse(identity_matches(record, RAW, spec))
        self.assertFalse(status_identity_matches(record, RAW, spec))
        record = self._record(spec)
        record['raw_sha256'] = True
        self.assertFalse(status_identity_matches(record, RAW, spec))

    def test_missing_identity_fields_are_rejected(self):
        spec = self._signed()
        record = self._record(spec)
        record.pop('spec_version')
        self.assertFalse(status_identity_matches(record, RAW, spec))
        record = self._record(spec)
        record.pop('raw_sha256')
        self.assertFalse(status_identity_matches(record, RAW, spec))

    def test_legacy_record_without_spec_identity_is_accepted(self):
        # The ordinary identity check (indexes/receipts) still tolerates a plain
        # legacy record; only the status gate requires the complete triple.
        spec = legacy_unsigned(16, 16, 30, 0)
        legacy = {'original_sha256': RAW, 'input_widths': [16, 16],
                  'product_bit': 30, 'output_index': 0}
        self.assertTrue(identity_matches(legacy, RAW, spec))
        self.assertFalse(status_identity_matches(legacy, RAW, spec))


_RESUME_AIG = REPO / 'examples/signed_mac/signed-mac-2x2-c2.aig'
_RESUME_SPEC = REPO / 'examples/signed_mac/spec-signed-mac-2x2-c2.json'


@unittest.skipUnless(_cadical() and _RESUME_AIG.is_file(),
                     'the conditional-resume replay needs cadical and the signed-MAC corpus')
class ConditionalResumeTypeE2ETest(unittest.TestCase):
    """The saved cofactor status ``spec_version`` is type-checked at resume time.

    Mirrors the production resume path with a stub ``PAC_SAT_LEAN_DIR`` so no Lean
    build is needed: ``spec_version: true`` is refused at the identity gate along
    with the two deletion downgrades, while the genuine status passes the gate.
    """

    def _env(self):
        return dict(os.environ, PYTHONPATH=str(REPO / 'search') + os.pathsep + str(REPO),
                    LEAN=os.environ.get('LEAN', 'lean'))

    def _setup(self, base):
        proc = subprocess.run(
            [sys.executable, str(REPO / 'search/run_with_lean.py'), str(_RESUME_AIG),
             '--input-spec', str(_RESUME_SPEC), '--assume', 'a:0=0', '--no-cert',
             '--jobs', '1', '--out', str(base / 'run')],
            cwd=str(REPO), env=self._env(), capture_output=True, text=True, timeout=300)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def _stub_lean(self, base):
        d = base / 'fake-lean'
        (d / '.lake/build/lib/lean').mkdir(parents=True)
        (d / '.lake/packages').mkdir(parents=True)
        (d / '.lake/build/lib/lean/PacSat.olean').write_bytes(b'')
        return d

    def _resume(self, base, lean_dir, extra=()):
        env = self._env()
        env['PAC_SAT_LEAN_DIR'] = str(lean_dir)
        return subprocess.run(
            [sys.executable, str(REPO / 'search/run_with_lean.py'), str(_RESUME_AIG),
             '--input-spec', str(_RESUME_SPEC), '--assume', 'a:0=0', '--resume-lean',
             '--out', str(base / 'run'), *extra],
            cwd=str(REPO), env=env, capture_output=True, text=True, timeout=300)

    def _mutate_status(self, base, mutate):
        status = base / 'run/search/status.json'
        doc = json.loads(status.read_text())
        mutate(doc)
        status.write_text(json.dumps(doc, indent=2))

    def _rejects(self, base, mutate):
        self._setup(base)
        self._mutate_status(base, mutate)
        proc = self._resume(base, self._stub_lean(base))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn('different specification', proc.stdout + proc.stderr)

    def test_bool_spec_version_is_refused(self):
        base = Path(tempfile.mkdtemp(prefix='ae-w16-bool-', dir='/tmp'))
        try:
            self._rejects(base, lambda doc: doc.__setitem__('spec_version', True))
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_identity_fields_removed_is_refused(self):
        base = Path(tempfile.mkdtemp(prefix='ae-w16-noid-', dir='/tmp'))
        try:
            def strip(doc):
                doc.pop('spec_sha256', None)
                doc.pop('spec_version', None)
            self._rejects(base, strip)
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_raw_sha256_removed_is_refused(self):
        base = Path(tempfile.mkdtemp(prefix='ae-w16-raw-', dir='/tmp'))
        try:
            self._rejects(base, lambda doc: doc.pop('raw_sha256', None))
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_genuine_status_passes_the_gate(self):
        base = Path(tempfile.mkdtemp(prefix='ae-w16-ok-', dir='/tmp'))
        try:
            self._setup(base)
            proc = self._resume(base, self._stub_lean(base))
            self.assertNotIn('different specification', proc.stdout + proc.stderr)
        finally:
            shutil.rmtree(base, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
