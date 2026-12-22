"""Out-of-library auditor tests (M5 P5c, hardened by the M5 fix-audit line).

Builds a self-contained toy Lean bundle (Lean core only, no PacSat/Mathlib) whose
naming mirrors the ported proof emitters, then checks that ae-audit:

  * issues independently_audited=true only when the generated theorem
    type-checks against the auditor's own reconstructed proposition (whose
    result bit/output index come from the *trusted specification*), the manifest
    agrees, and the axiom set is inside the frozen policy;
  * rejects a weakened proposition (the spec bit is really used);
  * rejects an identity mismatch (a specification the manifest did not bind);
  * rejects a forbidden axiom (sorryAx);
  * rejects every native_decide forgery the Python auditor already rejects:
    a hand-written ``…ax_1_1 : False`` with no real parent (missing provenance),
    a name outside the frozen regex (``…ax_1_1_extra``), an explicit ``✝``
    collision (``«propext✝»``), a public/private collision that folds onto one
    user name, and a replaced/weakened axiom policy;
  * accepts a genuine ``by native_decide`` (public and private) proof;
  * binds each compiled source file's sha256 into the audit output.

The real foundation (PacSat + Mathlib) is not built in every worktree, so the
auditor's machinery is exercised on the toy bundle; the same binary is pointed at
the real generated sources when the toolchain is installed.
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

REPO = Path(__file__).resolve().parents[2]
POLICY = REPO / 'schemas' / 'axiom-policy.json'
DAGGER = '\u271d'

TOY_SOURCES = {
    'FreshRawInput.lean': (
        'namespace AffinityEngine.FreshRawInput\n'
        'def F : Nat := 0\n'
        'def frontier : Nat := 0\n'
        'end AffinityEngine.FreshRawInput\n'
    ),
    'WeightedTraceGeneric.lean': (
        'namespace AffinityEngine.WeightedTraceGeneric\n'
        'def total (_F : Nat) (_i : Nat → Bool) (_n : Nat) : Nat := 1\n'
        'end AffinityEngine.WeightedTraceGeneric\n'
    ),
    'RawTerminal.lean': (
        'namespace AffinityEngine.RawTerminal\n'
        'structure Source where\n'
        '  outputs : Array Nat\n'
        '  denote : (Nat → Bool) → Nat → Bool\n'
        'def den (_ : Nat → Bool) (_ : Nat) : Bool := true\n'
        'def source : Source := { outputs := #[0], denote := den }\n'
        'end AffinityEngine.RawTerminal\n'
    ),
}

CONCL = (
    '    (AffinityEngine.RawTerminal.source.outputs[{order}]?).map '
    '(AffinityEngine.RawTerminal.source.denote i) =\n'
    '    some (decide (AffinityEngine.WeightedTraceGeneric.total '
    'AffinityEngine.FreshRawInput.F i AffinityEngine.FreshRawInput.frontier '
    '/ 2^{bit} % 2 = 1))'
)


def good_theorem(body='  rfl\n'):
    return (
        'import FreshRawInput\n'
        'import WeightedTraceGeneric\n'
        'import RawTerminal\n'
        'namespace AffinityEngine.WeightedChain\n'
        'theorem retained (i : Nat → Bool) :\n'
        + CONCL.format(order=0, bit=0) + ' := by\n'
        '  rw [show (AffinityEngine.RawTerminal.source.outputs[0]?).map '
        '(AffinityEngine.RawTerminal.source.denote i) = some true from rfl]\n'
        '  rw [show AffinityEngine.WeightedTraceGeneric.total '
        'AffinityEngine.FreshRawInput.F i AffinityEngine.FreshRawInput.frontier = 1 '
        'from rfl]\n'
        + body +
        '#print axioms retained\n'
        'end AffinityEngine.WeightedChain\n'
    )


def evil_theorem(stub_name, order=0, bit=0):
    return (
        'import FreshRawInput\n'
        'import WeightedTraceGeneric\n'
        'import RawTerminal\n'
        f'axiom {stub_name} : False\n'
        'namespace AffinityEngine.WeightedChain\n'
        'theorem retained (i : Nat → Bool) :\n'
        + CONCL.format(order=order, bit=bit) + ' := by\n'
        f'  exact False.elim {stub_name}\n'
        '#print axioms retained\n'
        'end AffinityEngine.WeightedChain\n'
    )


GOOD_THEOREM = good_theorem()

# A genuine native_decide proof: a closed lemma whose native stub the entry
# theorem actually uses.
NATIVE_GOOD_THEOREM = (
    'import FreshRawInput\n'
    'import WeightedTraceGeneric\n'
    'import RawTerminal\n'
    'theorem totalOne : AffinityEngine.WeightedTraceGeneric.total 0 '
    '(fun _ => false) 0 = 1 := by native_decide\n'
    'namespace AffinityEngine.WeightedChain\n'
    'theorem retained (i : Nat → Bool) :\n'
    + CONCL.format(order=0, bit=0) + ' := by\n'
    '  rw [show (AffinityEngine.RawTerminal.source.outputs[0]?).map '
    '(AffinityEngine.RawTerminal.source.denote i) = some true from rfl]\n'
    '  have h : AffinityEngine.WeightedTraceGeneric.total '
    'AffinityEngine.FreshRawInput.F i AffinityEngine.FreshRawInput.frontier = 1 := totalOne\n'
    '  rw [h]\n'
    '  rfl\n'
    '#print axioms retained\n'
    'end AffinityEngine.WeightedChain\n'
)

# The re-audit's private/public collision: a genuine private native stub and a
# hand-written public axiom that fold onto the same printed user name.
COLLISION_CHILD = (
    'private theorem Foo : 1 + 2 = 3 := by native_decide\n'
    'theorem good : 1 + 2 = 3 := Foo\n'
)
COLLISION_THEOREM = (
    'import FreshRawInput\n'
    'import WeightedTraceGeneric\n'
    'import RawTerminal\n'
    'import Child\n'
    'axiom Foo._native.native_decide.ax_1_1 : False\n'
    'namespace AffinityEngine.WeightedChain\n'
    'theorem retained (i : Nat → Bool) :\n'
    + CONCL.format(order=0, bit=0) + ' := by\n'
    '  exact (fun _ : 1+2=3 => False.elim Foo._native.native_decide.ax_1_1) good\n'
    '#print axioms retained\n'
    'end AffinityEngine.WeightedChain\n'
)

SCHEMA = {
    'schema_version': 1,
    'entry_namespace': 'AffinityEngine.WeightedChain',
    'theorem': 'retained',
    'front_module': 'AffinityEngine.FreshRawInput',
    'terminal_module': 'AffinityEngine.RawTerminal',
    'total': 'AffinityEngine.WeightedTraceGeneric.total',
    'input_type': 'Nat → Bool',
}


def toy_spec(result_bit=0, output_index=0, a_width=1, b_width=1):
    return {
        'spec_version': 1, 'semantics': 'mod', 'result_width': 1,
        'result_bit': result_bit, 'output_index': output_index,
        'a': {'width': a_width, 'signed': False, 'bits': [{'kind': 'pi', 'index': 0}]},
        'b': {'width': b_width, 'signed': False, 'bits': [{'kind': 'pi', 'index': 1}]},
    }


def find_binary(name, env, candidates):
    if env.get(name) and Path(env[name]).exists():
        return Path(env[name])
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


class AuditTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ae_audit = find_binary('AE_AUDIT', os.environ,
                                   [REPO / 'audit' / 'build' / 'ae-audit',
                                    REPO / 'build' / 'audit' / 'ae-audit'])
        cls.lean = shutil.which('lean') or (os.environ.get('LEAN') or None)
        if cls.lean and not Path(cls.lean).exists():
            cls.lean = shutil.which('lean')

    def setUp(self):
        if not self.ae_audit or not self.lean:
            self.skipTest('ae-audit or lean not available')
        self.tmp = Path(tempfile.mkdtemp(prefix='ae-p5-audit-'))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def build_bundle(self, theorem=GOOD_THEOREM, product_bit=0, output_index=0,
                     spec=None, extra=None, manifest_mutate=None, policy_mutate=None):
        root = self.tmp / 'root'
        (root).mkdir(parents=True)
        for name, text in TOY_SOURCES.items():
            (root / name).write_text(text)
        for name, text in (extra or {}).items():
            (root / name).write_text(text)
        (root / 'WeightedChain.lean').write_text(theorem)
        (self.tmp / 'raw.aig').write_text('raw-bytes-toy')
        (self.tmp / 'spec.json').write_text(
            json.dumps(spec if spec is not None else toy_spec(), separators=(',', ':')))
        (self.tmp / 'schema.json').write_text(json.dumps(SCHEMA))
        raw_sha = self.sha(self.tmp / 'raw.aig')
        spec_sha = self.sha(self.tmp / 'spec.json')
        manifest = {
            'source_sha256': raw_sha, 'raw_sha256': raw_sha, 'spec_sha256': spec_sha,
            'spec_version': 1, 'input_widths': [1, 1], 'product_bit': product_bit,
            'output_index': output_index, 'entry': str(root / 'WeightedChain.lean'),
            'roots': [str(root)], 'audit_theorem': 'AffinityEngine.WeightedChain.retained',
            'status': 'sources_generated_not_audited',
        }
        if manifest_mutate:
            manifest_mutate(manifest)
        (self.tmp / 'build-manifest.json').write_text(json.dumps(manifest))
        if policy_mutate:
            policy = json.loads(POLICY.read_text())
            policy_mutate(policy)
            self.policy = self.tmp / 'axiom-policy.json'
            self.policy.write_text(json.dumps(policy))
        else:
            self.policy = POLICY
        return manifest

    def sha(self, path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def run_audit(self):
        out = self.tmp / 'out'
        proc = subprocess.run(
            [str(self.ae_audit), '--manifest', str(self.tmp / 'build-manifest.json'),
             '--raw', str(self.tmp / 'raw.aig'), '--spec', str(self.tmp / 'spec.json'),
             '--policy', str(self.policy), '--schema', str(self.tmp / 'schema.json'),
             '--out', str(out), '--lean', str(self.lean), '--jobs', '1', '--cpus', '1'],
            capture_output=True, text=True, timeout=900)
        index = json.loads((out / 'index.json').read_text())
        return proc.returncode, index

    # ---- positive controls ------------------------------------------------

    def test_positive(self):
        self.build_bundle()
        rc, index = self.run_audit()
        self.assertEqual(rc, 0, index)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['verified_axioms'], [])
        self.assertEqual(index['audit_theorem'], 'AffinityEngine.WeightedChain.retained')

    def test_genuine_native_decide_is_audited(self):
        self.build_bundle(theorem=NATIVE_GOOD_THEOREM)
        rc, index = self.run_audit()
        self.assertEqual(rc, 0, index)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['axiom_violations'], [])
        prov = index['native_provenance']
        self.assertTrue(prov and all(v == 'ok' for v in prov.values()), prov)

    def test_genuine_private_native_decide_is_audited(self):
        private_native = NATIVE_GOOD_THEOREM.replace('theorem totalOne', 'private theorem totalOne')
        self.build_bundle(theorem=private_native)
        rc, index = self.run_audit()
        self.assertEqual(rc, 0, index)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['axiom_violations'], [])

    def test_binds_each_compiled_source_hash(self):
        self.build_bundle()
        _, index = self.run_audit()
        artifacts = index['proof_artifacts']
        self.assertIn('entry', artifacts)
        self.assertIn('WeightedChain', artifacts)
        for name in ('FreshRawInput', 'WeightedTraceGeneric', 'RawTerminal'):
            self.assertIn(name, artifacts)
            self.assertEqual(len(artifacts[name]['source_sha256']), 64)

    # ---- proposition binding ----------------------------------------------

    def test_rejects_weakened_proposition(self):
        # The spec pins result_bit=1 (and the manifest agrees), so the auditor
        # reconstructs a 2^1 proposition the 2^0 theorem cannot prove.
        self.build_bundle(product_bit=1, output_index=0, spec=toy_spec(result_bit=1))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('type-check' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_spec_manifest_bit_mismatch(self):
        # The report's spec-mismatch probe: the spec says result_bit=5 while the
        # manifest pins product_bit=0.
        self.build_bundle(product_bit=0, output_index=0, spec=toy_spec(result_bit=5))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('result_bit' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_manifest_output_index_mismatch(self):
        self.build_bundle(output_index=1, spec=toy_spec(output_index=0))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('output_index' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_missing_operand_widths_in_manifest(self):
        def mutate(manifest):
            manifest.pop('input_widths', None)
        self.build_bundle(manifest_mutate=mutate)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('input_widths' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_identity_mismatch(self):
        self.build_bundle()
        manifest = json.loads((self.tmp / 'build-manifest.json').read_text())
        manifest['spec_sha256'] = '0' * 64
        (self.tmp / 'build-manifest.json').write_text(json.dumps(manifest))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('specification' in r for r in index['blocked']['reasons']))

    # ---- axiom provenance (the report's B3 blocker) -----------------------

    def test_rejects_sorry(self):
        self.build_bundle(theorem=good_theorem('  sorry\n'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertIn('sorryAx', index['axiom_violations'])

    def test_rejects_handwritten_native_stub(self):
        # ``…ax_1_1 : False`` matches the frozen regex but has no real parent:
        # the provenance introspection must refuse it (the report's fake_stub).
        self.build_bundle(theorem=evil_theorem('Evil._native.native_decide.ax_1_1'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('verified origin' in v for v in index['axiom_violations']),
                        index['axiom_violations'])

    def test_rejects_nonconforming_native_stub(self):
        # ``…ax_1_1_extra`` is outside the frozen regex: it is not approved.
        self.build_bundle(theorem=evil_theorem('Evil._native.native_decide.ax_1_1_extra'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertIn('Evil._native.native_decide.ax_1_1_extra', index['axiom_violations'])

    def test_rejects_dagger_axiom_collision(self):
        self.build_bundle(theorem=evil_theorem(f'\u00abpropext{DAGGER}\u00bb'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertEqual(index['verified_axioms'], [f'propext{DAGGER}'])
        self.assertEqual(index['axiom_violations'], [f'propext{DAGGER}'])

    def test_rejects_private_public_collision(self):
        self.build_bundle(theorem=COLLISION_THEOREM, extra={'Child.lean': COLLISION_CHILD})
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(index['axiom_violations'])
        prov = index['native_provenance']
        self.assertEqual(prov.get('Foo._native.native_decide.ax_1_1'), 'ambiguous')
        self.assertEqual(prov.get('_private.Child.0.Foo._native.native_decide.ax_1_1'), 'ok')

    def test_rejects_replaced_policy(self):
        def weaken(policy):
            policy['native_decide_axiom_pattern'] = '^.*$'
            policy['native_decide_provenance_required'] = False
        self.build_bundle(theorem=evil_theorem('Evil._native.native_decide.ax_1_1_extra'),
                          policy_mutate=weaken)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('policy' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_widened_core_axioms(self):
        def widen(policy):
            policy['core_axioms'] = policy['core_axioms'] + ['Evil._native.native_decide.ax_1_1']
        self.build_bundle(theorem=evil_theorem('Evil._native.native_decide.ax_1_1'),
                          policy_mutate=widen)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('policy' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])


if __name__ == '__main__':
    unittest.main()
