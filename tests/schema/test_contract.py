"""F2 contract: schemas, loaders, golden bytes, module naming and identity (M4 P6).

This suite pins the *external* contract of the specification artifacts: the
versioned JSON schemas agree with the real loaders, the frozen legacy canonical
bytes and spec hashes do not move, and the semantic validator rejects documents
the loaders reject (duplicate keys, unknown fields, out-of-order maps) while
accepting the real producer output.
"""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
GOLDEN = HERE / 'golden'
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / 'search'))

import validator as V  # noqa: E402
from input_spec import (InputSpec, legacy_unsigned, mac_unsigned, signed_mult,  # noqa: E402
                        mac_signed, fixed_unsigned, load_input_spec, identity_matches,
                        proof_identity)
from word_spec import load_word_spec, WordSpec  # noqa: E402
from assumed_spec import load_assumed_spec, AssumedSpec  # noqa: E402
import module_prefix as mp  # noqa: E402


class SchemaSetTest(unittest.TestCase):
    def test_every_schema_is_a_draft_2020_12_document(self):
        schemas = sorted(V.SCHEMA_DIR.glob('*.schema.json'))
        self.assertTrue(schemas, 'no schemas found')
        for path in schemas:
            doc = json.loads(path.read_text())
            self.assertEqual(doc.get('$schema'),
                             'https://json-schema.org/draft/2020-12/schema', path.name)
            self.assertTrue(doc.get('$id', '').endswith(path.name),
                            f'{path.name} $id must end with the file name')

    def test_contract_index_is_coherent(self):
        contract = V.load_contract()
        self.assertEqual(contract['contract_version'], 1)
        ids = [ft['id'] for ft in contract['file_types']]
        self.assertEqual(len(ids), len(set(ids)), 'duplicate file type id')
        for ft in contract['file_types']:
            schema = V.SCHEMA_DIR / ft['schema']
            self.assertTrue(schema.is_file(), f'missing schema {ft["schema"]}')
            self.assertTrue(ft.get('producer') and ft.get('consumer'),
                            f'{ft["id"]} needs producer/consumer')
        referenced = {ft['schema'] for ft in contract['file_types']}
        on_disk = {p.name for p in V.SCHEMA_DIR.glob('*.schema.json')}
        self.assertEqual(on_disk - referenced, set(),
                         'schema files not referenced by the contract index')

    def test_spec_versions_are_declared_separately_from_contract_version(self):
        contract = V.load_contract()
        self.assertIn('input_spec', contract['spec_versions'])
        self.assertEqual(contract['spec_versions']['input_spec']['current'], 1)
        self.assertEqual(contract['spec_versions']['word_spec']['current'], 1)
        self.assertIn('compatibility_rules', contract)
        self.assertTrue(any('reinterpret' in rule or 'rejected' in rule
                            for rule in contract['compatibility_rules']))

    def test_unknown_contract_version_is_rejected(self):
        doc = V.load_contract()
        V.check_contract_version(doc, 1)
        with self.assertRaises(V.ContractError):
            V.check_contract_version(dict(doc, contract_version=2), 1)

    def test_boolean_contract_version_is_rejected(self):
        # reaudit8 §4: ``True == 1`` must not let a JSON boolean stand in for the
        # integer contract version.
        doc = V.load_contract()
        with self.assertRaises(V.ContractError):
            V.check_contract_version(dict(doc, contract_version=True), 1)
        with self.assertRaises(V.ContractError):
            V.check_contract_version(dict(doc, contract_version=1.0), 1)


class LoaderContractTest(unittest.TestCase):
    def _write(self, obj, name='spec.json'):
        import tempfile
        d = Path(tempfile.mkdtemp(dir='/tmp'))
        p = d / name
        p.write_text(json.dumps(obj))
        return p

    def test_duplicate_json_keys_are_rejected(self):
        path = self._write({'spec_version': 1})
        path.write_text('{"spec_version":1,"spec_version":1,"semantics":"mod",'
                        '"result_width":2,"result_bit":0,"output_index":0,'
                        '"a":{"width":1,"signed":false,"bits":[{"kind":"pi","index":0}]},'
                        '"b":{"width":1,"signed":false,"bits":[{"kind":"pi","index":1}]}}')
        with self.assertRaises(ValueError):
            load_input_spec(path)

    def test_unknown_field_is_rejected(self):
        obj = legacy_unsigned(1, 1, 0, 0).obj()
        obj['unexpected'] = 1
        with self.assertRaises(ValueError):
            load_input_spec(self._write(obj))

    def test_unknown_version_is_rejected(self):
        obj = legacy_unsigned(1, 1, 0, 0).obj()
        obj['spec_version'] = 2
        path = self._write(obj)
        with self.assertRaises(ValueError):
            load_input_spec(path)
        with self.assertRaises(ValueError):
            InputSpec.from_obj(obj).validate()

    def test_word_spec_requires_canonical_order(self):
        import tempfile
        base = legacy_unsigned(2, 2, 0, 0)
        out_of_order = {'word_version': 1, 'base': base.obj(),
                        'po_map': [{'output_index': 1, 'result_bit': 1},
                                   {'output_index': 0, 'result_bit': 0}]}
        d = Path(tempfile.mkdtemp(dir='/tmp'))
        path = d / 'word.json'
        path.write_text(json.dumps(out_of_order))
        with self.assertRaises(ValueError):
            load_word_spec(path)
        # canonical order is accepted
        ordered = WordSpec.from_obj({'word_version': 1, 'base': base.obj(),
                                     'po_map': [{'output_index': 0, 'result_bit': 0},
                                                {'output_index': 1, 'result_bit': 1}]})
        V.validate_word_spec(ordered.obj())

    def test_word_spec_full_word_rejects_duplicate_bit(self):
        obj = {'word_version': 1, 'base': legacy_unsigned(2, 2, 0, 0).obj(),
               'po_map': [{'output_index': 0, 'result_bit': 0},
                          {'output_index': 1, 'result_bit': 0}]}
        with self.assertRaises(ValueError):
            WordSpec.from_obj(obj).validate()

    def test_assumed_spec_rejects_non_primary_input_pick(self):
        base = legacy_unsigned(4, 3, 5, 0)
        obj = {'base': base.obj(), 'picks': [['a', 0, 0]],
               'raw_sha256': 'a' * 64, 'cofactor_sha256': 'b' * 64}
        # a:0 is a primary input: accepted
        AssumedSpec.from_obj(obj)
        fixed = fixed_unsigned(4, 3, ['a:0=0'], None, 5, 0)
        obj2 = {'base': fixed.obj(), 'picks': [['a', 0, 0]],
                'raw_sha256': 'a' * 64, 'cofactor_sha256': 'b' * 64}
        with self.assertRaises(ValueError):
            AssumedSpec.from_obj(obj2)

    def test_assumed_spec_rejects_contradictory_picks(self):
        base = legacy_unsigned(4, 3, 5, 0)
        obj = {'base': base.obj(), 'picks': [['a', 0, 0], ['a', 0, 1]],
               'raw_sha256': 'a' * 64, 'cofactor_sha256': 'b' * 64}
        with self.assertRaises(ValueError):
            AssumedSpec.from_obj(obj)

    def test_canonical_bytes_are_stable(self):
        spec = legacy_unsigned(8, 5, 11, 2)
        text = spec.canonical_json()
        self.assertEqual(InputSpec.from_json(text).canonical_json(), text)
        self.assertEqual(V.recompute_spec_sha256(spec.obj()), spec.spec_sha256())


class GoldenSpecTest(unittest.TestCase):
    def test_frozen_legacy_bytes_and_hashes(self):
        doc = json.loads((GOLDEN / 'legacy_fixtures.json').read_text())
        adapters = {
            'legacy_unsigned_8x5_b11': lambda: legacy_unsigned(8, 5, 11, 2),
            'legacy_unsigned_1x1_b0': lambda: legacy_unsigned(1, 1, 0, 0),
            'mac_unsigned_4x4_c8_b8': lambda: mac_unsigned(4, 4, 8, 8, 8),
            'signed_mult_4x4_both_b7': lambda: signed_mult(4, 4, True, True, 7, 0),
            'mixed_signed_4x3_b6': lambda: signed_mult(4, 3, True, False, 6, 0),
            'c_only_signed_4x4_c4': lambda: mac_signed(4, 4, 4, False, False, 4, 0, signed_c=True),
            'fixed_unsigned_4x3_a0_b5': lambda: fixed_unsigned(4, 3, ['a:0=0'], None, 5, 5, 'keep'),
        }
        for name, make in adapters.items():
            frozen = doc['fixtures'][name]
            spec = make()
            self.assertEqual(spec.obj(), frozen['spec'], f'{name}: canonical object moved')
            self.assertEqual(spec.spec_sha256(), frozen['spec_sha256'], f'{name}: hash moved')

    def test_fixtures_validate_and_are_distinct(self):
        doc = json.loads((GOLDEN / 'legacy_fixtures.json').read_text())
        hashes = set()
        for name, frozen in doc['fixtures'].items():
            V.validate_input_spec(frozen['spec'], name)
            hashes.add(frozen['spec_sha256'])
        self.assertEqual(len(hashes), len(doc['fixtures']))


class M4CorpusContractTest(unittest.TestCase):
    """M4 P9: the new signed-MAC and signed/fixed-word specs satisfy F2."""

    def test_signed_mac_input_specs_validate(self):
        specs = sorted((REPO / 'examples/signed_mac').glob('spec-*.json'))
        self.assertTrue(specs, 'signed-mac corpus missing; run scripts/make_signed_mac_examples.py')
        for path in specs:
            V.validate_input_spec(json.loads(path.read_text()), path.name)
            spec = InputSpec.from_json(path.read_text())
            self.assertTrue(spec.any_signed(), path.name)

    def test_signed_word_specs_validate(self):
        specs = sorted((REPO / 'examples/word').glob('word-s-*.spec.json'))
        self.assertTrue(specs, 'signed word specs missing')
        seen_word = seen_conj = False
        for path in specs:
            ws = V.validate_word_spec(json.loads(path.read_text()), path.name)
            self.assertTrue(ws.base.any_signed(), path.name)
            seen_word |= ws.claim() == 'word'
            seen_conj |= ws.claim() == 'conjunction'
        self.assertTrue(seen_word and seen_conj, 'expected both full and partial signed words')


class ModuleNamingTest(unittest.TestCase):
    def test_empty_prefix_reproduces_legacy_names(self):
        self.assertEqual(mp.module_name('End2End'), 'End2End')
        self.assertEqual(mp.namespace('End2End'), 'AffinityEngine.End2End')

    def test_prefixed_names(self):
        self.assertEqual(mp.module_name('End2End', 'Bit3'), 'Bit3.End2End')
        self.assertEqual(mp.namespace('End2End', 'Bit3'), 'AffinityEngine.Bit3.End2End')


class IdentitySemanticsTest(unittest.TestCase):
    def test_status_semantics_accepts_a_consistent_record(self):
        spec = legacy_unsigned(1, 1, 0, 0)
        raw = 'f' * 64
        status = {'external_terminal': 'screened', 'cert_mode': 'lrat',
                  'lean_end_to_end': 'audited', 'audit_theorem': 'AffinityEngine.End2End.mult',
                  'lean_audit': '/tmp/audit/index.json',
                  'sha256': raw, 'raw_sha256': raw,
                  'spec': spec.obj(), 'spec_sha256': spec.spec_sha256(), 'spec_version': 1}
        V.validate_status(status, raw_sha256=raw, label='consistent')

    def test_status_rejects_none_cert_with_audit(self):
        status = {'external_terminal': 'screened', 'cert_mode': 'none',
                  'lean_end_to_end': 'audited'}
        with self.assertRaises(V.ContractError):
            V.validate_status(status)

    def test_status_rejects_mismatched_spec_hash(self):
        spec = legacy_unsigned(1, 1, 0, 0)
        status = {'external_terminal': 'screened', 'cert_mode': 'lrat',
                  'lean_end_to_end': 'failed', 'spec': spec.obj(),
                  'spec_sha256': '0' * 64, 'spec_version': 1}
        with self.assertRaises(V.ContractError):
            V.validate_status(status)

    def test_legacy_identity_without_spec_is_accepted_once_raw_matches(self):
        spec = legacy_unsigned(16, 16, 30, 0)
        legacy = {'original_sha256': 'a' * 64, 'input_widths': [16, 16],
                  'product_bit': 30, 'output_index': 0}
        self.assertTrue(identity_matches(legacy, 'a' * 64, spec))
        self.assertFalse(identity_matches(legacy, 'b' * 64, spec))


if __name__ == '__main__':
    unittest.main()
