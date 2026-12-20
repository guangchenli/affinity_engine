"""M4 W19: close the ninth-audit's three residual F2/identity defects.

* **F2 conflicting theorem fields** (``tests/schema/validator.py`` plus
  ``schemas/build-manifest.schema.json``): the audit-index binding selected
  ``aggregate_theorem`` whenever it was present, so a *build* manifest whose
  authoritative field is ``audit_theorem`` could add a conflicting
  ``aggregate_theorem`` and be paired with an index that audited a different
  theorem.  A manifest names its theorem under exactly one field; a document
  carrying both is refused, and each schema forbids the foreign field entirely.

* **F2 scenario-B assumption not bound to the outer status** (validator.py):
  W18 derived ``cofactor.spec`` from ``assumption.base`` but never bound the
  assumption's base / raw / cofactor identity to the outer status, so
  conditional evidence for result bit 3 (or a zeroed raw/cofactor hash) could be
  attached to a status declaring result bit 4.  The three bindings are now
  enforced explicitly.

* **Conditional resume noncanonical ``"c": null``** (``search/input_spec.py``):
  for a no-addend specification the canonical form omits ``c``; an explicit
  ``null`` was normalised away by ``InputSpec.from_obj`` and treated as absent
  by ``_embedded_spec_types_ok``, so a status whose raw bytes differ from the
  recorded ``spec_sha256`` still passed both identity gates (and the production
  ``--resume-lean`` gate).  Both now refuse the explicit null.

The Lean-free tests run always; the production-resume replay is skipped without
caDiCaL.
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
HERE = REPO / 'tests' / 'schema'
sys.path.insert(0, str(SEARCH))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO))

import validator as V  # noqa: E402
from aigio import Builder  # noqa: E402
from assumed_spec import AssumedSpec  # noqa: E402
from booth_splice import make_rows, reference  # noqa: E402
from input_spec import (InputSpec, apply_fixed_bits, identity_matches,  # noqa: E402
                        legacy_unsigned, pi_literal, proof_identity,
                        status_identity_matches)

RUNNER = SEARCH / 'run_with_lean.py'
A_WIDTH, B_WIDTH, BIT = 4, 3, 5
RAW = 'a' * 64
COF = 'b' * 64


def _cadical():
    return os.environ.get('CADICAL') or shutil.which('cadical')


def _scenario_b_raw(folder):
    """The no-addend scenario-B fixture: ``raw = product_bit xor a:0``."""
    spec = legacy_unsigned(A_WIDTH, B_WIDTH, BIT, 0)
    n = A_WIDTH + B_WIDTH
    builder = Builder(n)
    rows = make_rows(builder, spec, False, (), 'simple')
    outputs = reference(builder, spec, rows, n, {}, 'simple')
    poisoned = builder.lxor(outputs[BIT], pi_literal(0))
    path = Path(folder) / 'scenario-b.aig'
    path.write_bytes(builder.encode([poisoned]))
    return path


def _index(theorem, entry='End2End'):
    from lean_build_graph import native_pattern_axioms
    policy = V.approved_axiom_policy_summary()
    policy['native_provenance'] = {
        n: 'ok' for n in native_pattern_axioms([], V.load_axiom_policy())}
    return {'entry': entry, 'audit_theorem': theorem,
            'audit_theorem_type': theorem + ' : True',
            'verified_axioms': ['propext', 'Classical.choice', 'Quot.sound'],
            'axiom_violations': [],
            'axiom_policy': policy,
            'proof_artifacts': {entry: {'status': 'pass'}, 'audit': {'status': 'pass'}},
            'blocked': {}, 'independently_audited': True}


class _FaultMixin(unittest.TestCase):
    def rejected(self, file_type, obj, **ctx):
        with self.assertRaises(V.ContractError):
            V.validate_document(file_type, obj, **ctx)

    def accepted(self, file_type, obj, **ctx):
        V.validate_document(file_type, obj, **ctx)


class ConflictingTheoremFieldsTest(_FaultMixin):
    """reaudit9 section 1: a manifest's theorem is bound by exactly one field."""

    def _build_manifest(self):
        spec = legacy_unsigned(2, 2, 2, 0)
        return {'source_sha256': 'c' * 64, 'raw_sha256': RAW,
                'spec_sha256': spec.spec_sha256(), 'spec_version': 1, 'spec': spec.obj(),
                'entry': '/x/ps/End2End.lean', 'roots': ['/x/ps'],
                'audit_theorem': 'AffinityEngine.End2End.resultBridge',
                'status': 'generated'}

    def test_genuine_build_manifest_binds_its_audit_theorem(self):
        manifest = self._build_manifest()
        self.accepted('audit-index',
                      _index('AffinityEngine.End2End.resultBridge', entry='End2End'),
                      manifest=manifest)

    def test_genuine_aggregate_manifest_binds_its_aggregate_theorem(self):
        manifest = {'claim': 'conjunction', 'full_word': False,
                    'aggregate_theorem': 'AffinityEngine.Word.End2End.conjunction',
                    'entry': '/x/agg/Word/End2End.lean', 'roots': ['/x/agg'],
                    'olean_dirs': [], 'spec': {}, 'word_sha256': RAW,
                    'raw_sha256': RAW, 'bits': [], 'status': 'generated'}
        self.accepted('audit-index',
                      _index('AffinityEngine.Word.End2End.conjunction',
                             entry='Word.End2End'),
                      manifest=manifest)

    def test_conflicting_theorem_fields_defeat_the_index_binding(self):
        # The reaudit9 counterexample: the authoritative ``audit_theorem`` requests
        # ``resultBridge`` while an added ``aggregate_theorem`` names the
        # ``macAssuming`` the index actually audited.  Both fields pick a
        # different theorem, so the manifest is refused instead of trusting the
        # added field.
        manifest = dict(self._build_manifest(),
                        aggregate_theorem='AffinityEngine.End2End.macAssuming')
        self.rejected('audit-index',
                      _index('AffinityEngine.End2End.macAssuming', entry='End2End'),
                      manifest=manifest)

    def test_build_manifest_schema_forbids_the_aggregate_theorem_field(self):
        manifest = dict(self._build_manifest(),
                        aggregate_theorem='AffinityEngine.End2End.macAssuming')
        self.rejected('build-manifest', manifest)

    def test_aggregate_manifest_schema_forbids_the_audit_theorem_field(self):
        manifest = {'claim': 'conjunction', 'full_word': False,
                    'aggregate_theorem': 'AffinityEngine.Word.End2End.conjunction',
                    'entry': '/x/agg/Word/End2End.lean', 'roots': ['/x/agg'],
                    'olean_dirs': [], 'spec': {}, 'word_sha256': RAW,
                    'raw_sha256': RAW, 'bits': [], 'status': 'generated',
                    'audit_theorem': 'AffinityEngine.Word.End2End.other'}
        self.rejected('word-aggregate-manifest', manifest)


class ScenarioBAssumptionOuterBindingTest(_FaultMixin):
    """reaudit9 section 2: the assumption is bound to the outer status identity."""

    def _status(self):
        base = legacy_unsigned(3, 2, 4, 0)
        assumed = AssumedSpec(base, [('a', 0, 0)], RAW, COF)
        cofactor_spec = apply_fixed_bits(base, [('a', 0, 0)])
        cofactor = {'raw_sha256': COF, 'spec': cofactor_spec.obj(),
                    'spec_sha256': cofactor_spec.spec_sha256(),
                    'spec_version': cofactor_spec.spec_version}
        status = {'scenario': 'B', 'sha256': RAW, 'raw_sha256': RAW,
                  'spec': base.obj(), 'spec_sha256': base.spec_sha256(), 'spec_version': 1,
                  'input_widths': [3, 2], 'product_bit': 4, 'output_index': 0,
                  'assumption': assumed.obj(),
                  'assumption_sha256': assumed.assumption_sha256(),
                  'cofactor': cofactor, 'cofactor_sha256': COF,
                  'cofactor_terminal': 'screened',
                  'external_terminal': 'conditional_frontend_only',
                  'cert_mode': 'none', 'lean_end_to_end': 'skipped_no_cert'}
        return status, base

    def test_genuine_scenario_b_status_is_accepted(self):
        status, _ = self._status()
        self.accepted('status', status, raw_sha256=RAW)

    def test_assumption_base_must_equal_the_outer_spec(self):
        # The reaudit9 section 2 counterexample: change the assumption base and
        # the derived cofactor to result bit 3, recompute their local hashes, but
        # leave the outer specification and its identity declaring bit 4.
        status, _ = self._status()
        other = legacy_unsigned(3, 2, 3, 0)
        assumed = AssumedSpec(other, [('a', 0, 0)], RAW, COF)
        cofactor_spec = apply_fixed_bits(other, [('a', 0, 0)])
        status['assumption'] = assumed.obj()
        status['assumption_sha256'] = assumed.assumption_sha256()
        status['cofactor']['spec'] = cofactor_spec.obj()
        status['cofactor']['spec_sha256'] = cofactor_spec.spec_sha256()
        self.rejected('status', status, raw_sha256=RAW)

    def test_assumption_raw_hash_must_equal_the_outer_raw_identity(self):
        status, _ = self._status()
        assumed = AssumedSpec(legacy_unsigned(3, 2, 4, 0), [('a', 0, 0)],
                              '0' * 64, COF)
        status['assumption'] = assumed.obj()
        status['assumption_sha256'] = assumed.assumption_sha256()
        self.rejected('status', status, raw_sha256=RAW)

    def test_assumption_cofactor_hash_must_equal_the_outer_cofactor(self):
        status, _ = self._status()
        assumed = AssumedSpec(legacy_unsigned(3, 2, 4, 0), [('a', 0, 0)],
                              RAW, '0' * 64)
        status['assumption'] = assumed.obj()
        status['assumption_sha256'] = assumed.assumption_sha256()
        self.rejected('status', status, raw_sha256=RAW)


class NoncanonicalNullAddendTest(_FaultMixin):
    """reaudit9 section 3: an explicit null addend is noncanonical and refused."""

    def _spec(self):
        return legacy_unsigned(2, 2, 2, 0)

    def test_genuine_no_addend_record_is_accepted(self):
        spec = self._spec()
        record = dict(proof_identity(RAW, spec), spec=spec.obj())
        self.assertTrue(identity_matches(record, RAW, spec))
        self.assertTrue(status_identity_matches(record, RAW, spec))

    def test_explicit_null_addend_is_refused_by_both_identity_gates(self):
        spec = self._spec()
        record = dict(proof_identity(RAW, spec), spec=spec.obj())
        record['spec']['c'] = None
        self.assertFalse(identity_matches(record, RAW, spec))
        self.assertFalse(status_identity_matches(record, RAW, spec))

    def test_from_obj_refuses_an_explicit_null_addend(self):
        obj = dict(self._spec().obj(), c=None)
        with self.assertRaises(ValueError):
            InputSpec.from_obj(obj)

    def test_embedded_spec_type_guard_refuses_an_explicit_null_addend(self):
        from input_spec import _embedded_spec_types_ok
        obj = dict(self._spec().obj(), c=None)
        self.assertFalse(_embedded_spec_types_ok(obj))

    def test_schema_forbids_a_null_addend(self):
        self.rejected('input-spec', dict(self._spec().obj(), c=None))


@unittest.skipUnless(_cadical() and RUNNER.is_file(),
                     'the production resume replay needs caDiCaL')
class NullAddendProductionResumeTest(unittest.TestCase):
    """The production ``--resume-lean`` gate refuses the noncanonical null addend."""

    def _env(self):
        return dict(os.environ, PYTHONPATH=str(SEARCH) + os.pathsep + str(REPO),
                    LEAN=os.environ.get('LEAN', 'lean'))

    def _common(self, aig, out):
        return [str(aig), '--a-width', str(A_WIDTH), '--b-width', str(B_WIDTH),
                '--product-bit', str(BIT), '--output-index', '0', '--model', 'simple',
                '--recovery-rounds', '0', '--jobs', '1', '--cpus', '1',
                '--assume', 'a:0=0', '--out', str(out)]

    def _run(self, base):
        env = self._env()
        aig = _scenario_b_raw(base)
        proc = subprocess.run([sys.executable, str(RUNNER),
                               *self._common(aig, base / 'run'), '--no-cert'],
                              cwd=str(REPO), env=env, capture_output=True, text=True,
                              timeout=300)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return aig

    def _stub_lean(self, base):
        d = base / 'fake-lean'
        (d / '.lake/build/lib/lean').mkdir(parents=True)
        (d / '.lake/packages').mkdir(parents=True)
        (d / '.lake/build/lib/lean/PacSat.olean').write_bytes(b'')
        return d

    def _resume(self, base, aig, lean_dir):
        env = self._env()
        env['PAC_SAT_LEAN_DIR'] = str(lean_dir)
        return subprocess.run([sys.executable, str(RUNNER),
                               *self._common(aig, base / 'run'), '--resume-lean'],
                              cwd=str(REPO), env=env, capture_output=True, text=True,
                              timeout=300)

    def test_genuine_resume_passes_the_identity_gate(self):
        base = Path(tempfile.mkdtemp(prefix='ae-w19-null-ok-', dir='/tmp'))
        try:
            aig = self._run(base)
            proc = self._resume(base, aig, self._stub_lean(base))
            self.assertNotIn('different specification', proc.stdout + proc.stderr)
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_null_addend_is_refused_by_production_resume(self):
        base = Path(tempfile.mkdtemp(prefix='ae-w19-null-', dir='/tmp'))
        try:
            aig = self._run(base)
            status = base / 'run/search/status.json'
            doc = json.loads(status.read_text())
            doc['spec']['c'] = None
            status.write_text(json.dumps(doc, indent=2) + '\n')
            proc = self._resume(base, aig, self._stub_lean(base))
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertIn('different specification', proc.stdout + proc.stderr)
        finally:
            shutil.rmtree(base, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
