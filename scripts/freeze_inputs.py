#!/usr/bin/env python3
"""Recompute and record the P0 frozen inputs for M5.

M5 P0 must fix the Python code SHA, the catalog, the corpus CSVs, the referenced
AIGs and specs, the toolchain and the runner versions, and re-verify the 27
hashes M4 froze in ``docs/M4-F2-freeze.md`` section 2.  This script recomputes
every one of them from the working tree and writes a single machine-readable
record, ``tests/frozen_inputs.json``.  It never rewrites a frozen artifact.

    python3 scripts/freeze_inputs.py [--out tests/frozen_inputs.json]
                                     [--check]

``--check`` exits non-zero when the recomputed F2 hashes disagree with the
freeze record, so it can be used as a gate.

Uncertainty is recorded rather than hidden: a hash that cannot be recomputed is
written as ``null`` with an ``error`` string, and a value that differs from the
M4 freeze record is kept as the *actual* value with the expected one alongside.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SEARCH = REPO / 'search'
FREEZE_DOC = REPO / 'docs' / 'M4-F2-freeze.md'
CATALOG = REPO / 'tests' / 'regression_cases.json'

# Positive/negative example mapping for the 16 contract file types.  Producers
# and consumers come from schemas/contract-v1.json; the validator entry names the
# semantic checker and the test ids name where an accepted and a rejected example
# live (F2 binding tests and the differential fault corpus).
EXAMPLES = {
    'input-spec': {
        'validator': 'tests/schema/validator.py:validate_input_spec',
        'positive': ['tests/test_input_spec.py', 'tests/test_spec_identity.py'],
        'negative': ['tests/differential/test_contract_faults.py::SemanticFaultMatrixTest::test_wrong_signedness_changes_identity',
                     'tests/differential/test_contract_faults.py::SemanticFaultMatrixTest::test_fixed_bit_flip_changes_identity',
                     'tests/differential/test_contract_faults.py::SemanticFaultMatrixTest::test_addend_pi_move_changes_identity']},
    'word-spec': {
        'validator': 'tests/schema/validator.py:validate_word_spec',
        'positive': ['tests/schema/test_f2_bindings.py::WordMappingTest::test_report_accepts_bijection'],
        'negative': ['tests/schema/test_f2_bindings.py::WordMappingTest::test_unknown_word_version']},
    'assumed-spec': {
        'validator': 'tests/schema/validator.py:validate_assumed_spec',
        'positive': ['tests/test_signed_assumed_mac.py'],
        'negative': ['tests/schema/test_f2_bindings.py::AssumedSpecOrderTest::test_out_of_order_picks_rejected']},
    'frontier-summary': {
        'validator': 'tests/schema/validator.py:validate_frontier_summary',
        'positive': ['tests/schema/test_artifacts.py::test_unsigned_search_artifacts'],
        'negative': ['tests/differential/test_contract_faults.py::SearchArtifactFaults::test_frontier_summary_identity_tamper',
                     'tests/schema/test_f2_bindings.py::FrontierLegacyBindingTest::test_legacy_unknown_spec_version_is_rejected']},
    'weighted-frontiers': {
        'validator': 'tests/schema/validator.py:validate_weighted_frontiers',
        'positive': ['tests/schema/test_artifacts.py'],
        'negative': ['tests/differential/test_contract_faults.py::SearchArtifactFaults::test_weighted_frontier_bad_column_rejected']},
    'row-aliases': {
        'validator': 'tests/schema/validator.py:validate_row_aliases',
        'positive': ['tests/schema/test_f2_bindings.py::RowAliasesGeometryTest::test_low_bit_one_row_sparse_subset_is_accepted',
                     'tests/schema/test_f2_bindings.py::RowAliasesGeometryTest::test_literal_reference_sign_is_accepted'],
        'negative': ['tests/schema/test_f2_bindings.py::RowAliasesGeometryTest::test_empty_row_set_with_required_rows_is_rejected',
                     'tests/schema/test_f2_bindings.py::RowAliasesGeometryTest::test_out_of_geometry_row_is_rejected_for_every_model',
                     'tests/differential/test_contract_faults.py::SearchArtifactFaults::test_row_aliases_renumbering_rejected']},
    'carry-index': {
        'validator': 'tests/schema/validator.py:validate_carry_index',
        'positive': ['tests/schema/test_artifacts.py::test_unsigned_search_artifacts'],
        'negative': ['tests/differential/test_contract_faults.py::SearchArtifactFaults::test_carry_index_without_qualification_rejected']},
    'candidate-roster': {
        'validator': 'tests/schema/validator.py:validate_candidate_roster',
        'positive': ['tests/schema/test_artifacts.py::test_unsigned_search_artifacts'],
        'negative': ['tests/schema/test_artifacts.py']},
    'edge-receipt': {
        'validator': 'tests/schema/validator.py:validate_edge_receipt',
        'positive': ['tests/schema/test_artifacts.py::test_unsigned_search_artifacts'],
        'negative': ['tests/differential/test_contract_faults.py::SyntheticFaults::test_edge_receipt_direction']},
    'terminal-receipt': {
        'validator': 'tests/schema/validator.py:validate_terminal_receipt',
        'positive': ['tests/schema/test_artifacts.py::test_terminal_receipt_reconstructs_root_relation'],
        'negative': ['tests/differential/test_contract_faults.py::SearchArtifactFaults::test_terminal_receipt_bit_mapping_and_root']},
    'transfer-receipt': {
        'validator': 'tests/schema/validator.py:validate_transfer_receipt',
        'positive': ['tests/schema/test_f2_bindings.py::TransferBindingTest::test_consistent_transfer_is_accepted',
                     'tests/schema/test_f2_bindings.py::TransferGoodChainTest::test_producer_reversed_chain_is_accepted'],
        'negative': ['tests/schema/test_f2_bindings.py::TransferBindingTest::test_assumption_hash_tamper_rejected',
                     'tests/schema/test_f2_bindings.py::TransferGoodChainTest::test_forged_chain_is_rejected',
                     'tests/differential/test_contract_faults.py::SyntheticFaults::test_transfer_receipt_root_relation']},
    'build-manifest': {
        'validator': 'tests/schema/validator.py:validate_build_manifest',
        'positive': ['tests/schema/test_f2_bindings.py::ManifestBindingTest::test_consistent_manifest_is_accepted'],
        'negative': ['tests/schema/test_f2_bindings.py::ManifestBindingTest::test_spec_hash_is_recomputed',
                     'tests/schema/test_f2_bindings.py::ManifestIdentityRequiredTest::test_identity_cannot_be_deleted_field_by_field_or_wholly',
                     'tests/differential/test_contract_faults.py::SyntheticFaults::test_build_manifest_and_audit_index']},
    'audit-index': {
        'validator': 'tests/schema/validator.py:validate_audit_index',
        'positive': ['tests/schema/test_f2_bindings.py::AuditIndexBindingTest::test_consistent_index_is_accepted'],
        'negative': ['tests/schema/test_f2_bindings.py::AuditIndexBindingTest::test_unapproved_axiom_is_rejected',
                     'tests/schema/test_f2_bindings.py::AuditIndexBindingTest::test_replaced_policy_sha256_is_rejected',
                     'tests/schema/test_f2_bindings.py::LeanAxiomPolicyTest::test_hand_written_axiom_fails_the_audit']},
    'word-report': {
        'validator': 'tests/schema/validator.py:validate_word_report',
        'positive': ['tests/schema/test_f2_bindings.py::WordMappingTest::test_report_accepts_bijection'],
        'negative': ['tests/schema/test_f2_bindings.py::WordMappingTest::test_duplicate_bit_rejected']},
    'word-aggregate-manifest': {
        'validator': 'tests/schema/validator.py:validate_word_aggregate_manifest',
        'positive': ['tests/schema/test_f2_bindings.py::WordMappingTest::test_aggregate_accepts_consistent'],
        'negative': ['tests/schema/test_f2_bindings.py::WordMappingTest::test_aggregate_output_index_and_theorem_rejected',
                     'tests/schema/test_f2_bindings.py::WordMappingTest::test_aggregate_per_bit_identity_is_required']},
    'status': {
        'validator': 'tests/schema/validator.py:validate_status',
        'positive': ['tests/schema/test_f2_bindings.py::StatusBindingTest::test_consistent_status_is_accepted'],
        'negative': ['tests/schema/test_f2_bindings.py::StatusBindingTest::test_incomplete_identity_is_rejected',
                     'tests/schema/test_f2_bindings.py::StatusBindingTest::test_unknown_spec_version_is_rejected',
                     'tests/differential/test_contract_faults.py::SearchArtifactFaults::test_status_cert_mode_inconsistency_rejected']},
}

RUNNER_SCRIPTS = [
    'search/run_with_lean.py', 'search/run_word.py', 'search/run_search.py',
    'search/prepare_lean.py', 'search/prepare_lean_assumed.py',
    'search/lean_build_graph.py', 'search/emit_word_aggregate.py',
    'search/input_spec.py', 'search/word_spec.py', 'search/assumed_spec.py',
    'tests/regression.py', 'tests/schema/validator.py', 'scripts/freeze_inputs.py',
]


def sha256_file(path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError as exc:
        return {'error': f'{type(exc).__name__}: {exc}'}


def parse_freeze_hashes(doc_path=FREEZE_DOC):
    """Extract (token, expected_sha256) from the F2 freeze markdown tables.

    A row may carry extra prose after the file-name backticks (for example
    ``axiom-policy.json（新增，非 JSON Schema）``), so the file token is the first
    backticked token that is not itself a 64-hex digest and the digest is the
    first backticked 64-hex token on the line.
    """
    out = []
    text = Path(doc_path).read_text()
    for line in text.splitlines():
        if not line.startswith('|'):
            continue
        tokens = re.findall(r'`([^`]+)`', line)
        digest = next((t for t in tokens if re.fullmatch(r'[0-9a-f]{64}', t)), None)
        name = next((t for t in tokens if not re.fullmatch(r'[0-9a-f]{64}', t)), None)
        if digest and name:
            out.append((name, digest))
    return out


def freeze_path(token):
    return Path(token) if '/' in token else Path('schemas') / token


def f2_hashes():
    entries = []
    for token, expected in parse_freeze_hashes():
        path = freeze_path(token)
        actual = sha256_file(REPO / path)
        entries.append({'token': token, 'path': str(path), 'expected': expected,
                        'actual': actual, 'match': actual == expected})
    return entries


def contract_record():
    contract = json.loads((REPO / 'schemas' / 'contract-v1.json').read_text())
    file_types = []
    for ft in contract['file_types']:
        ft = dict(ft)
        ft['examples'] = EXAMPLES.get(ft['id'], {})
        ft['schema_sha256'] = sha256_file(REPO / 'schemas' / ft['schema'])
        file_types.append(ft)
    return {'contract_version': contract['contract_version'],
            'contract_sha256': sha256_file(REPO / 'schemas' / 'contract-v1.json'),
            'file_type_count': len(file_types), 'file_types': file_types}


def catalog_record():
    catalog = json.loads(CATALOG.read_text())
    sys.path.insert(0, str(REPO / 'tests'))
    import regression  # noqa: E402  (import after REPO is known)

    cases = regression.all_cases()
    aigs, specs = {}, {}
    for cid, case in sorted(cases.items()):
        if case.get('aig'):
            path = REPO / case['aig']
            aigs.setdefault(case['aig'], sha256_file(path))
        for field in ('input_spec', 'word_spec'):
            if case.get(field):
                specs.setdefault(case[field], sha256_file(REPO / case[field]))
    csvs = {str(p.relative_to(REPO)): sha256_file(p)
            for p in sorted((REPO / 'examples').glob('*/outputs.csv'))}
    return {'catalog_path': str(CATALOG.relative_to(REPO)),
            'catalog_sha256': sha256_file(CATALOG),
            'case_count': len(cases),
            'baseline_sha256': {
                'tests/baseline.json': sha256_file(REPO / 'tests' / 'baseline.json'),
                'tests/baseline_summary.json': sha256_file(REPO / 'tests' / 'baseline_summary.json')},
            'csvs': csvs, 'aigs': aigs, 'specs': specs}


def schemas_record():
    return {str(p.relative_to(REPO)): sha256_file(p)
            for p in sorted((REPO / 'schemas').glob('*.json'))}


def toolchain_record():
    def first_line(cmd):
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            return None
        text = (proc.stdout or '') + (proc.stderr or '')
        for line in text.splitlines():
            if line.strip():
                return line.strip()
        return None
    versions = {'python': sys.version.split()[0]}
    lean = os.environ.get('LEAN') or shutil.which('lean')
    if lean:
        versions['lean'] = {'path': lean, 'version': first_line([lean, '--version'])}
    cadical = os.environ.get('CADICAL') or shutil.which('cadical')
    if cadical:
        versions['cadical'] = {'path': cadical, 'version': first_line([cadical, '--version'])}
    foundation = REPO / 'lean-foundation' / 'OriginalAIG.olean'
    lake = Path(os.environ['PAC_SAT_LEAN_DIR']) if os.environ.get('PAC_SAT_LEAN_DIR') else REPO / 'toolchain'
    versions['foundation_built'] = foundation.is_file()
    versions['pacsat_built'] = (lake / '.lake' / 'build' / 'lib' / 'lean' / 'PacSat.olean').is_file()
    return versions


def source_record():
    try:
        proc = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=str(REPO),
                              capture_output=True, text=True, timeout=20)
        sha = proc.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        sha = None
    return {'source_sha': sha,
            'branch': subprocess.run(['git', 'rev-parse', '--abbrev-ref', 'HEAD'], cwd=str(REPO),
                                     capture_output=True, text=True).stdout.strip() or None}


def runners_record():
    return {name: sha256_file(REPO / name) for name in RUNNER_SCRIPTS}


def build_document():
    f2 = f2_hashes()
    return {
        'version': 1,
        'generated_by': 'scripts/freeze_inputs.py',
        'source': source_record(),
        'f2_hashes': f2,
        'f2_summary': {'count': len(f2), 'matching': sum(1 for e in f2 if e['match']),
                       'mismatched': [e['token'] for e in f2 if not e['match']]},
        'contract': contract_record(),
        'catalog': catalog_record(),
        'schemas': schemas_record(),
        'toolchain': toolchain_record(),
        'runners': runners_record(),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--out', type=Path, default=REPO / 'tests' / 'frozen_inputs.json')
    p.add_argument('--check', action='store_true',
                   help='exit non-zero when an F2 freeze hash differs from the record')
    a = p.parse_args()
    doc = build_document()
    a.out.write_text(json.dumps(doc, indent=2, sort_keys=True) + '\n')
    summary = doc['f2_summary']
    print(f"[freeze] wrote {a.out}")
    print(f"[freeze] F2 hashes {summary['matching']}/{summary['count']} match "
          f"the M4 freeze record")
    if summary['mismatched']:
        print('[freeze] mismatched: ' + ', '.join(summary['mismatched']))
    if a.check and summary['mismatched']:
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
