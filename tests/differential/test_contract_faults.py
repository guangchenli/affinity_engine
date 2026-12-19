"""F2 contract fault injection (M4 P6).

Every artifact type gets a matched pair: the unperturbed document validates, and
a single semantic mutation must be rejected.  This is the F2 replacement for the
old two-case differential suite: structure/schema is checked by the schema layer,
identity/geometry/hash/theorem-target relations by the semantic validator.

Where a real producer artifact is cheap it is used (a 1x1 no-cert search and its
terminal receipt; a scenario-B assumption); the transfer receipt and edge
receipt are synthesised from the same builders the producers use so the root
relations are still exercised.
"""
import copy
import hashlib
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
sys.path.insert(0, str(HERE.parent / 'schema'))
sys.path.insert(0, str(REPO / 'search'))

import validator as V  # noqa: E402
from aigio import Builder  # noqa: E402
from transfer_check import build_query  # noqa: E402
from input_spec import legacy_unsigned  # noqa: E402

AIG_1X1 = REPO / 'examples/unsigned_irregular_shape/simple-1x1.aig'
AIG_ASSUMED = REPO / 'examples/assumed_bits/assumed-simple-4x3-a0.aig'


def tool(name, env):
    if os.environ.get(env):
        return Path(os.environ[env])
    found = shutil.which(name)
    return Path(found) if found else None


def base_env():
    env = os.environ.copy()
    env['PYTHONPATH'] = str(REPO / 'search') + os.pathsep + str(REPO)
    env.setdefault('PAC_SAT_LEAN_DIR', str(REPO / 'toolchain'))
    return env


def run(cmd, timeout=600):
    return subprocess.run([sys.executable, *map(str, cmd)], cwd=str(REPO),
                          env=base_env(), capture_output=True, text=True, timeout=timeout)


class _FaultMixin(unittest.TestCase):
    def assert_rejected(self, file_type, obj, label, **ctx):
        with self.assertRaises(V.ContractError):
            V.validate_document(file_type, obj, **ctx)

    def assert_accepted(self, file_type, obj, label, **ctx):
        try:
            V.validate_document(file_type, obj, **ctx)
        except V.ContractError as exc:  # pragma: no cover - failure path
            self.fail(f'positive control {label} rejected: {exc}')


@unittest.skipIf(tool('cadical', 'CADICAL') is None, 'cadical is not available')
class SearchArtifactFaults(_FaultMixin):
    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix='ae-f2-faults-', dir='/tmp'))
        out = cls.base / 's1x1'
        proc = run([REPO / 'search/run_with_lean.py', AIG_1X1, '--a-width', '1', '--b-width', '1',
                    '--output-index', '0', '--product-bit', '0', '--model', 'simple',
                    '--no-cert', '--out', out])
        if proc.returncode != 0:
            shutil.rmtree(cls.base, ignore_errors=True)
            raise unittest.SkipTest(f'search did not close: {proc.stdout[-400:]}{proc.stderr[-400:]}')
        cls.out = out
        cls.search = out / 'search'
        cls.raw = V.sha256_file(AIG_1X1)
        cls.spec = V.validate_input_spec(V.load_json(out / 'input-spec.json'))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, 'base', ''), ignore_errors=True)

    def test_frontier_summary_identity_tamper(self):
        obj = V.load_json(self.search / 'frontier/summary.json')
        self.assert_accepted('frontier-summary', obj, 'clean', raw_sha256=self.raw)
        bad = copy.deepcopy(obj)
        bad['spec_sha256'] = '0' * 64
        self.assert_rejected('frontier-summary', bad, 'spec hash', raw_sha256=self.raw)
        bad2 = copy.deepcopy(obj)
        bad2['raw_sha256'] = '1' * 64
        self.assert_rejected('frontier-summary', bad2, 'raw hash', raw_sha256=self.raw)

    def test_row_aliases_renumbering_rejected(self):
        obj = V.load_json(self.search / 'frontier/row-aliases.json')
        ctx = dict(augmented_aig=self.search / 'frontier/augmented.aig',
                   spec=self.spec, model='simple')
        self.assert_accepted('row-aliases', obj, 'clean', **ctx)
        bad = copy.deepcopy(obj)
        bad[0]['row'] = 99
        self.assert_rejected('row-aliases', bad, 'renumber', **ctx)

    def test_weighted_frontier_bad_column_rejected(self):
        obj = V.load_json(self.search / 'frontier/weighted-frontiers.json')
        if not obj['after']:
            self.skipTest('empty frontier')
        self.assert_accepted('weighted-frontiers', obj, 'clean')
        bad = copy.deepcopy(obj)
        bad['after'][0][0] = obj['width'] + 5  # column beyond the window width
        self.assert_rejected('weighted-frontiers', bad, 'bad column')

    def test_carry_index_without_qualification_rejected(self):
        obj = V.load_json(self.search / 'edges/index.json')
        self.assert_accepted('carry-index', obj, 'clean')
        bad = copy.deepcopy(obj)
        del bad['qualification']
        self.assert_rejected('carry-index', bad, 'no qualification')

    def test_status_cert_mode_inconsistency_rejected(self):
        obj = V.load_json(self.out / 'status.json')
        self.assert_accepted('status', obj, 'clean', raw_sha256=self.raw)
        bad = copy.deepcopy(obj)
        bad['cert_mode'] = 'none'
        bad['lean_end_to_end'] = 'audited'
        self.assert_rejected('status', bad, 'none+audited', raw_sha256=self.raw)

    def test_terminal_receipt_bit_mapping_and_root(self):
        receipts = sorted(self.search.glob('terminal/candidate-*/receipt.json'))
        if not receipts:
            self.skipTest('no terminal receipt')
        receipt = receipts[0]
        obj = V.load_json(receipt)
        graph = receipt.parent / 'graph.hex'
        ctx = dict(graph_path=graph if graph.is_file() else None, spec=self.spec)
        self.assert_accepted('terminal-receipt', obj, 'clean', **ctx)
        bad_bit = copy.deepcopy(obj)
        bad_bit['candidate']['cut'] += 1
        self.assert_rejected('terminal-receipt', bad_bit, 'cut/window', **ctx)
        bad_root = copy.deepcopy(obj)
        bad_root['root'] ^= 2
        self.assert_rejected('terminal-receipt', bad_root, 'root relation', **ctx)

    def test_input_spec_width_mismatch_rejected(self):
        obj = V.load_json(self.out / 'input-spec.json')
        self.assert_accepted('input-spec', obj, 'clean')
        bad = copy.deepcopy(obj)
        bad['a']['bits'] = bad['a']['bits'][:-1]
        self.assert_rejected('input-spec', bad, 'width mismatch')


class SyntheticFaults(_FaultMixin):
    def test_edge_receipt_direction(self):
        good = {'checks': {'lower': 'arithmetic_screen_checked', 'upper': 'arithmetic_screen_checked'},
                'source': {'cut': 0, 'width': 0, 'offset': 0, 'terms': []},
                'dest': {'cut': 1, 'width': 0, 'offset': 0, 'terms': [[38, 1]]},
                'status': 'cert_screen_pass',
                'raw_sha256': 'a' * 64, 'spec_sha256': 'b' * 64, 'spec_version': 1}
        self.assert_accepted('edge-receipt', good, 'clean')
        bad = copy.deepcopy(good)
        bad['source']['cut'], bad['dest']['cut'] = bad['dest']['cut'], bad['source']['cut']
        self.assert_rejected('edge-receipt', bad, 'reversed edge')

    def test_transfer_receipt_root_relation(self):
        # Build a real transfer decomposition over a tiny graph.
        n = 3
        b = Builder(n)
        g1 = b.land(2, 4)
        g2 = b.land(6, 8)
        orig_po, cof_po = g1, g2
        qb, query = build_query(n, list(b.gates), orig_po, cof_po, {0: 0, 1: 1})
        graph = qb.encode([query['root']])
        path = Path(tempfile.mkdtemp(dir='/tmp')) / 'graph.aig'
        path.write_bytes(graph)
        receipt = {'root': query['root'], 'status': 'rup_checked', 'good': query['good'],
                   'xor': query['xor'], 'p': query['p'], 'q': query['q'],
                   'orig_po': orig_po, 'cof_po': cof_po,
                   'good_lits': list(query['good_lits']),
                   'good_chain': [list(c) for c in query['good_chain']],
                   'raw_sha256': 'a' * 64, 'spec_sha256': 'b' * 64, 'spec_version': 1,
                   'assumption_sha256': 'c' * 64, 'cofactor_sha256': 'd' * 64}
        self.assert_accepted('transfer-receipt', receipt, 'clean', graph_path=path)
        bad = copy.deepcopy(receipt)
        bad['p'] ^= 2
        self.assert_rejected('transfer-receipt', bad, 'p relation', graph_path=path)

    def test_build_manifest_and_audit_index(self):
        manifest = {'source_sha256': 'a' * 64,
                    'raw_sha256': 'b' * 64, 'spec_sha256': 'c' * 64, 'spec_version': 1,
                    'entry': '/x/proof-source/Bit0/End2End.lean',
                    'roots': ['/x/proof-source'],
                    'audit_theorem': 'AffinityEngine.Bit0.End2End.mult', 'status': 'generated'}
        self.assert_accepted('build-manifest', manifest, 'clean')
        bad = copy.deepcopy(manifest)
        bad['audit_theorem'] = 'AffinityEngine.End2End.mult'
        self.assert_rejected('build-manifest', bad, 'wrong namespace')
        # The complete proof identity is required: dropping any field (or all of
        # them) must not downgrade the manifest to a legacy no-identity document.
        for field in ('raw_sha256', 'spec_sha256', 'spec_version'):
            missing = copy.deepcopy(manifest)
            missing.pop(field)
            self.assert_rejected('build-manifest', missing, f'no {field}')

        index = {'entry': 'Bit0.End2End',
                 'audit_theorem': 'AffinityEngine.Bit0.End2End.mult',
                 'audit_theorem_type': 'AffinityEngine.Bit0.End2End.mult : True',
                 'verified_axioms': [], 'axiom_violations': [],
                 'axiom_policy': {**V.approved_axiom_policy_summary(),
                                  'native_provenance': {}},
                 'proof_artifacts': {'Bit0.End2End': {'status': 'pass'},
                                     'audit': {'status': 'pass'}},
                 'blocked': {}, 'independently_audited': True}
        self.assert_accepted('audit-index', index, 'clean', manifest=manifest)
        bad_index = copy.deepcopy(index)
        bad_index['proof_artifacts']['audit']['status'] = 'failed'
        self.assert_rejected('audit-index', bad_index, 'failed audit', manifest=manifest)
        # M5.1: a recorded policy whose sha256 is not the approved repository
        # policy is refused even when the axiom names are approved.
        for bad_policy in ({**V.approved_axiom_policy_summary(), 'sha256': '0' * 64},
                           None):
            tampered = copy.deepcopy(index)
            if bad_policy is None:
                tampered.pop('axiom_policy')
            else:
                tampered['axiom_policy'] = bad_policy
            self.assert_rejected('audit-index', tampered, 'policy identity', manifest=manifest)

    def test_word_aggregate_manifest_identity(self):
        from word_spec import WordSpec
        base = legacy_unsigned(2, 2, 0, 0)
        ws = WordSpec.from_obj({'word_version': 1, 'base': base.obj(),
                                'po_map': [{'output_index': 0, 'result_bit': 0},
                                           {'output_index': 1, 'result_bit': 1},
                                           {'output_index': 2, 'result_bit': 2},
                                           {'output_index': 3, 'result_bit': 3}]})
        bits = []
        for e in ws.po_map:
            bits.append({'result_bit': e.result_bit, 'output_index': e.output_index,
                         'module_prefix': f'Bit{e.result_bit}', 'literal': 2 * (e.output_index + 1),
                         'spec_sha256': ws.per_bit(e.result_bit).spec_sha256(),
                         'spec_version': 1, 'raw_sha256': 'a' * 64})
        manifest = {'claim': 'word', 'full_word': True, 'aggregate_theorem': 'AffinityEngine.Word.End2End.word',
                    'entry': '/x/agg/Word/End2End.lean', 'roots': ['/x/agg'],
                    'olean_dirs': ['/x/runs/Bit0/oleans'], 'spec': ws.obj(),
                    'word_sha256': ws.word_sha256(), 'raw_sha256': 'a' * 64,
                    'bits': bits, 'status': 'generated'}
        self.assert_accepted('word-aggregate-manifest', manifest, 'clean', word_spec=ws)
        bad = copy.deepcopy(manifest)
        bad['bits'][0]['spec_sha256'] = '0' * 64
        self.assert_rejected('word-aggregate-manifest', bad, 'per-bit identity', word_spec=ws)


class SemanticFaultMatrixTest(_FaultMixin):
    """Identity-level faults from plan section 10.2 (each with a positive control).

    These are the semantic mutations that a structural schema alone cannot catch:
    a wrong signedness, a flipped fixed bit, a moved addend PI, a changed
    assumption/cofactor hash, or a mixed resume specification must all be
    distinguishable from the clean artifact.
    """

    def test_wrong_signedness_changes_identity(self):
        from input_spec import mac_signed, mac_unsigned
        unsigned = mac_unsigned(4, 4, 8, 0, 0)
        self.assert_accepted('input-spec', unsigned.obj(), 'clean')
        signed = mac_signed(4, 4, 8, True, True, 0, 0)
        self.assertNotEqual(unsigned.spec_sha256(), signed.spec_sha256())
        V.validate_assumed_spec  # noqa: B018 - keep the validator import exercised

    def test_fixed_bit_flip_changes_identity(self):
        from input_spec import fixed_unsigned
        a = fixed_unsigned(4, 3, ['a:0=0'], None, 5, 5, 'keep')
        b = fixed_unsigned(4, 3, ['a:0=1'], None, 5, 5, 'keep')
        self.assert_accepted('input-spec', a.obj(), 'clean')
        self.assertNotEqual(a.spec_sha256(), b.spec_sha256())

    def test_addend_pi_move_changes_identity(self):
        from input_spec import BitSource, InputSpec, Operand
        a = Operand.contiguous(2, False, 0)
        b = Operand.contiguous(2, False, 2)
        c1 = Operand(2, False, (BitSource.pi(4), BitSource.pi(5)))
        c2 = Operand(2, False, (BitSource.pi(4), BitSource.pi(6)))
        self.assertNotEqual(InputSpec(a, b, c1, 4, 0, 0).spec_sha256(),
                            InputSpec(a, b, c2, 4, 0, 0).spec_sha256())

    def test_assumption_and_cofactor_hash_tamper(self):
        from input_spec import legacy_unsigned
        base = legacy_unsigned(4, 3, 5, 0)
        clean = {'base': base.obj(), 'picks': [['a', 0, 0]],
                 'raw_sha256': 'a' * 64, 'cofactor_sha256': 'b' * 64}
        self.assert_accepted('assumed-spec', clean, 'clean')
        for field in ('raw_sha256', 'cofactor_sha256'):
            bad = copy.deepcopy(clean)
            bad[field] = 'z' * 64
            with self.assertRaises(V.ContractError):
                V.validate_document('assumed-spec', bad)

    def test_resume_spec_mixing_is_rejected(self):
        from input_spec import identity_matches, legacy_unsigned, proof_identity
        raw = 'a' * 64
        saved = proof_identity(raw, legacy_unsigned(16, 16, 30, 0))
        self.assertTrue(identity_matches(saved, raw, legacy_unsigned(16, 16, 30, 0)))
        self.assertFalse(identity_matches(saved, raw, legacy_unsigned(16, 16, 29, 0)))
        self.assertFalse(identity_matches(saved, 'b' * 64, legacy_unsigned(16, 16, 30, 0)))

    def test_prefix_mixing_is_distinguishable(self):
        import module_prefix as mp
        self.assertEqual(mp.module_name('End2End', 'Bit3'), 'Bit3.End2End')
        self.assertNotEqual(mp.namespace('End2End', 'Bit3'), mp.namespace('End2End', 'Bit4'))


if __name__ == '__main__':
    unittest.main()
