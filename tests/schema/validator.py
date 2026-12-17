#!/usr/bin/env python3
"""F2 semantic validator for AffinityEngine artifacts.

The JSON schemas in ``schemas/`` constrain the *structure* of every produced or
consumed document.  This module adds the *semantic* checks a schema cannot make:

* cross-file identity (raw/spec/version agreement, assumption/cofactor binding),
* recomputation of ``spec_sha256`` / ``word_sha256`` / ``assumption_sha256``,
* row geometry and bit mapping (terminal ``cut + window == bit + 1``, row
  numbering, weighted-token columns and literal parity),
* file hashes (the raw AIG bytes actually hashed into the identity),
* theorem targets (the audit theorem belongs to the manifest entry module),
* receipt root relations reconstructed from the encoded local graph
  (``root == (src xor dst)`` for a terminal split; the scenario-B transfer
  decomposition).

Everything is import-safe: the caller supplies a repository root on ``sys.path``
(``PYTHONPATH=search:.``) and the loaders under ``search/`` define the accepted /
rejected behaviour the golden tests pin.
"""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SCHEMA_DIR = REPO / 'schemas'
CONTRACT_PATH = SCHEMA_DIR / 'contract-v1.json'

try:
    import jsonschema
    from referencing import Registry
    from referencing.jsonschema import DRAFT202012
    _HAVE_JSONSCHEMA = True
except Exception:  # pragma: no cover - exercised only without the dependency
    _HAVE_JSONSCHEMA = False


class ContractError(AssertionError):
    """Raised when a document or artifact violates the F2 contract."""


def check(condition, message=''):
    if not condition:
        raise ContractError(message)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    return sha256_bytes(Path(path).read_bytes())


def load_json(path):
    return json.loads(Path(path).read_text())


def check_contract_version(doc, expected=1):
    version = doc.get('contract_version')
    check(version == expected,
          f'unsupported contract_version {version!r}; expected {expected}')
    return doc


def load_contract():
    return check_contract_version(load_json(CONTRACT_PATH))


def _file_types(contract=None):
    contract = contract or load_contract()
    return {entry['id']: entry for entry in contract['file_types']}


def schema_for(file_type_id, contract=None):
    ft = _file_types(contract).get(file_type_id)
    check(ft is not None, f'unknown file type {file_type_id!r}')
    return SCHEMA_DIR / ft['schema']


def _schema_documents():
    docs = {}
    for path in sorted(SCHEMA_DIR.glob('*.schema.json')):
        doc = load_json(path)
        docs[doc['$id']] = doc
    return docs


def _registry():
    resources = {uri: DRAFT202012.create_resource(doc)
                 for uri, doc in _schema_documents().items()}
    return Registry().with_resources(resources.items())


def validate_structure(file_type_id, obj, label=''):
    """Validate ``obj`` against the registered JSON schema for ``file_type_id``."""
    if not _HAVE_JSONSCHEMA:
        return  # schema validation is available in the test environment
    schema = load_json(schema_for(file_type_id))
    validator = jsonschema.Draft202012Validator(schema, registry=_registry())
    errors = sorted(validator.iter_errors(obj), key=lambda e: list(e.path))
    if errors:
        first = errors[0]
        where = '/'.join(str(p) for p in first.path) or '<root>'
        raise ContractError(f'{label or file_type_id}: schema violation at {where}: {first.message}')


# --------------------------------------------------------------------------
# canonical / identity helpers
# --------------------------------------------------------------------------

def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'))


def recompute_spec_sha256(spec_obj):
    return sha256_bytes(canonical(spec_obj).encode())


# --------------------------------------------------------------------------
# per-file-type semantic validators
# --------------------------------------------------------------------------

def validate_input_spec(obj, label='input-spec'):
    validate_structure('input-spec', obj, label)
    from input_spec import InputSpec
    spec = InputSpec.from_obj(obj).validate()
    check(canonical(spec.obj()) == canonical(obj),
          f'{label}: object is not in canonical InputSpec shape')
    check(len(spec.a.bits) == spec.a.width and len(spec.b.bits) == spec.b.width,
          f'{label}: operand width does not match its bit list')
    if spec.c is not None:
        check(len(spec.c.bits) == spec.c.width, f'{label}: addend width/bit list mismatch')
    return spec


def validate_word_spec(obj, label='word-spec'):
    validate_structure('word-spec', obj, label)
    from word_spec import WordSpec
    raw_bits = [e['result_bit'] for e in obj['po_map']]
    check(raw_bits == sorted(raw_bits),
          f'{label}: po_map is not ordered by result_bit (strict loader would reject)')
    ws = WordSpec.from_obj(obj).validate()
    check(raw_bits == [e.result_bit for e in ws.po_map], f'{label}: po_map reorder changed bits')
    return ws


def validate_assumed_spec(obj, label='assumed-spec'):
    validate_structure('assumed-spec', obj, label)
    from assumed_spec import AssumedSpec, forced_pi_values
    aspec = AssumedSpec.from_obj(obj)
    forced_pi_values(aspec.base, aspec.picks)  # rejects a non-PI or contradictory pick
    check(list(aspec.picks) == sorted(aspec.picks), f'{label}: picks not in canonical order')
    return aspec


def validate_identity(obj, *, raw_sha256=None, spec=None, label='identity'):
    """Confirm the identity triple carried by ``obj`` against the requested spec."""
    if spec is not None:
        if obj.get('spec_sha256') is not None:
            check(obj['spec_sha256'] == spec.spec_sha256(),
                  f'{label}: spec_sha256 does not match the requested specification')
        if obj.get('spec_version') is not None:
            check(int(obj['spec_version']) == spec.spec_version,
                  f'{label}: spec_version does not match the requested specification')
    if raw_sha256 is not None:
        for field in ('raw_sha256', 'sha256', 'original_sha256'):
            value = obj.get(field)
            if value is not None:
                check(value == raw_sha256,
                      f'{label}: {field} does not match the raw AIG bytes')


def validate_status(obj, *, raw_sha256=None, spec=None, label='status'):
    validate_structure('status', obj, label)
    if obj.get('spec') is not None:
        embedded = validate_input_spec(obj['spec'], f'{label}.spec')
        if spec is None:
            spec = embedded
    validate_identity(obj, raw_sha256=raw_sha256, spec=spec, label=label)
    cert = obj.get('cert_mode')
    lean = obj.get('lean_end_to_end')
    if lean == 'audited':
        check(cert == 'lrat', f'{label}: lean_end_to_end=audited requires cert_mode=lrat')
        check(bool(obj.get('audit_theorem')), f'{label}: audited status needs audit_theorem')
        check(bool(obj.get('lean_audit')), f'{label}: audited status needs lean_audit')
    if cert == 'none':
        check(lean in ('skipped_no_cert', 'not_run'),
              f'{label}: cert_mode=none cannot claim a Lean audit ({lean!r})')
    return obj


def validate_frontier_summary(obj, *, raw_sha256=None, label='frontier-summary'):
    validate_structure('frontier-summary', obj, label)
    spec = None
    if obj.get('spec') is not None:
        spec = validate_input_spec(obj['spec'], f'{label}.spec')
        widths = [spec.a.width, spec.b.width]
        if obj.get('input_widths') is not None:
            check(obj['input_widths'] == widths, f'{label}: input_widths disagree with spec')
        if obj.get('product_bit') is not None:
            check(obj['product_bit'] == spec.result_bit, f'{label}: product_bit disagrees')
        if obj.get('output_index') is not None:
            check(obj['output_index'] == spec.output_index, f'{label}: output_index disagrees')
        expected_c = spec.c.width if spec.c is not None else None
        if obj.get('c_width') is not None or expected_c is not None:
            check(obj.get('c_width') == expected_c, f'{label}: c_width disagrees with spec')
        validate_identity(obj, raw_sha256=raw_sha256, spec=spec, label=label)
    else:
        # legacy unsigned summary: flat fields only, no embedded spec (legacy profile)
        check('input_widths' in obj, f'{label}: legacy summary needs input_widths')
    if raw_sha256 is not None:
        validate_identity(obj, raw_sha256=raw_sha256, label=label)
    return spec


def validate_weighted_frontiers(obj, label='weighted-frontiers'):
    validate_structure('weighted-frontiers', obj, label)
    width = obj['width']
    for group in ('before', 'after'):
        for col, lit, mult in obj[group]:
            check(0 <= col < width, f'{label}: {group} column {col} outside width {width}')
            check(lit >= 0, f'{label}: {group} literal {lit} is negative')
    return obj


def validate_row_aliases(obj, *, augmented_aig=None, label='row-aliases'):
    validate_structure('row-aliases', obj, label)
    check([e['row'] for e in obj] == list(range(len(obj))),
          f'{label}: rows are not numbered 0..n-1 in order')
    if augmented_aig is not None:
        from aigio import read
        n, gates, _ = read(Path(augmented_aig))
        limit = 2 * (n + len(gates) + 1)
        for entry in obj:
            for lit in entry['reference_bits']:
                check(lit < limit, f'{label}: reference literal {lit} exceeds augmented graph')
            for pair in entry['aliases']:
                for lit in pair:
                    check(lit < limit, f'{label}: alias literal {lit} exceeds augmented graph')
    return obj


def validate_carry_index(obj, *, label='carry-index'):
    validate_structure('carry-index', obj, label)
    check(bool(obj.get('qualification')), f'{label}: missing qualification string')
    for state in obj.get('verified_up_to_screen_only', []):
        check(state['width'] >= 0 and state['cut'] >= 0, f'{label}: negative carry state')
    return obj


def validate_candidate_roster(obj, label='candidate-roster'):
    validate_structure('candidate-roster', obj, label)
    for cand in obj.get('exact', []):
        if 'errors' in cand:
            check(cand['errors'] <= cand.get('samples', cand['errors']),
                  f'{label}: more errors than samples')
    check('sample' in obj.get('qualification', '').lower()
          or 'not' in obj.get('qualification', '').lower(),
          f'{label}: qualification must state the candidates are not evidence')
    return obj


def _read_graph(graph_path):
    """Read an AIGER graph from a binary ``.aig`` or a hex-encoded ``.hex`` file."""
    from aigio import read
    path = Path(graph_path)
    if path.suffix == '.hex' or path.read_bytes()[:3] not in (b'aig', b'aag'):
        import tempfile
        raw = bytes.fromhex(path.read_text().strip())
        with tempfile.NamedTemporaryFile(suffix='.aig', delete=False) as f:
            f.write(raw)
            tmp = Path(f.name)
        try:
            return read(tmp)
        finally:
            tmp.unlink(missing_ok=True)
    return read(path)


def _builder_over(graph_path):
    from aigio import Builder
    n, gates, outputs = _read_graph(graph_path)
    builder = Builder(n)
    builder.gates = list(gates)
    builder.canon = {g: 2 * (n + i + 1) for i, g in enumerate(gates)}
    return builder, n, gates, outputs


def validate_terminal_receipt(obj, *, graph_path=None, spec=None, label='terminal-receipt'):
    validate_structure('terminal-receipt', obj, label)
    check(obj['status'] in ('rup_checked', 'failed', 'timeout', 'unchecked'),
          f'{label}: unexpected status {obj["status"]!r}')
    if spec is not None:
        check(obj['candidate']['cut'] + obj['window_width'] == spec.result_bit + 1,
              f'{label}: candidate.cut + window_width != result_bit + 1')
        check(obj['output_index'] == spec.output_index, f'{label}: output_index disagrees with spec')
        validate_identity(obj, spec=spec, label=label)
    if graph_path is not None:
        builder, n, gates, _ = _builder_over(graph_path)
        src, target, root = obj['orig'], obj['expected'], obj['root']
        h1 = builder.land(src, target ^ 1)
        h2 = builder.land(src ^ 1, target)
        check(builder.lor(h1, h2) == root,
              f'{label}: root is not (src xor expected) in the local terminal graph')
        check(builder.gates == list(gates), f'{label}: terminal graph gates were mutated by replay')
        check(root < 2 * (n + len(gates) + 1), f'{label}: root literal outside the local graph')
    return obj


def validate_edge_receipt(obj, *, label='edge-receipt'):
    validate_structure('edge-receipt', obj, label)
    check(obj['source']['cut'] < obj['dest']['cut'],
          f'{label}: edge does not advance the cut')
    return obj


def validate_transfer_receipt(obj, *, graph_path=None, spec=None, label='transfer-receipt'):
    validate_structure('transfer-receipt', obj, label)
    check(obj['status'] in ('rup_checked', 'failed', 'timeout', 'unchecked'),
          f'{label}: unexpected status {obj["status"]!r}')
    validate_identity(obj, spec=spec, label=label)
    if graph_path is not None:
        builder, n, gates, _ = _builder_over(graph_path)
        p = builder.land(obj['orig_po'], obj['cof_po'] ^ 1)
        q = builder.land(obj['orig_po'] ^ 1, obj['cof_po'])
        xor = builder.lor(p, q)
        check(p == obj['p'] and q == obj['q'] and xor == obj['xor'],
              f'{label}: (p,q,xor) do not reconstruct orig_po XOR cof_po')
        if len(obj['good_lits']) == 1:
            good = obj['good_lits'][0]
            check(not obj['good_chain'], f'{label}: single good literal must have no chain')
        else:
            acc = obj['good_lits'][-1]
            for node, left, right in obj['good_chain']:
                check(builder.land(left, right) == node,
                      f'{label}: good chain node {node} is not land({left},{right})')
                acc = node
            good = acc
        check(good == obj['good'], f'{label}: good cube does not reconstruct from its literals')
        root = builder.land(obj['good'], xor)
        check(root == obj['root'], f'{label}: root is not good AND (origPO XOR cofPO)')
    return obj


def validate_build_manifest(obj, *, label='build-manifest'):
    validate_structure('build-manifest', obj, label)
    entry = Path(obj['entry'])
    roots = [Path(r) for r in obj['roots']]
    check(any(entry.is_relative_to(r) or str(entry).startswith(str(r)) for r in roots),
          f'{label}: entry {entry} is outside its roots')
    module = entry.stem
    parent = entry.parent
    rel_parts = []
    for root in roots:
        try:
            rel = entry.resolve().relative_to(root.resolve())
            rel_parts = list(rel.with_suffix('').parts)
            break
        except (ValueError, OSError):
            continue
    check(rel_parts, f'{label}: cannot derive the entry module name')
    module_path = '.'.join(rel_parts)
    theorem = obj['audit_theorem']
    namespace = theorem.rsplit('.', 1)[0]
    check(namespace == 'AffinityEngine.' + module_path,
          f'{label}: audit theorem {theorem} is not in namespace AffinityEngine.{module_path}')
    return obj


def validate_audit_index(obj, *, manifest=None, label='audit-index'):
    validate_structure('audit-index', obj, label)
    if manifest is not None:
        entry = Path(manifest['entry'])
        roots = [Path(r) for r in manifest['roots']]
        module = None
        for root in roots:
            try:
                module = '.'.join(entry.resolve().relative_to(root.resolve()).with_suffix('').parts)
                break
            except (ValueError, OSError):
                continue
        check(module is not None and obj['entry'] == module,
              f'{label}: index entry {obj["entry"]!r} does not name the manifest module {module!r}')
    if obj['independently_audited']:
        check(not obj['blocked'], f'{label}: independently_audited with blocked modules')
        artifacts = obj['proof_artifacts']
        check(artifacts.get(obj['entry'], {}).get('status') == 'pass',
              f'{label}: entry module did not pass but is marked audited')
        check(artifacts.get('audit', {}).get('status') == 'pass',
              f'{label}: audit theorem did not pass but is marked audited')
    return obj


def validate_word_report(obj, *, word_spec=None, label='word-report'):
    validate_structure('word-report', obj, label)
    check(len(obj['bits']) == obj['bit_count'], f'{label}: bit_count disagrees with bits')
    for bit in obj['bits']:
        check(bit['module_prefix'] == f'Bit{bit["result_bit"]}',
              f'{label}: bit module_prefix disagrees with result_bit')
    if word_spec is not None:
        check(obj['word_sha256'] == word_spec.word_sha256(), f'{label}: word_sha256 mismatch')
        check(obj['claim'] == word_spec.claim(), f'{label}: claim disagrees with word spec')
        check(obj['result_width'] == word_spec.base.result_width, f'{label}: result_width mismatch')
        mapped = {e.result_bit: e.output_index for e in word_spec.po_map}
        for bit in obj['bits']:
            check(mapped.get(bit['result_bit']) == bit['output_index'],
                  f'{label}: per-bit output_index disagrees with the word spec')
    if obj['complete']:
        for bit in obj['bits']:
            check(bit['status'] in ('audited', 'screened'),
                  f'{label}: complete report with bit {bit["result_bit"]} in state {bit["status"]}')
    return obj


def validate_word_aggregate_manifest(obj, *, word_spec=None, label='word-aggregate-manifest'):
    validate_structure('word-aggregate-manifest', obj, label)
    if word_spec is not None:
        check(obj['word_sha256'] == word_spec.word_sha256(), f'{label}: word_sha256 mismatch')
        check(obj['claim'] == word_spec.claim(), f'{label}: claim disagrees with word spec')
        for bit in obj['bits']:
            expected = word_spec.per_bit(bit['result_bit']).spec_sha256()
            check(bit['spec_sha256'] == expected,
                  f'{label}: per-bit {bit["result_bit"]} spec_sha256 does not match the word spec')
            check(bit['module_prefix'] == f'Bit{bit["result_bit"]}', f'{label}: prefix mismatch')
        if obj['claim'] == 'word':
            bits = sorted(b['result_bit'] for b in obj['bits'])
            check(bits == list(range(word_spec.base.result_width)),
                  f'{label}: word claim without a full bijection')
    return obj


_DISPATCH = {
    'input-spec': lambda obj, ctx: validate_input_spec(obj),
    'word-spec': lambda obj, ctx: validate_word_spec(obj),
    'assumed-spec': lambda obj, ctx: validate_assumed_spec(obj),
    'status': lambda obj, ctx: validate_status(obj, **ctx),
    'frontier-summary': lambda obj, ctx: validate_frontier_summary(obj, **ctx),
    'weighted-frontiers': lambda obj, ctx: validate_weighted_frontiers(obj),
    'row-aliases': lambda obj, ctx: validate_row_aliases(obj, **ctx),
    'carry-index': lambda obj, ctx: validate_carry_index(obj),
    'candidate-roster': lambda obj, ctx: validate_candidate_roster(obj),
    'edge-receipt': lambda obj, ctx: validate_edge_receipt(obj),
    'terminal-receipt': lambda obj, ctx: validate_terminal_receipt(obj, **ctx),
    'transfer-receipt': lambda obj, ctx: validate_transfer_receipt(obj, **ctx),
    'build-manifest': lambda obj, ctx: validate_build_manifest(obj),
    'audit-index': lambda obj, ctx: validate_audit_index(obj, **ctx),
    'word-report': lambda obj, ctx: validate_word_report(obj, **ctx),
    'word-aggregate-manifest': lambda obj, ctx: validate_word_aggregate_manifest(obj, **ctx),
}


def validate_document(file_type_id, obj, **context):
    """Structure + semantics for one document of ``file_type_id``."""
    handler = _DISPATCH.get(file_type_id)
    check(handler is not None, f'no semantic validator for {file_type_id!r}')
    validate_structure(file_type_id, obj, file_type_id)
    return handler(obj, context)
