"""Out-of-library auditor tests (M5 P5c).

Builds a self-contained toy Lean bundle (Lean core only, no PacSat/Mathlib) whose
naming mirrors the ported proof emitters, then checks that ae-audit:

  * issues independently_audited=true only when the generated theorem
    type-checks against the auditor's own reconstructed proposition and its
    axiom set is inside the policy;
  * rejects a weakened proposition (a proof bit not pinned by the manifest);
  * rejects an identity mismatch (a specification the manifest did not bind);
  * rejects a forbidden axiom (sorryAx).

The real foundation (PacSat + Mathlib) is not built in every worktree, so the
auditor's machinery is exercised on the toy bundle; the same binary is pointed at
the real generated sources when the toolchain is installed.
"""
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

GOOD_THEOREM = (
    'import FreshRawInput\n'
    'import WeightedTraceGeneric\n'
    'import RawTerminal\n'
    'namespace AffinityEngine.WeightedChain\n'
    'theorem retained (i : Nat → Bool) :\n'
    '    (AffinityEngine.RawTerminal.source.outputs[0]?).map '
    '(AffinityEngine.RawTerminal.source.denote i) =\n'
    '    some (decide (AffinityEngine.WeightedTraceGeneric.total '
    'AffinityEngine.FreshRawInput.F i AffinityEngine.FreshRawInput.frontier '
    '/ 2^0 % 2 = 1)) := by\n'
    '  rw [show (AffinityEngine.RawTerminal.source.outputs[0]?).map '
    '(AffinityEngine.RawTerminal.source.denote i) = some true from rfl]\n'
    '  rw [show AffinityEngine.WeightedTraceGeneric.total '
    'AffinityEngine.FreshRawInput.F i AffinityEngine.FreshRawInput.frontier = 1 '
    'from rfl]\n'
    '  rfl\n'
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

    def build_bundle(self, theorem=GOOD_THEOREM, product_bit=0, spec_text='{"spec":"toy"}'):
        root = self.tmp / 'root'
        (root).mkdir(parents=True)
        for name, text in TOY_SOURCES.items():
            (root / name).write_text(text)
        (root / 'WeightedChain.lean').write_text(theorem)
        (self.tmp / 'raw.aig').write_text('raw-bytes-toy')
        (self.tmp / 'spec.json').write_text(spec_text)
        (self.tmp / 'schema.json').write_text(json.dumps(SCHEMA))
        raw_sha = self.sha(self.tmp / 'raw.aig')
        spec_sha = self.sha(self.tmp / 'spec.json')
        manifest = {
            'source_sha256': raw_sha, 'raw_sha256': raw_sha, 'spec_sha256': spec_sha,
            'spec_version': 1, 'input_widths': [1, 1], 'product_bit': product_bit,
            'output_index': 0, 'entry': str(root / 'WeightedChain.lean'),
            'roots': [str(root)], 'audit_theorem': 'AffinityEngine.WeightedChain.retained',
            'status': 'sources_generated_not_audited',
        }
        (self.tmp / 'build-manifest.json').write_text(json.dumps(manifest))
        return manifest

    def sha(self, path):
        import hashlib
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def run_audit(self):
        out = self.tmp / 'out'
        proc = subprocess.run(
            [str(self.ae_audit), '--manifest', str(self.tmp / 'build-manifest.json'),
             '--raw', str(self.tmp / 'raw.aig'), '--spec', str(self.tmp / 'spec.json'),
             '--policy', str(POLICY), '--schema', str(self.tmp / 'schema.json'),
             '--out', str(out), '--lean', str(self.lean), '--jobs', '1', '--cpus', '1'],
            capture_output=True, text=True)
        index = json.loads((out / 'index.json').read_text())
        return proc.returncode, index

    def test_positive(self):
        self.build_bundle()
        rc, index = self.run_audit()
        self.assertEqual(rc, 0, index)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['verified_axioms'], [])
        self.assertEqual(index['audit_theorem'], 'AffinityEngine.WeightedChain.retained')

    def test_rejects_weakened_proposition(self):
        # The manifest pin (product_bit) the generator ignored.
        self.build_bundle(product_bit=1)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])

    def test_rejects_identity_mismatch(self):
        self.build_bundle()
        manifest = json.loads((self.tmp / 'build-manifest.json').read_text())
        manifest['spec_sha256'] = '0' * 64
        (self.tmp / 'build-manifest.json').write_text(json.dumps(manifest))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('specification' in r for r in index['blocked']['reasons']))

    def test_rejects_sorry(self):
        bad = GOOD_THEOREM.replace('  rfl\n', '  sorry\n')
        self.build_bundle(theorem=bad)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertIn('sorryAx', index['axiom_violations'])


if __name__ == '__main__':
    unittest.main()
