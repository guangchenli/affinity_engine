"""F2 identity/version/theorem/mapping binding tests (M4 W3, fixes audit M5).

Each test pins a contract relation that the pre-fix validator failed to enforce:
unknown ``spec_version``/``word_version``, an incomplete or stale proof identity,
a non-recomputed ``spec_sha256``, a theorem name outside the manifest entry
namespace, a per-bit word mapping that no longer matches the ``WordSpec``
bijection, and a transfer receipt not bound to its assumption/cofactor.  The
same suite also pins the B3 axiom whitelist enforced by ``lean_build_graph.py``
(a hand-written ``axiom extraTrust`` must fail the independent audit, while the
approved core + ``native_decide`` stubs pass and are recorded in the index).
"""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / 'search'))

import validator as V  # noqa: E402
from assumed_spec import AssumedSpec  # noqa: E402
from aigio import Builder  # noqa: E402
from input_spec import (apply_fixed_bits, fixed_unsigned, identity_matches,  # noqa: E402
                        legacy_unsigned, mac_signed, proof_identity, signed_mult,
                        status_identity_matches)
from transfer_check import build_query  # noqa: E402
from word_spec import WordSpec  # noqa: E402


def _fake_hash(c='a'):
    return c * 64


def _lean():
    if os.environ.get('LEAN'):
        return Path(os.environ['LEAN'])
    found = shutil.which('lean')
    return Path(found) if found else None


class _FaultMixin(unittest.TestCase):
    def rejected(self, file_type, obj, **ctx):
        with self.assertRaises(V.ContractError):
            V.validate_document(file_type, obj, **ctx)

    def accepted(self, file_type, obj, **ctx):
        V.validate_document(file_type, obj, **ctx)


class StatusBindingTest(_FaultMixin):
    def _status(self):
        spec = legacy_unsigned(1, 1, 0, 0)
        raw = _fake_hash()
        return {'external_terminal': 'screened', 'cert_mode': 'lrat',
                'lean_end_to_end': 'audited',
                'audit_theorem': 'AffinityEngine.End2End.mult',
                'lean_audit': '/tmp/lean-audit/index.json',
                'sha256': raw, 'raw_sha256': raw,
                'spec': spec.obj(), 'spec_sha256': spec.spec_sha256(),
                'spec_version': 1}

    def test_minimal_audit_example_is_rejected(self):
        # The audit's minimal counterexample: spec_version=999, no identity.
        self.rejected('status', dict(cert_mode='lrat', external_terminal='screened',
                                     lean_end_to_end='audited', audit_theorem='x',
                                     lean_audit='missing', spec_version=999,
                                     schema_version=999))

    def test_unknown_spec_version_is_rejected(self):
        bad = dict(self._status(), spec_version=999)
        self.rejected('status', bad, raw_sha256=_fake_hash())

    def test_incomplete_identity_is_rejected(self):
        full = self._status()
        for field in ('raw_sha256', 'spec_sha256', 'spec_version'):
            bad = copy.deepcopy(full)
            bad.pop(field)
            self.rejected('status', bad, raw_sha256=_fake_hash())

    def test_consistent_status_is_accepted(self):
        self.accepted('status', self._status(), raw_sha256=_fake_hash())

    def _scenario_b(self):
        base = legacy_unsigned(3, 2, 4, 0)
        assumed = AssumedSpec(base, [('a', 0, 0)], _fake_hash(), _fake_hash('b'))
        # The cofactor specification is the base with the assumed primary input
        # tied to a constant; substituting the free-input base spec would prove
        # the unconditional statement and must be rejected.
        cofactor_spec = apply_fixed_bits(base, [('a', 0, 0)])
        cofactor = {'raw_sha256': assumed.cofactor_sha256, 'spec': cofactor_spec.obj(),
                    'spec_sha256': cofactor_spec.spec_sha256(),
                    'spec_version': cofactor_spec.spec_version}
        status = {'scenario': 'B', 'sha256': _fake_hash(), 'raw_sha256': _fake_hash(),
                  'spec': base.obj(), 'spec_sha256': base.spec_sha256(), 'spec_version': 1,
                  'input_widths': [3, 2], 'product_bit': 4, 'output_index': 0,
                  'assumption': assumed.obj(),
                  'assumption_sha256': assumed.assumption_sha256(),
                  'cofactor': cofactor, 'cofactor_sha256': assumed.cofactor_sha256,
                  'cofactor_terminal': 'screened', 'external_terminal': 'conditional_frontend_only',
                  'cert_mode': 'none', 'lean_end_to_end': 'skipped_no_cert'}
        return status, base

    def test_scenario_b_assumption_hash_is_recomputed(self):
        status, _ = self._scenario_b()
        self.accepted('status', status, raw_sha256=_fake_hash())
        bad = copy.deepcopy(status)
        bad['assumption_sha256'] = '0' * 64
        self.rejected('status', bad, raw_sha256=_fake_hash())
        bad2 = copy.deepcopy(status)
        bad2['cofactor_sha256'] = '0' * 64
        self.rejected('status', bad2, raw_sha256=_fake_hash())

    def test_scenario_b_cofactor_must_be_assumption_derived(self):
        # reaudit8 §4: replacing the cofactor spec with the original free-input
        # specification (with a recomputed local hash) proves the unconditional
        # statement and must be rejected.
        status, base = self._scenario_b()
        bad = copy.deepcopy(status)
        bad['cofactor']['spec'] = base.obj()
        bad['cofactor']['spec_sha256'] = base.spec_sha256()
        bad['cofactor']['spec_version'] = base.spec_version
        self.rejected('status', bad, raw_sha256=_fake_hash())

    def test_scenario_b_cofactor_spec_version_bool_is_rejected(self):
        # reaudit8 §4: ``True == 1`` must not let a JSON boolean stand in for the
        # integer cofactor spec version.
        status, _ = self._scenario_b()
        bad = copy.deepcopy(status)
        bad['cofactor']['spec_version'] = True
        self.rejected('status', bad, raw_sha256=_fake_hash())

    def test_status_output_index_must_match_the_spec(self):
        # reaudit8 §4: a tampered flat output_index (e.g. 99) must be rejected.
        status, _ = self._scenario_b()
        bad = copy.deepcopy(status)
        bad['output_index'] = 99
        self.rejected('status', bad, raw_sha256=_fake_hash())


class FrontierLegacyBindingTest(_FaultMixin):
    def test_legacy_unknown_spec_version_is_rejected(self):
        legacy = {'input_widths': [16, 16], 'model': 'simple',
                  'original_sha256': _fake_hash(), 'spec_version': 999}
        self.rejected('frontier-summary', legacy, raw_sha256=_fake_hash())
        good = {'input_widths': [16, 16], 'model': 'simple', 'original_sha256': _fake_hash()}
        self.accepted('frontier-summary', good, raw_sha256=_fake_hash())


class ManifestBindingTest(_FaultMixin):
    def _manifest(self):
        spec = mac_signed(2, 2, 2, True, True, 0, 0, signed_c=True)
        return {'source_sha256': _fake_hash('c'),
                'raw_sha256': _fake_hash(), 'spec_sha256': spec.spec_sha256(),
                'spec_version': 1, 'spec': spec.obj(),
                'entry': '/x/ps/Bit0/End2End.lean', 'roots': ['/x/ps'],
                'audit_theorem': 'AffinityEngine.Bit0.End2End.mac', 'status': 'generated'}

    def test_consistent_manifest_is_accepted(self):
        self.accepted('build-manifest', self._manifest())

    def test_unknown_spec_version_is_rejected(self):
        self.rejected('build-manifest', dict(self._manifest(), spec_version=99))

    def test_spec_hash_is_recomputed(self):
        self.rejected('build-manifest', dict(self._manifest(), spec_sha256='0' * 64))

    def test_partial_identity_is_rejected(self):
        manifest = self._manifest()
        manifest.pop('raw_sha256')
        manifest.pop('spec_sha256')
        self.rejected('build-manifest', manifest)

    def test_theorem_must_match_entry_namespace(self):
        self.rejected('build-manifest', dict(self._manifest(),
                                             audit_theorem='AffinityEngine.End2End.mult'))

    def test_sibling_status_cross_check(self):
        manifest = self._manifest()
        manifest.pop('spec')  # no embedded spec: rely on the sibling status
        status = {'raw_sha256': manifest['raw_sha256'], 'spec_sha256': manifest['spec_sha256'],
                  'spec_version': 1}
        self.accepted('build-manifest', manifest, status=status)
        self.rejected('build-manifest', dict(manifest, spec_sha256='0' * 64), status=status)

    def test_standalone_zero_identity_is_rejected(self):
        # M5: an unsigned standalone manifest carries the proof identity copied
        # from the frontier summary and cannot recompute spec_sha256 on its own;
        # the all-zero sentinel filled in to satisfy the presence check is not a
        # produced identity and must be refused.
        manifest = self._manifest()
        manifest.pop('spec')
        self.rejected('build-manifest', dict(manifest, spec_sha256='0' * 64))
        self.rejected('build-manifest', dict(manifest, raw_sha256='0' * 64))


class AuditIndexBindingTest(_FaultMixin):
    def _manifest(self):
        spec = mac_signed(2, 2, 2, True, True, 0, 0, signed_c=True)
        return {'source_sha256': _fake_hash('c'), 'raw_sha256': _fake_hash(),
                'spec_sha256': spec.spec_sha256(), 'spec_version': 1, 'spec': spec.obj(),
                'entry': '/x/ps/Bit0/End2End.lean', 'roots': ['/x/ps'],
                'audit_theorem': 'AffinityEngine.Bit0.End2End.mac', 'status': 'generated'}

    def _index(self, **over):
        from lean_build_graph import native_pattern_axioms
        index = {'entry': 'Bit0.End2End',
                 'audit_theorem': 'AffinityEngine.Bit0.End2End.mac',
                 'audit_theorem_type': 'AffinityEngine.Bit0.End2End.mac : True',
                 'verified_axioms': ['propext', 'Classical.choice', 'Quot.sound'],
                 'axiom_violations': [],
                 'axiom_policy': V.approved_axiom_policy_summary(),
                 'proof_artifacts': {'Bit0.End2End': {'status': 'pass'},
                                     'audit': {'status': 'pass'}},
                 'blocked': {}, 'independently_audited': True}
        # A genuine index records the origin verdict for every native_decide stub
        # of its verified axiom set; mirror that so the positive fixtures stay
        # genuine unless a test overrides the policy or the provenance explicitly.
        if 'axiom_policy' not in over:
            policy = dict(index['axiom_policy'])
            candidates = native_pattern_axioms(over.get('verified_axioms',
                                                        index['verified_axioms']),
                                               V.load_axiom_policy())
            policy['native_provenance'] = {n: 'ok' for n in candidates}
            index['axiom_policy'] = policy
        index.update(over)
        return index

    def test_consistent_index_is_accepted(self):
        self.accepted('audit-index', self._index(), manifest=self._manifest())

    def test_theorem_bound_to_manifest(self):
        self.rejected('audit-index', self._index(audit_theorem='AffinityEngine.Bit0.End2End.wrong'),
                      manifest=self._manifest())

    def test_audited_index_requires_theorem_and_axiom_record(self):
        for field in ('audit_theorem', 'audit_theorem_type', 'verified_axioms'):
            index = self._index()
            index.pop(field)
            self.rejected('audit-index', index)

    def test_unapproved_axiom_is_rejected(self):
        self.rejected('audit-index', self._index(verified_axioms=['extraTrust']))

    def test_native_decide_stub_and_sorryax(self):
        self.accepted('audit-index',
                      self._index(verified_axioms=['AffinityEngine.Bit0.End2End.x._native.native_decide.ax_1_1']))
        self.rejected('audit-index', self._index(verified_axioms=['sorryAx']))
        self.rejected('audit-index', self._index(axiom_violations=['extraTrust']))

    def test_replaced_policy_sha256_is_rejected(self):
        # M5.1: the recorded policy identity must name the approved repository
        # policy; replacing the sha256 with 64 zeroes must not be accepted.
        self.rejected('audit-index',
                      self._index(axiom_policy=dict(V.approved_axiom_policy_summary(), sha256='0' * 64)))

    def test_missing_policy_record_is_rejected(self):
        index = self._index()
        index.pop('axiom_policy')
        self.rejected('audit-index', index)

    def test_policy_boundary_field_mismatch_is_rejected(self):
        self.rejected('audit-index',
                      self._index(axiom_policy=dict(V.approved_axiom_policy_summary(),
                                                    core_axioms=['extraTrust'])))

    def test_reject_all_other_false_is_rejected(self):
        # M5 (reaudit5): the projection must include reject_all_other, so an
        # index that keeps the approved policy hash while recording the boundary
        # as false (a policy that would accept every other axiom) is refused.
        self.rejected('audit-index',
                      self._index(axiom_policy=dict(V.approved_axiom_policy_summary(),
                                                    reject_all_other=False)))

    def test_provenance_requirement_integer_is_rejected(self):
        # M5 (reaudit5): Python's ``1 == True`` must not let an integer stand in
        # for the boolean boundary field.
        self.rejected('audit-index',
                      self._index(axiom_policy=dict(V.approved_axiom_policy_summary(),
                                                    native_decide_provenance_required=1,
                                                    native_provenance={})))

    def test_policy_version_bool_is_rejected(self):
        # M5 (reaudit5): ``True == 1`` must not let a JSON boolean stand in for
        # the integer policy version.
        self.rejected('audit-index',
                      self._index(axiom_policy=dict(V.approved_axiom_policy_summary(),
                                                    policy_version=True)))

    def test_native_provenance_requirement_cannot_be_flipped_with_approved_hash(self):
        # M5 (reaudit4): the approved policy projection must include
        # native_decide_provenance_required.  An index that keeps the approved
        # policy sha256 but records the requirement as false is refused.
        flipped = dict(V.approved_axiom_policy_summary(),
                       native_decide_provenance_required=False,
                       native_provenance={})
        self.rejected('audit-index', self._index(axiom_policy=flipped))

    def test_empty_native_provenance_map_with_a_stub_is_rejected(self):
        # M5 (reaudit4): an empty provenance map must not stand in for a genuine
        # origin when the verified axiom set actually contains a native stub.
        stub = 'AffinityEngine.Bit0.End2End.x._native.native_decide.ax_1_1'
        policy = dict(V.approved_axiom_policy_summary(), native_provenance={})
        self.rejected('audit-index', self._index(verified_axioms=[stub], axiom_policy=policy))

    def test_native_provenance_fail_verdict_is_rejected(self):
        # M5 (reaudit4): replacing every recorded provenance verdict with ``fail``
        # is not evidence of a genuine evaluator origin and is refused.
        stub = 'AffinityEngine.Bit0.End2End.x._native.native_decide.ax_1_1'
        policy = dict(V.approved_axiom_policy_summary(), native_provenance={stub: 'fail'})
        self.rejected('audit-index', self._index(verified_axioms=[stub], axiom_policy=policy))

    def test_padded_native_stub_name_is_rejected(self):
        # reaudit8 §4: approval strips whitespace but native-candidate detection
        # matches the original string, so a whitespace-padded stub name would be
        # approved yet escape the provenance requirement.  It must be rejected.
        stub = 'AffinityEngine.Bit0.End2End.x._native.native_decide.ax_1_1'
        policy = dict(V.approved_axiom_policy_summary(), native_provenance={})
        self.rejected('audit-index',
                      self._index(verified_axioms=[' ' + stub], axiom_policy=policy))

    def test_padded_native_provenance_key_is_rejected(self):
        # reaudit8 §4: a padded provenance key cannot line up with the detected
        # candidate set and must be refused.
        stub = 'AffinityEngine.Bit0.End2End.x._native.native_decide.ax_1_1'
        policy = dict(V.approved_axiom_policy_summary(), native_provenance={' ' + stub: 'ok'})
        self.rejected('audit-index', self._index(verified_axioms=[stub], axiom_policy=policy))


class AssumedSpecOrderTest(_FaultMixin):
    def test_out_of_order_picks_rejected(self):
        base = legacy_unsigned(4, 3, 5, 0)
        obj = {'base': base.obj(), 'picks': [['a', 1, 0], ['a', 0, 0]],
               'raw_sha256': _fake_hash(), 'cofactor_sha256': _fake_hash('b')}
        self.rejected('assumed-spec', obj)
        ordered = dict(obj, picks=[['a', 0, 0], ['a', 1, 0]])
        self.accepted('assumed-spec', ordered)


class TransferBindingTest(_FaultMixin):
    def _receipt(self):
        n = 3
        b = Builder(n)
        g1 = b.land(2, 4)
        g2 = b.land(6, 8)
        base = legacy_unsigned(2, 2, 0, 0)
        assumed = AssumedSpec(base, [('a', 0, 0), ('a', 1, 1)], _fake_hash(), _fake_hash('b'))
        pi_values = {0: 0, 1: 1}
        qb, query = build_query(n, list(b.gates), g1, g2, pi_values)
        graph = qb.encode([query['root']])
        path = Path(tempfile.mkdtemp(dir='/tmp')) / 'graph.aig'
        path.write_bytes(graph)
        receipt = {'root': query['root'], 'status': 'rup_checked', 'good': query['good'],
                   'xor': query['xor'], 'p': query['p'], 'q': query['q'],
                   'orig_po': g1, 'cof_po': g2,
                   'good_lits': list(query['good_lits']),
                   'good_chain': [list(c) for c in query['good_chain']],
                   'raw_sha256': assumed.raw_sha256, 'spec_sha256': assumed.base.spec_sha256(),
                   'spec_version': 1,
                   'assumption_sha256': assumed.assumption_sha256(),
                   'cofactor_sha256': assumed.cofactor_sha256}
        return receipt, assumed, path

    def test_consistent_transfer_is_accepted(self):
        receipt, assumed, path = self._receipt()
        self.accepted('transfer-receipt', receipt, graph_path=path, assumption=assumed)

    def test_assumption_hash_tamper_rejected(self):
        receipt, assumed, path = self._receipt()
        self.rejected('transfer-receipt', dict(receipt, assumption_sha256='0' * 64),
                      graph_path=path, assumption=assumed)

    def test_good_lits_must_match_assumption(self):
        receipt, assumed, path = self._receipt()
        self.rejected('transfer-receipt', dict(receipt, good_lits=[4, 3]),
                      graph_path=path, assumption=assumed)

    def test_unknown_spec_version_rejected(self):
        receipt, assumed, path = self._receipt()
        self.rejected('transfer-receipt', dict(receipt, spec_version=999),
                      graph_path=path, assumption=assumed)


class TransferGoodChainTest(_FaultMixin):
    """M5: the transfer good cube/chain must be the producer's real construction.

    A receipt that keeps the correct picks, ``good_lits``, identity and graph but
    rewrites ``good_chain``/``good``/``root`` to unrelated literals was accepted
    before; the validator now rebuilds the conjunction from the required literals
    (in the producer's reversed order), so the forgery is rejected while the
    genuine chain is accepted.
    """

    def _receipt(self, picks, pi_values):
        n = 3
        b = Builder(n)
        g1 = b.land(2, 4)
        g2 = b.land(6, 8)
        base = legacy_unsigned(2, 2, 0, 0)
        assumed = AssumedSpec(base, picks, _fake_hash(), _fake_hash('b'))
        qb, query = build_query(n, list(b.gates), g1, g2, pi_values)
        path = Path(tempfile.mkdtemp(dir='/tmp')) / 'graph.aig'
        path.write_bytes(qb.encode([query['root']]))
        receipt = {'root': query['root'], 'status': 'rup_checked', 'good': query['good'],
                   'xor': query['xor'], 'p': query['p'], 'q': query['q'],
                   'orig_po': g1, 'cof_po': g2,
                   'good_lits': list(query['good_lits']),
                   'good_chain': [list(c) for c in query['good_chain']],
                   'raw_sha256': assumed.raw_sha256, 'spec_sha256': assumed.base.spec_sha256(),
                   'spec_version': 1,
                   'assumption_sha256': assumed.assumption_sha256(),
                   'cofactor_sha256': assumed.cofactor_sha256}
        return receipt, assumed, path

    def test_producer_reversed_chain_is_accepted(self):
        receipt, assumed, path = self._receipt(
            [('a', 0, 0), ('a', 1, 1), ('b', 0, 1)], {0: 0, 1: 1, 2: 1})
        self.assertEqual(len(receipt['good_lits']), 3)
        self.assertEqual(len(receipt['good_chain']), 2)
        self.accepted('transfer-receipt', receipt, graph_path=path, assumption=assumed)

    def test_forged_chain_is_rejected(self):
        receipt, assumed, path = self._receipt(
            [('a', 0, 0), ('a', 1, 1), ('b', 0, 1)], {0: 0, 1: 1, 2: 1})
        forged = dict(receipt, good_chain=[[0, 0, 0]], good=0, root=0)
        self.rejected('transfer-receipt', forged, graph_path=path, assumption=assumed)

    def test_graph_output_must_be_the_claimed_root(self):
        receipt, assumed, path = self._receipt(
            [('a', 0, 0), ('a', 1, 1), ('b', 0, 1)], {0: 0, 1: 1, 2: 1})
        # Re-point the graph output while leaving the receipt root untouched: the
        # receipt is no longer for this graph.
        b = Builder(3)
        other = Path(tempfile.mkdtemp(dir='/tmp')) / 'graph.aig'
        other.write_bytes(b.encode([0]))
        self.rejected('transfer-receipt', receipt, graph_path=other, assumption=assumed)


class StatusEmbeddedSpecTest(_FaultMixin):
    """M5: a status's embedded spec must agree with the referenced spec."""

    def _status(self, embedded):
        signed = mac_signed(2, 2, 2, True, True, 0, 0, signed_c=True)
        return signed, {'external_terminal': 'screened', 'cert_mode': 'lrat',
                        'lean_end_to_end': 'audited',
                        'audit_theorem': 'AffinityEngine.End2End.mac',
                        'lean_audit': '/tmp/lean-audit/index.json',
                        'sha256': _fake_hash(), 'raw_sha256': _fake_hash(),
                        'spec': embedded.obj(), 'spec_sha256': signed.spec_sha256(),
                        'spec_version': 1}

    def test_matching_embedded_spec_is_accepted(self):
        signed, status = self._status(mac_signed(2, 2, 2, True, True, 0, 0, signed_c=True))
        self.accepted('status', status, spec=signed, raw_sha256=_fake_hash())

    def test_embedded_unsigned_hiding_behind_signed_reference_is_rejected(self):
        # The embedded spec is swapped to unsigned while the signed spec is
        # supplied as the reference and the spec_sha256 still names the signed
        # spec; trusting only one of the two would accept the mismatch.
        _signed, status = self._status(legacy_unsigned(2, 2, 0, 0))
        signed = mac_signed(2, 2, 2, True, True, 0, 0, signed_c=True)
        self.rejected('status', status, spec=signed, raw_sha256=_fake_hash())


class ManifestIdentityRequiredTest(_FaultMixin):
    """M5: a build manifest always carries the complete proof identity triple."""

    def _manifest(self, spec):
        return {'source_sha256': _fake_hash('c'), 'raw_sha256': _fake_hash(),
                'spec_sha256': spec.spec_sha256(), 'spec_version': 1, 'spec': spec.obj(),
                'entry': '/x/ps/Bit0/End2End.lean', 'roots': ['/x/ps'],
                'audit_theorem': 'AffinityEngine.Bit0.End2End.mac', 'status': 'generated'}

    def test_identity_cannot_be_deleted_field_by_field_or_wholly(self):
        spec = mac_signed(2, 2, 2, True, True, 0, 0, signed_c=True)
        for field in ('raw_sha256', 'spec_sha256', 'spec_version'):
            bad = self._manifest(spec)
            bad.pop(field)
            self.rejected('build-manifest', bad)
        empty = self._manifest(spec)
        for field in ('raw_sha256', 'spec_sha256', 'spec_version'):
            empty.pop(field)
        self.rejected('build-manifest', empty)

    def test_embedded_spec_must_agree_with_referenced(self):
        spec = mac_signed(2, 2, 2, True, True, 0, 0, signed_c=True)
        manifest = self._manifest(spec)
        other = legacy_unsigned(2, 2, 0, 0)
        bad = dict(manifest, spec=other.obj())
        self.rejected('build-manifest', bad, spec=spec)
        self.accepted('build-manifest', manifest, spec=spec)


class RowAliasesGeometryTest(_FaultMixin):
    """M5/R2: sparse *contributing* subsets are legal; geometry is enforced.

    A real search artifact records only the rows that contribute below the
    selected result bit (``column_peel.frontier_tokens`` emits the rows whose
    shift is at or below the bit), so a sparse subset is legal only when it still
    contains every required contributing row.  The row ids must name real
    geometry rows for *every* model, and a complete geometry must name them all.
    """

    @staticmethod
    def _entry(row, sign=0, reference_sign=0, bits=(2, 3), aliases=()):
        return {'row': row, 'sign': sign, 'reference_sign': reference_sign,
                'reference_bits': list(bits), 'aliases': [list(a) for a in aliases]}

    def test_low_bit_one_row_sparse_subset_is_accepted(self):
        # R2: a Bit0 search receipt carries only row 0 against its two-row
        # geometry (required = rows with shift <= 0 = {0}).
        spec = legacy_unsigned(2, 2, 0, 0)
        self.accepted('row-aliases', [self._entry(0)], spec=spec, model='simple')

    def test_sparse_subset_with_all_required_rows_is_accepted(self):
        # Real M1 simple case (result bit 2): the search rows are exactly
        # [0,1,2,4] (rows 3 and 5 do not contribute below the bit).
        spec = mac_signed(3, 2, 2, True, True, 2, 0, signed_c=True)
        self.accepted('row-aliases', [self._entry(j) for j in (0, 1, 2, 4)],
                      spec=spec, model='simple')

    def test_empty_row_set_with_required_rows_is_rejected(self):
        # The exact M5 mutation: an empty list must not stand in for a case that
        # genuinely needs contributing rows.
        spec = mac_signed(3, 2, 2, True, True, 2, 0, signed_c=True)
        self.rejected('row-aliases', [], spec=spec, model='simple')

    def test_sparse_subset_missing_a_required_row_is_rejected(self):
        spec = mac_signed(3, 2, 2, True, True, 2, 0, signed_c=True)
        self.rejected('row-aliases', [self._entry(j) for j in (0, 1, 2)],
                      spec=spec, model='simple')

    def test_out_of_geometry_row_is_rejected_for_every_model(self):
        for model, spec in (('simple', mac_signed(3, 2, 2, True, True, 2, 0, signed_c=True)),
                            ('radix4', mac_signed(4, 2, 2, True, True, 2, 0, signed_c=True))):
            with self.subTest(model=model):
                self.rejected('row-aliases', [self._entry(999)], spec=spec, model=model)

    def test_unsorted_or_duplicate_rows_are_rejected(self):
        spec = legacy_unsigned(2, 2, 0, 0)
        self.rejected('row-aliases', [self._entry(1), self._entry(0)], spec=spec, model='simple')
        self.rejected('row-aliases', [self._entry(0), self._entry(0)], spec=spec, model='simple')

    def test_complete_requires_every_geometry_row(self):
        spec = legacy_unsigned(2, 2, 0, 0)
        self.rejected('row-aliases', [self._entry(0)], spec=spec, model='simple', complete=True)
        self.accepted('row-aliases', [self._entry(0), self._entry(1)],
                      spec=spec, model='simple', complete=True)

    def test_literal_reference_sign_is_accepted(self):
        # A signed correction row's reference_sign is a control *literal* (not a
        # 0/1 bit); the schema must accept the real producer value.
        self.accepted('row-aliases', [self._entry(0, sign=10, reference_sign=10)])

    def test_out_of_graph_sign_literal_is_rejected(self):
        # reaudit8 §4: when the augmented graph is supplied, the row's sign
        # control literal must be in-graph; 999999 is not a real literal.
        b = Builder(2)
        g1 = b.land(2, 4)
        g2 = b.land(g1, 6)
        path = Path(tempfile.mkdtemp(dir='/tmp')) / 'augmented.aig'
        path.write_bytes(b.encode([g2]))
        self.accepted('row-aliases', [self._entry(0, sign=0)], augmented_aig=path)
        self.rejected('row-aliases', [self._entry(0, sign=999999)], augmented_aig=path)


class WordMappingTest(_FaultMixin):
    def _word_spec(self):
        base = legacy_unsigned(2, 2, 0, 0)
        return WordSpec.from_obj({'word_version': 1, 'base': base.obj(),
                                  'po_map': [{'output_index': i, 'result_bit': i}
                                             for i in range(4)]})

    def _report(self):
        ws = self._word_spec()
        bits = [{'result_bit': e.result_bit, 'output_index': e.output_index,
                 'module_prefix': f'Bit{e.result_bit}', 'status': 'audited'}
                for e in ws.po_map]
        return {'raw_sha256': _fake_hash(), 'word_sha256': ws.word_sha256(),
                'claim': ws.claim(), 'full_word': True, 'result_width': ws.base.result_width,
                'bit_count': len(ws.po_map),
                'budget': {'model': 'auto', 'solver_seconds': 1, 'conflicts': 0,
                           'cert_mode': 'lrat'},
                'bits': bits, 'summary': {'audited': len(bits)}, 'complete': True,
                'aggregate': None}

    def test_report_accepts_bijection(self):
        self.accepted('word-report', self._report(), word_spec=self._word_spec())

    def test_duplicate_bit_rejected(self):
        report = self._report()
        report['bits'][1] = copy.deepcopy(report['bits'][0])
        self.rejected('word-report', report, word_spec=self._word_spec())

    def test_unknown_word_version(self):
        obj = self._word_spec().obj()
        obj['word_version'] = 99
        self.rejected('word-spec', obj)

    def _aggregate(self):
        ws = self._word_spec()
        bits = [{'result_bit': e.result_bit, 'output_index': e.output_index,
                 'module_prefix': f'Bit{e.result_bit}', 'literal': 2 * (e.output_index + 1),
                 'spec_sha256': ws.per_bit(e.result_bit).spec_sha256(),
                 'spec_version': 1, 'raw_sha256': _fake_hash()}
                for e in ws.po_map]
        return {'claim': 'word', 'full_word': True,
                'aggregate_theorem': 'AffinityEngine.Word.End2End.word',
                'entry': '/x/agg/Word/End2End.lean', 'roots': ['/x/agg'],
                'olean_dirs': ['/x/run/Bit0/oleans'], 'spec': ws.obj(),
                'word_sha256': ws.word_sha256(), 'raw_sha256': _fake_hash(),
                'bits': bits, 'status': 'generated'}

    def test_aggregate_accepts_consistent(self):
        self.accepted('word-aggregate-manifest', self._aggregate(), word_spec=self._word_spec())

    def test_aggregate_output_index_and_theorem_rejected(self):
        bad = copy.deepcopy(self._aggregate())
        bad['bits'][0]['output_index'] = 99
        self.rejected('word-aggregate-manifest', bad, word_spec=self._word_spec())
        bad2 = copy.deepcopy(self._aggregate())
        bad2['aggregate_theorem'] = 'AffinityEngine.Word.End2End.wrong'
        self.rejected('word-aggregate-manifest', bad2, word_spec=self._word_spec())

    def test_aggregate_embedded_spec_must_match(self):
        bad = copy.deepcopy(self._aggregate())
        bad['spec']['po_map'][0]['result_bit'] = 3
        self.rejected('word-aggregate-manifest', bad, word_spec=self._word_spec())

    def test_aggregate_per_bit_identity_is_required(self):
        # reaudit8 §4: each per-bit entry must carry its own proof identity;
        # dropping raw_sha256/spec_sha256/spec_version must be rejected rather
        # than silently skipped.
        for field in ('raw_sha256', 'spec_sha256', 'spec_version'):
            bad = copy.deepcopy(self._aggregate())
            bad['bits'][0].pop(field)
            self.rejected('word-aggregate-manifest', bad, word_spec=self._word_spec())


class AggregateAuditTheoremBindingTest(_FaultMixin):
    """reaudit8 §4: an aggregate manifest binds via ``aggregate_theorem``.

    ``validate_audit_index`` used to check only ``manifest.audit_theorem``, which
    an aggregate (word) manifest does not carry, so a genuine aggregate audit of
    an unrelated theorem could be paired with a manifest requesting
    ``...conjunction``.  The index theorem must match whichever field the
    manifest carries.
    """

    def _manifest(self):
        return {'claim': 'conjunction', 'full_word': False,
                'aggregate_theorem': 'AffinityEngine.Word.End2End.conjunction',
                'entry': '/x/agg/Word/End2End.lean', 'roots': ['/x/agg'],
                'olean_dirs': [], 'spec': {}, 'word_sha256': _fake_hash(),
                'raw_sha256': _fake_hash(), 'bits': [], 'status': 'generated'}

    def _index(self, theorem, entry='Word.End2End'):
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

    def test_conjunction_manifest_binds_the_aggregate_theorem(self):
        manifest = self._manifest()
        self.accepted('audit-index',
                      self._index('AffinityEngine.Word.End2End.conjunction'),
                      manifest=manifest)
        self.rejected('audit-index',
                      self._index('AffinityEngine.Word.End2End.reqSourceEq'),
                      manifest=manifest)


class ResumeEmbeddedSpecIdentityTest(unittest.TestCase):
    """reaudit4 §7: resume identity must re-hash the *embedded* specification.

    ``identity_matches`` used to compare only the recorded ``spec_sha256``, so a
    record could embed a contradictory ``spec`` (e.g. a flipped ``b.signed``)
    while keeping the original hash, or drop both identity fields and fall back
    to the legacy path.  The embedded spec is now re-hashed and checked, and the
    legacy fallback requires a genuinely legacy record (no embedded ``spec``).
    """

    _RAW = 'e1c510458a707e1f16c75255fe44895f585cb56d29e3d4e4b87d4c244bf3c5e9'

    def _signed(self):
        return mac_signed(2, 2, 2, True, True, 2, 0, signed_c=True)

    def test_genuine_embedded_spec_is_accepted(self):
        spec = self._signed()
        record = dict(proof_identity(self._RAW, spec), spec=spec.obj())
        self.assertTrue(identity_matches(record, self._RAW, spec))

    def test_embedded_signedness_flip_with_retained_hash_is_rejected(self):
        spec = self._signed()
        flipped = mac_signed(2, 2, 2, True, False, 2, 0, signed_c=True)
        self.assertNotEqual(flipped.spec_sha256(), spec.spec_sha256())
        record = dict(proof_identity(self._RAW, spec), spec=flipped.obj())
        self.assertFalse(identity_matches(record, self._RAW, spec))

    def test_identity_fields_removed_with_embedded_spec_is_rejected(self):
        spec = self._signed()
        record = {'raw_sha256': self._RAW, 'spec': spec.obj()}
        self.assertFalse(identity_matches(record, self._RAW, spec))

    def _record(self, spec):
        return dict(proof_identity(self._RAW, spec), spec=spec.obj())

    def test_embedded_bool_spec_version_is_rejected(self):
        # reaudit8 §3: the embedded spec is validated with exact JSON types
        # *before* the coercing constructor re-hashes it; ``spec_version=true``
        # (``int(True) == 1``) must not stand in for the integer version.
        spec = self._signed()
        record = self._record(spec)
        record['spec']['spec_version'] = True
        self.assertFalse(identity_matches(record, self._RAW, spec))
        self.assertFalse(status_identity_matches(record, self._RAW, spec))

    def test_embedded_float_spec_version_is_rejected(self):
        spec = self._signed()
        record = self._record(spec)
        record['spec']['spec_version'] = 1.9
        self.assertFalse(identity_matches(record, self._RAW, spec))
        self.assertFalse(status_identity_matches(record, self._RAW, spec))

    def test_embedded_string_signedness_is_rejected(self):
        # ``bool('false')`` is True but the JSON type is a string, not a bool.
        spec = self._signed()
        record = self._record(spec)
        record['spec']['a']['signed'] = 'false'
        self.assertFalse(identity_matches(record, self._RAW, spec))
        self.assertFalse(status_identity_matches(record, self._RAW, spec))


_CADICAL = os.environ.get('CADICAL') or shutil.which('cadical')
_RESUME_AIG = REPO / 'examples/signed_mac/signed-mac-2x2-c2.aig'
_RESUME_SPEC = REPO / 'examples/signed_mac/spec-signed-mac-2x2-c2.json'


@unittest.skipUnless(_CADICAL and _RESUME_AIG.is_file(),
                     'the conditional-resume check needs cadical and the signed-MAC corpus')
class ConditionalResumeIdentityTest(unittest.TestCase):
    """M6/§6: a resumed conditional run re-checks the cofactor search identity.

    A resumed scenario-B run builds the conditional transfer on the saved
    cofactor *search* status, so it must re-run the same identity comparison as a
    fresh run: zeroing ``sha256``/``raw_sha256``/``spec_sha256`` in the saved
    status is refused before any Lean work, while the genuine status passes the
    gate.  The gate is exercised with a stub ``PAC_SAT_LEAN_DIR`` (an empty
    ``PacSat.olean``) so no Lean build is required; the genuine resume is only
    asserted *not* to be refused for an identity reason.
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

    def _resume(self, base, lean_dir):
        env = self._env()
        env['PAC_SAT_LEAN_DIR'] = str(lean_dir)
        return subprocess.run(
            [sys.executable, str(REPO / 'search/run_with_lean.py'), str(_RESUME_AIG),
             '--input-spec', str(_RESUME_SPEC), '--assume', 'a:0=0', '--resume-lean',
             '--out', str(base / 'run')],
            cwd=str(REPO), env=env, capture_output=True, text=True, timeout=300)

    def _stub_lean(self, base):
        d = base / 'fake-lean'
        (d / '.lake/build/lib/lean').mkdir(parents=True)
        (d / '.lake/packages').mkdir(parents=True)
        (d / '.lake/build/lib/lean/PacSat.olean').write_bytes(b'')
        return d

    def test_zeroed_cofactor_identity_is_refused(self):
        base = Path(tempfile.mkdtemp(prefix='ae-resume-id-', dir='/tmp'))
        try:
            self._setup(base)
            status = base / 'run/search/status.json'
            doc = json.loads(status.read_text())
            for field in ('sha256', 'raw_sha256', 'spec_sha256'):
                if field in doc:
                    doc[field] = '0' * 64
            status.write_text(json.dumps(doc, indent=2))
            proc = self._resume(base, self._stub_lean(base))
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertIn('not linked', proc.stdout + proc.stderr)
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_genuine_cofactor_identity_passes_the_gate(self):
        base = Path(tempfile.mkdtemp(prefix='ae-resume-ok-', dir='/tmp'))
        try:
            self._setup(base)
            proc = self._resume(base, self._stub_lean(base))
            # The genuine status passes the identity gate; it only fails later when
            # the stub Lean toolchain cannot compile the generated proof.
            self.assertNotIn('not linked', proc.stdout + proc.stderr)
            self.assertNotIn('different specification', proc.stdout + proc.stderr)
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def _mutate_status(self, base, mutate):
        status = base / 'run/search/status.json'
        doc = json.loads(status.read_text())
        mutate(doc)
        status.write_text(json.dumps(doc, indent=2))

    def test_embedded_signedness_flip_with_retained_hash_is_refused(self):
        base = Path(tempfile.mkdtemp(prefix='ae-resume-spec-', dir='/tmp'))
        try:
            self._setup(base)

            def flip(doc):
                doc['spec']['b']['signed'] = not doc['spec']['b']['signed']
            self._mutate_status(base, flip)
            proc = self._resume(base, self._stub_lean(base))
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertIn('different specification', proc.stdout + proc.stderr)
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_identity_fields_removed_with_embedded_spec_is_refused(self):
        base = Path(tempfile.mkdtemp(prefix='ae-resume-noid-', dir='/tmp'))
        try:
            self._setup(base)

            def strip(doc):
                doc.pop('spec_sha256', None)
                doc.pop('spec_version', None)
            self._mutate_status(base, strip)
            proc = self._resume(base, self._stub_lean(base))
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertIn('different specification', proc.stdout + proc.stderr)
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_all_spec_fields_removed_does_not_select_legacy(self):
        # reaudit5 §5: deleting ``spec`` with ``spec_sha256``/``spec_version``
        # used to select the legacy branch (a record with no spec identity and no
        # embedded spec); a status is not legacy, so the resume is refused.
        base = Path(tempfile.mkdtemp(prefix='ae-resume-legacy-', dir='/tmp'))
        try:
            self._setup(base)

            def strip(doc):
                doc.pop('spec', None)
                doc.pop('spec_sha256', None)
                doc.pop('spec_version', None)
            self._mutate_status(base, strip)
            proc = self._resume(base, self._stub_lean(base))
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertIn('different specification', proc.stdout + proc.stderr)
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_raw_sha256_removed_does_not_fall_back_to_sha256(self):
        # reaudit5 §5: deleting only ``raw_sha256`` used to fall back to the
        # generic ``sha256``; a status must carry the proof ``raw_sha256``.
        base = Path(tempfile.mkdtemp(prefix='ae-resume-raw-', dir='/tmp'))
        try:
            self._setup(base)

            def strip(doc):
                doc.pop('raw_sha256', None)
            self._mutate_status(base, strip)
            proc = self._resume(base, self._stub_lean(base))
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertIn('different specification', proc.stdout + proc.stderr)
        finally:
            shutil.rmtree(base, ignore_errors=True)

    @unittest.skipUnless(os.environ.get('AE_F2_REPLAY') == '1',
                         'set AE_F2_REPLAY=1 for the certified conditional-resume replay')
    def test_genuine_certified_conditional_resume_is_audited(self):
        # The genuine positive: a certified scenario-B run resumes with the real
        # Lean toolchain and remains ``rc=0`` / ``lean_end_to_end=audited``.  The
        # complete modern status identity is what makes both negatives above
        # distinguishable from it.
        base = Path(tempfile.mkdtemp(prefix='ae-resume-cert-', dir='/tmp'))
        try:
            proc = subprocess.run(
                [sys.executable, str(REPO / 'search/run_with_lean.py'), str(_RESUME_AIG),
                 '--input-spec', str(_RESUME_SPEC), '--assume', 'a:0=0',
                 '--jobs', '2', '--cpus', '2', '--out', str(base / 'run')],
                cwd=str(REPO), env=self._env(), capture_output=True, text=True, timeout=1800)
            self.assertEqual(proc.returncode, 0, proc.stdout[-2000:] + proc.stderr[-2000:])
            self.assertEqual(json.loads((base / 'run/status.json').read_text())['lean_end_to_end'],
                             'audited')
            resumed = self._resume(base, REPO / 'toolchain')
            self.assertEqual(resumed.returncode, 0, resumed.stdout[-2000:] + resumed.stderr[-2000:])
            status = json.loads((base / 'run/status.json').read_text())
            self.assertEqual(status['lean_end_to_end'], 'audited')
            self.assertEqual(status['external_terminal'], 'screened')
        finally:
            shutil.rmtree(base, ignore_errors=True)


@unittest.skipIf(_lean() is None, 'the Lean toolchain is not available')
class LeanAxiomPolicyTest(unittest.TestCase):
    """B3: the independent audit enforces the approved axiom whitelist."""

    def _run(self, source, audit):
        lean = _lean()
        base = Path(tempfile.mkdtemp(prefix='ae-axpol-', dir='/tmp'))
        (base / 'Generated.lean').write_text(source)
        env = dict(os.environ, PYTHONPATH=str(REPO / 'search') + os.pathsep + str(REPO))
        env.setdefault('PAC_SAT_LEAN_DIR', str(REPO / 'toolchain'))
        proc = subprocess.run(
            [sys.executable, str(REPO / 'search/lean_build_graph.py'),
             str(base / 'Generated.lean'), '--roots', str(base), '--lean', str(lean),
             '--oleans', str(base / 'oleans'), '--logs', str(base / 'logs'), '--audit', audit],
            cwd=str(REPO), env=env, capture_output=True, text=True, timeout=300)
        index = json.loads((base / 'logs' / 'index.json').read_text())
        shutil.rmtree(base, ignore_errors=True)
        return proc, index

    def test_hand_written_axiom_fails_the_audit(self):
        proc, index = self._run('axiom extraTrust : False\ntheorem bad : False := extraTrust\n', 'bad')
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(index['independently_audited'])
        self.assertIn('extraTrust', index['axiom_violations'])

    def test_native_decide_stub_is_approved_and_recorded(self):
        proc, index = self._run('def n : Nat := 3\ntheorem natok : n = 3 := by native_decide\n', 'natok')
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(index['independently_audited'])
        self.assertTrue(index['verified_axioms'], index.get('verified_axioms'))
        self.assertEqual(index['axiom_violations'], [])
        for name in index['verified_axioms']:
            self.assertTrue(V.is_approved_axiom(name), name)


if __name__ == '__main__':
    unittest.main()
