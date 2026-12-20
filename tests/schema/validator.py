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
    # Exact type: ``True == 1`` must not let a JSON boolean stand in for the
    # integer contract version.
    check(type(version) is int and version == expected,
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
        # Never silently accept an unvalidated document: without jsonschema the
        # structural contract cannot be checked, so the whole validation fails
        # loudly rather than passing a document that may violate the schema.
        raise ContractError(
            'jsonschema is required for structural validation but is not importable; '
            'install it (pip install jsonschema) before validating artifacts')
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


def _is_real_hash(value):
    """A recorded identity hash must be a well-formed, non-zero sha256.

    A standalone manifest carries the proof identity copied from the frontier
    summary and cannot recompute ``spec_sha256`` on its own; without this check a
    "unsigned standalone manifest with zero specification hash" is accepted
    purely because the field is present.  The all-zero sentinel (and any
    non-sha256 string) is not a produced identity, so it is rejected.
    """
    return (isinstance(value, str) and len(value) == 64
            and all(c in '0123456789abcdef' for c in value)
            and any(c != '0' for c in value))


def recompute_spec_sha256(spec_obj):
    return sha256_bytes(canonical(spec_obj).encode())


IDENTITY_TRIPLE = ('raw_sha256', 'spec_sha256', 'spec_version')


def current_input_spec_version():
    from input_spec import SPEC_VERSION
    return SPEC_VERSION


def current_word_spec_version():
    from word_spec import WORD_VERSION
    return WORD_VERSION


def check_version(record, *, field, expected, label):
    """Reject an unknown payload version whenever the field is present."""
    if record.get(field) is None:
        return
    check(int(record[field]) == expected,
          f'{label}: unsupported {field} {record[field]!r}; expected {expected}')


def _embed_spec(obj, field, label):
    """Validate an embedded InputSpec under ``label`` when present."""
    if obj.get(field) is None:
        return None
    return validate_input_spec(obj[field], f'{label}.{field}')


def _agree_spec(embedded, spec, label):
    """Reject an embedded specification that disagrees with a referenced one.

    A document can carry its own ``spec`` *and* be validated against a sibling
    ``spec`` (a status supplied alongside a manifest, or a spec passed explicitly
    to ``validate_status``).  Trusting only one of the two would let an unsigned
    embedded spec hide behind a signed reference (or vice versa), so the two must
    be byte-identical whenever both are present.
    """
    if embedded is None or spec is None:
        return
    check(canonical(embedded.obj()) == canonical(spec.obj()),
          f'{label}: embedded specification disagrees with the referenced specification')


def load_axiom_policy():
    from lean_build_graph import load_axiom_policy as _load
    return _load()


# The boundary fields of the approved repository policy that an audit index must
# record *and* agree on.  ``native_decide_provenance_required`` is included: an
# independently audited index may not keep the approved policy hash while
# dropping (or flipping) the requirement that every native_decide stub prove its
# origin.  ``reject_all_other`` is included so the projection is complete: a
# record that states the boundary cannot understate it (an index that keeps the
# approved policy hash while recording ``reject_all_other=false`` is refused).
# The producer records the mandatory fields listed in ``REQUIRED_POLICY_FIELDS``
# below; ``reject_all_other`` is checked whenever an index carries it.
APPROVED_POLICY_FIELDS = ('policy_version', 'core_axioms', 'native_decide_approved',
                          'native_decide_axiom_pattern', 'native_decide_provenance_required',
                          'forbidden_axioms', 'reject_all_other')

# The subset of the approved projection that every modern audit index must
# *carry*: the validator's own decisions read these, so an index may not keep the
# approved hash while omitting one.  ``reject_all_other`` is now projected by the
# producer and required, closing the gap where an index could set it to ``false``
# (or omit it) while keeping the approved policy hash.
REQUIRED_POLICY_FIELDS = ('policy_version', 'core_axioms', 'native_decide_approved',
                          'native_decide_axiom_pattern', 'native_decide_provenance_required',
                          'forbidden_axioms', 'reject_all_other')


def policy_field_agrees(recorded, approved):
    """Strict agreement between a recorded and the approved policy value.

    JSON ``true``/``false`` and integers are distinct types: an index that
    records ``policy_version=true`` or ``native_decide_provenance_required=1``
    claims a value other than the approved ``1``/``true`` even though Python's
    ``==`` finds them equal, so the comparison is type-exact (a bool must be a
    JSON bool, an int must be an int).
    """
    if type(recorded) is not type(approved):
        return False
    if isinstance(approved, bool):
        return recorded is approved
    return recorded == approved


def approved_axiom_policy_summary():
    """The approved repository axiom policy exactly as an audit index records it.

    ``lean_build_graph.py`` writes the applied policy (its version, core/forbidden
    sets and native-decide pattern) plus the sha256 of the checked-in
    ``schemas/axiom-policy.json`` it was loaded from.  Returning the same
    projection lets the validator compare a recorded policy against the *approved
    repository* policy rather than trusting whatever an index happened to carry.
    """
    from lean_build_graph import load_axiom_policy as _load
    policy = _load()
    summary = {k: policy[k] for k in APPROVED_POLICY_FIELDS if k in policy}
    if policy.get('_sha256'):
        summary['sha256'] = policy['_sha256']
    return summary


def is_approved_axiom(name):
    from lean_build_graph import approved_axiom
    return approved_axiom(name, load_axiom_policy())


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
    check_version(obj, field='word_version', expected=current_word_spec_version(), label=label)
    raw_bits = [e['result_bit'] for e in obj['po_map']]
    check(raw_bits == sorted(raw_bits),
          f'{label}: po_map is not ordered by result_bit (strict loader would reject)')
    ws = WordSpec.from_obj(obj).validate()
    check(raw_bits == [e.result_bit for e in ws.po_map], f'{label}: po_map reorder changed bits')
    return ws


def validate_assumed_spec(obj, label='assumed-spec'):
    validate_structure('assumed-spec', obj, label)
    from assumed_spec import AssumedSpec, forced_pi_values
    # The AssumedSpec constructor normalises (sorts) the picks, so the canonical
    # order must be checked on the raw document *before* construction; otherwise
    # an out-of-order payload would be silently accepted.
    raw_picks = obj.get('picks')
    check(isinstance(raw_picks, list), f'{label}: picks must be a JSON array')
    ordered = [(str(p[0]), int(p[1]), int(p[2])) for p in raw_picks]
    check(ordered == sorted(ordered),
          f'{label}: picks are not in canonical (name,bit,value) order')
    aspec = AssumedSpec.from_obj(obj)
    forced_pi_values(aspec.base, aspec.picks)  # rejects a non-PI or contradictory pick
    check(list(aspec.picks) == sorted(aspec.picks), f'{label}: picks not in canonical order')
    return aspec


def validate_identity(obj, *, raw_sha256=None, spec=None, require=False, label='identity'):
    """Confirm the proof identity triple carried by ``obj`` against ``spec``.

    ``require=True`` demands the complete ``raw_sha256/spec_sha256/spec_version``
    triple (missing fields are rejected); a partial identity is tolerated only
    for the explicit legacy profiles (``require=False``).  An unknown
    ``spec_version`` is always rejected.  When ``spec`` is supplied the
    recomputed ``spec_sha256`` (and embedded ``spec_version``) must agree; when
    ``raw_sha256`` is supplied the raw AIG bytes must agree
    (``raw_sha256``/``sha256``/``original_sha256``).
    """
    if require:
        missing = [f for f in IDENTITY_TRIPLE if obj.get(f) is None]
        check(not missing, f'{label}: incomplete proof identity; missing {missing}')
        # The complete identity must be a *real* identity, not the all-zero
        # sentinel filled in to satisfy the presence check (which no producer
        # writes).  Both hashes are validated here; ``spec_version`` is a small
        # integer checked separately.
        for field in ('raw_sha256', 'spec_sha256'):
            value = obj.get(field)
            if value is not None:
                check(_is_real_hash(value),
                      f'{label}: {field} is not a real non-zero sha256 hash')
    check_version(obj, field='spec_version', expected=current_input_spec_version(), label=label)
    if spec is not None:
        if obj.get('spec_sha256') is not None:
            check(obj['spec_sha256'] == spec.spec_sha256(),
                  f'{label}: spec_sha256 does not match the requested specification')
        elif require:
            check(False, f'{label}: missing spec_sha256 for the requested specification')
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
        else:
            _agree_spec(embedded, spec, label)
    validate_identity(obj, raw_sha256=raw_sha256, spec=spec, require=True, label=label)
    if spec is not None and obj.get('output_index') is not None:
        # The flat AIG-output field must name the specification's output: a
        # tampered ``output_index`` (e.g. 99) would otherwise be accepted while
        # the embedded spec still records the real mapping.
        check(obj['output_index'] == spec.output_index,
              f'{label}: output_index {obj["output_index"]!r} disagrees with the spec '
              f'output {spec.output_index!r}')
    if obj.get('scenario') == 'B':
        # The conditional (scenario B) status must bind its assumption and
        # cofactor identities to the embedded objects: a stale/zeroed hash is
        # rejected by recomputation rather than trusted.
        aspec_obj = obj.get('assumption')
        check(aspec_obj is not None, f'{label}: scenario B status needs an embedded assumption')
        aspec = validate_assumed_spec(aspec_obj, f'{label}.assumption')
        check(obj.get('assumption_sha256') == aspec.assumption_sha256(),
              f'{label}: assumption_sha256 does not match the embedded assumption')
        # Bind the assumption to the *outer* status identity.  Deriving the
        # cofactor from ``assumption.base`` (below) is not enough on its own: the
        # assumption could name a different base specification or different raw /
        # cofactor circuits while the outer status kept its genuine identity, so
        # conditional evidence for one specification (say result bit 3) could be
        # attached to a status that declares result bit 4 (reaudit9 §2).
        check(spec is not None,
              f'{label}: scenario B status needs the outer specification to bind the assumption')
        check(canonical(aspec.base.obj()) == canonical(spec.obj()),
              f'{label}: assumption base disagrees with the outer status specification')
        check(obj.get('raw_sha256') is not None,
              f'{label}: scenario B status needs the outer raw AIG identity')
        check(aspec.raw_sha256 == obj.get('raw_sha256'),
              f'{label}: assumption raw_sha256 disagrees with the outer raw AIG identity')
        if raw_sha256 is not None:
            check(aspec.raw_sha256 == raw_sha256,
                  f'{label}: assumption raw_sha256 disagrees with the raw AIG bytes')
        cof = obj.get('cofactor')
        check(obj.get('cofactor_sha256') is not None,
              f'{label}: scenario B status needs cofactor_sha256')
        check(aspec.cofactor_sha256 == obj.get('cofactor_sha256'),
              f'{label}: assumption cofactor_sha256 disagrees with the outer cofactor identity')
        if cof is not None:
            cspec = _embed_spec(cof, 'spec', f'{label}.cofactor')
            check(cspec is not None, f'{label}: scenario B cofactor needs an embedded spec')
            check(cof.get('raw_sha256') == obj.get('cofactor_sha256'),
                  f'{label}: cofactor_sha256 disagrees with cofactor.raw_sha256')
            check(cof.get('spec_sha256') == cspec.spec_sha256(),
                  f'{label}: cofactor spec_sha256 does not match its embedded spec')
            csv = cof.get('spec_version')
            # Exact type: an integer must be an int, not ``True`` (``True == 1``).
            check(type(csv) is int,
                  f'{label}: cofactor spec_version {csv!r} is not an integer')
            check(csv == cspec.spec_version,
                  f'{label}: cofactor spec_version does not match its embedded spec')
            # The cofactor specification is *derived* from the assumption: it is
            # the base specification with the assumed primary inputs tied to
            # constants.  Substituting the free-input specification (even with a
            # recomputed local hash) would prove the unconditional statement, so
            # the embedded cofactor must equal the assumption's fixed-bit
            # derivation exactly.
            from input_spec import apply_fixed_bits
            expected_cofactor = apply_fixed_bits(aspec.base, aspec.picks)
            check(canonical(cspec.obj()) == canonical(expected_cofactor.obj()),
                  f'{label}: cofactor spec is not the assumption-derived fixed-bit specification')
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
        validate_identity(obj, raw_sha256=raw_sha256, spec=spec, require=True, label=label)
    else:
        # legacy unsigned summary: flat fields only, no embedded spec (legacy
        # profile).  A partial or unknown identity is still rejected.
        check('input_widths' in obj, f'{label}: legacy summary needs input_widths')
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


def validate_row_aliases(obj, *, augmented_aig=None, spec=None, model=None,
                         swap_operands=False, complete=False, label='row-aliases'):
    validate_structure('row-aliases', obj, label)
    rows = [entry['row'] for entry in obj]
    check(rows == sorted(rows), f'{label}: rows are not sorted by row id')
    check(len(rows) == len(set(rows)), f'{label}: duplicate row id')
    if augmented_aig is not None:
        from aigio import read
        n, gates, _ = read(Path(augmented_aig))
        limit = 2 * (n + len(gates) + 1)
        for entry in obj:
            for lit in entry['reference_bits']:
                check(lit < limit, f'{label}: reference literal {lit} exceeds augmented graph')
            # Both the row's sign-control literal and its reference-sign literal
            # are AIG literals (see row-aliases.schema.json); an out-of-graph
            # value (e.g. 999999) is not a real control literal.
            check(entry['sign'] < limit,
                  f'{label}: sign literal {entry["sign"]} exceeds augmented graph')
            if entry.get('reference_sign') is not None:
                check(entry['reference_sign'] < limit,
                      f'{label}: reference_sign literal {entry["reference_sign"]} exceeds augmented graph')
            for pair in entry['aliases']:
                for lit in pair:
                    check(lit < limit, f'{label}: alias literal {lit} exceeds augmented graph')
    if spec is not None and model is not None:
        # Rebuild the reference geometry from the frozen model authority for *every*
        # model: the row ids must name real geometry rows, and the rows that
        # contribute below the selected result bit must all be present.  A *search*
        # artifact records only those contributing rows (``run_raw_frontier`` omits
        # the rest), while a *proof* artifact fills every row.
        #
        # The required set is exactly the rows whose shift is at or below the
        # selected bit -- the rows ``column_peel.frontier_tokens`` emits for a
        # search artifact.  A sparse *search* subset (``complete=False``) must
        # still contain every required row, so an empty list can no longer stand in
        # for a case that genuinely needs contributing rows; when the caller
        # declares a complete geometry the rows must name every geometry row.
        from partial_product_model import row_geometry
        layout = row_geometry(model, spec, swap_operands)
        check(all(0 <= row < len(layout) for row in rows),
              f'{label}: a row id is outside the {model} geometry ({len(layout)} rows)')
        required = {j for j, (shift, _) in enumerate(layout) if shift <= spec.result_bit}
        present = set(rows)
        missing = sorted(r for r in required if r not in present)
        check(not missing,
              f'{label}: required contributing row(s) {missing} missing from the {model} geometry')
        if complete:
            check(rows == list(range(len(layout))),
                  f'{label}: complete row set disagrees with the {model} geometry {len(layout)}')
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


def _good_cube(builder, good_lits):
    """The transfer ``good`` cube and its chain, exactly as the producer builds it.

    ``transfer_check.build_query`` conjoins the assumed primary-input literals by
    folding ``land`` from the last literal towards the first and then reversing
    the recorded chain (shortest-first).  Reconstructing the same fold -- instead
    of trusting the receipt's ``good_chain``/``good`` -- rejects a forged chain
    that references unrelated gates and accepts the genuine (reversed) chain that
    the producer actually writes.
    """
    lits = list(good_lits)
    if not lits:
        return None, []
    if len(lits) == 1:
        return lits[0], []
    acc = lits[-1]
    chain = []
    for lit in reversed(lits[:-1]):
        node = builder.land(lit, acc)
        chain.append([node, lit, acc])
        acc = node
    good = acc
    chain.reverse()
    return good, chain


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


def validate_transfer_receipt(obj, *, graph_path=None, spec=None, assumption=None,
                              raw_sha256=None, label='transfer-receipt'):
    validate_structure('transfer-receipt', obj, label)
    check(obj['status'] in ('rup_checked', 'failed', 'timeout', 'unchecked'),
          f'{label}: unexpected status {obj["status"]!r}')
    if assumption is not None:
        # Bind the receipt to the referenced AssumedSpec: the assumption and
        # cofactor hashes are recomputed, and the good cube must be the exact
        # conjunction of the assumed primary inputs (LSB-first literal layout).
        from assumed_spec import AssumedSpec, forced_pi_values
        if not isinstance(assumption, AssumedSpec):
            assumption = validate_assumed_spec(assumption, f'{label}.assumption')
        if spec is None:
            spec = assumption.base
        if raw_sha256 is not None:
            check(raw_sha256 == assumption.raw_sha256,
                  f'{label}: raw AIG hash disagrees with the referenced assumption')
        check(obj['assumption_sha256'] == assumption.assumption_sha256(),
              f'{label}: assumption_sha256 does not match the referenced assumption')
        check(obj['cofactor_sha256'] == assumption.cofactor_sha256,
              f'{label}: cofactor_sha256 does not match the referenced assumption')
        forced = forced_pi_values(assumption.base, assumption.picks)
        expected_lits = [(2 * (p + 1)) ^ (0 if value else 1)
                         for p, value in sorted(forced.items())]
        check(list(obj['good_lits']) == expected_lits,
              f'{label}: good_lits do not reconstruct the assumption picks')
        raw_sha256 = assumption.raw_sha256
    validate_identity(obj, raw_sha256=raw_sha256, spec=spec, require=True, label=label)
    if graph_path is not None:
        builder, n, gates, outputs = _builder_over(graph_path)
        # The transfer graph is emitted with exactly the claimed root as its only
        # output; a receipt whose root does not name that output is not a receipt
        # for this graph.
        check(list(outputs) == [obj['root']],
              f'{label}: the transfer graph output {list(outputs)} is not the claimed root {obj["root"]}')
        p = builder.land(obj['orig_po'], obj['cof_po'] ^ 1)
        q = builder.land(obj['orig_po'] ^ 1, obj['cof_po'])
        xor = builder.lor(p, q)
        check(p == obj['p'] and q == obj['q'] and xor == obj['xor'],
              f'{label}: (p,q,xor) do not reconstruct orig_po XOR cof_po')
        expected_good, expected_chain = _good_cube(builder, obj['good_lits'])
        check(obj['good'] == expected_good,
              f'{label}: good cube does not reconstruct from its literals')
        check([list(node) for node in obj['good_chain']] == expected_chain,
              f'{label}: good_chain is not the required conjunction of the assumption literals')
        root = builder.land(obj['good'], xor)
        check(root == obj['root'], f'{label}: root is not good AND (origPO XOR cofPO)')
    return obj


def validate_build_manifest(obj, *, spec=None, raw_sha256=None, status=None, label='build-manifest'):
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
    embedded = _embed_spec(obj, 'spec', label)
    if spec is None:
        spec = embedded
    else:
        _agree_spec(embedded, spec, label)
    # A real build manifest always carries the complete proof identity (it is
    # copied from the frontier summary, which always carries it); deleting any of
    # the three fields -- or all of them -- must not downgrade the manifest to a
    # legacy document that skips the identity check.
    validate_identity(obj, raw_sha256=raw_sha256, spec=spec, require=True, label=label)
    if spec is not None and obj.get('spec_sha256') is not None:
        check(obj['spec_sha256'] == spec.spec_sha256(),
              f'{label}: spec_sha256 does not match the embedded specification')
    if status is not None:
        # Cross-file binding: a manifest paired with its sibling status must
        # carry the same proof identity / assumption / cofactor hashes.
        for field in IDENTITY_TRIPLE + ('assumption_sha256', 'cofactor_sha256'):
            if obj.get(field) is not None and status.get(field) is not None:
                check(obj[field] == status[field],
                      f'{label}: {field} disagrees with the sibling status')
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
        # A build manifest names its audited theorem as ``audit_theorem``; an
        # aggregate (word) manifest names it as ``aggregate_theorem``.  Checking
        # only ``audit_theorem`` let an aggregate manifest request
        # ``...conjunction`` while the index recorded a genuine but unrelated
        # audited theorem (e.g. ``...reqSourceEq``).  Binding whichever theorem
        # field the manifest carries is not enough: the two schemas allow
        # additional properties, so a build manifest requesting ``...resultBridge``
        # could carry a *conflicting* ``aggregate_theorem=...macAssuming`` and
        # defeat the binding (the field that was checked came from the field that
        # was added).  A manifest names its theorem under exactly one field, so a
        # document carrying both is inherently ambiguous and must be refused.
        theorem_fields = [f for f in ('audit_theorem', 'aggregate_theorem')
                          if manifest.get(f) is not None]
        check(len(theorem_fields) <= 1,
              f'{label}: manifest carries conflicting theorem fields {theorem_fields}')
        for field in theorem_fields:
            check(obj.get('audit_theorem') == manifest[field],
                  f'{label}: index audit_theorem {obj.get("audit_theorem")!r} does not match '
                  f'the manifest {field} {manifest[field]!r}')
    if obj['independently_audited']:
        check(not obj['blocked'], f'{label}: independently_audited with blocked modules')
        artifacts = obj['proof_artifacts']
        check(artifacts.get(obj['entry'], {}).get('status') == 'pass',
              f'{label}: entry module did not pass but is marked audited')
        check(artifacts.get('audit', {}).get('status') == 'pass',
              f'{label}: audit theorem did not pass but is marked audited')
        # The audit result must carry the parsed axiom record so a reader can
        # re-check the trust boundary; an audited index without it is incomplete.
        check(obj.get('audit_theorem') is not None,
              f'{label}: independently_audited without the audited theorem name')
        check(str(obj.get('audit_theorem_type', '')).strip(),
              f'{label}: independently_audited without the audited theorem type')
        axioms = obj.get('verified_axioms')
        check(isinstance(axioms, list),
              f'{label}: independently_audited without a verified axiom list')
        violations = obj.get('axiom_violations')
        check(not violations, f'{label}: independently_audited with recorded axiom violations')
        # Approval strips surrounding whitespace but native-candidate detection
        # matches the *original* string, so a stub name with leading/trailing
        # whitespace could be approved yet escape the native-provenance
        # requirement.  Require normalized axiom names so the two agree.
        unnormalized = sorted(a for a in axioms
                              if not isinstance(a, str) or a != a.strip())
        check(not unnormalized,
              f'{label}: verified axiom name(s) are not normalized: {unnormalized}')
        bad = [a for a in axioms if not is_approved_axiom(a)]
        check(not bad, f'{label}: verified axiom set contains unapproved axioms {bad}')
        # The trust boundary an index records must be the *approved repository*
        # policy, not merely whatever policy an audit happened to run with: the
        # recorded ``axiom_policy.sha256`` is compared against the checked-in
        # ``schemas/axiom-policy.json``, and the recorded boundary fields must
        # agree with it.  Replacing the hash with 64 zeroes (or omitting the
        # record) is rejected even when the axiom names themselves are approved.
        approved = approved_axiom_policy_summary()
        check(isinstance(approved.get('sha256'), str) and approved['sha256'],
              f'{label}: the approved repository axiom policy has no sha256')
        policy = obj.get('axiom_policy')
        check(isinstance(policy, dict),
              f'{label}: independently_audited without the applied axiom policy record')
        check(policy.get('sha256') == approved['sha256'],
              f'{label}: axiom_policy.sha256 {policy.get("sha256")!r} is not the approved '
              f'repository policy {approved["sha256"]!r}')
        for field in APPROVED_POLICY_FIELDS:
            if field not in policy:
                check(field not in REQUIRED_POLICY_FIELDS,
                      f'{label}: axiom_policy is missing the approved boundary field {field!r}')
                continue
            check(policy_field_agrees(policy[field], approved.get(field)),
                  f'{label}: axiom_policy.{field} disagrees with the approved repository policy')
        # The applied policy's ``native_decide_provenance_required`` is a boundary
        # field: an index may not record the approved policy hash while silently
        # dropping the requirement (see the field loop above).  When the approved
        # policy requires provenance, the index must also record the origin verdict
        # for *every* native_decide stub in its verified axiom set, and every
        # verdict must be ``ok`` -- an empty map or a ``fail``/``missing`` verdict
        # is a provenance bypass, not evidence of a genuine evaluator origin.
        if approved.get('native_decide_provenance_required'):
            from lean_build_graph import native_pattern_axioms
            candidates = native_pattern_axioms(axioms, load_axiom_policy())
            provenance = policy.get('native_provenance')
            check(isinstance(provenance, dict),
                  f'{label}: independently_audited without the native provenance record '
                  f'required by the approved policy')
            # Keys must be normalized exactly as the approved stub names are; a
            # padded key would not line up with the detected candidate set.
            nonnormalized = sorted(k for k in provenance
                                   if not isinstance(k, str) or k != k.strip())
            check(not nonnormalized,
                  f'{label}: native provenance key(s) are not normalized: {nonnormalized}')
            keys = {k.strip() for k in provenance}
            check(keys == set(candidates),
                  f'{label}: native provenance {sorted(provenance)} does not cover exactly '
                  f'the native_decide stubs {sorted(candidates)} of the verified axiom set')
            bad_verdicts = sorted(n for n, v in provenance.items() if v != 'ok')
            check(not bad_verdicts,
                  f'{label}: native provenance verdict(s) are not ok: '
                  f'{[(n, provenance[n]) for n in bad_verdicts]}')
    return obj


def validate_word_report(obj, *, word_spec=None, label='word-report'):
    validate_structure('word-report', obj, label)
    check(len(obj['bits']) == obj['bit_count'], f'{label}: bit_count disagrees with bits')
    result_bits = [bit['result_bit'] for bit in obj['bits']]
    check(len(set(result_bits)) == len(result_bits),
          f'{label}: duplicate result_bit in the report (one bit overwrote another)')
    for bit in obj['bits']:
        check(bit['module_prefix'] == f'Bit{bit["result_bit"]}',
              f'{label}: bit module_prefix disagrees with result_bit')
    if word_spec is not None:
        check(obj['word_sha256'] == word_spec.word_sha256(), f'{label}: word_sha256 mismatch')
        check(obj['claim'] == word_spec.claim(), f'{label}: claim disagrees with word spec')
        check(obj['result_width'] == word_spec.base.result_width, f'{label}: result_width mismatch')
        check(obj['bit_count'] == len(word_spec.po_map),
              f'{label}: bit_count disagrees with the word spec po_map')
        check(result_bits == word_spec.result_bits(),
              f'{label}: report bits do not match the word spec bijection')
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
    entry = Path(obj['entry'])
    roots = [Path(r) for r in obj['roots']]
    module = None
    for root in roots:
        try:
            module = '.'.join(entry.resolve().relative_to(root.resolve()).with_suffix('').parts)
            break
        except (ValueError, OSError):
            continue
    check(module is not None, f'{label}: cannot derive the aggregate entry module name')
    if word_spec is not None:
        check(obj.get('spec') is not None, f'{label}: aggregate manifest needs an embedded word spec')
        check(canonical(obj['spec']) == canonical(word_spec.obj()),
              f'{label}: embedded spec does not match the referenced word spec')
        check(obj['word_sha256'] == word_spec.word_sha256(), f'{label}: word_sha256 mismatch')
        check(obj['claim'] == word_spec.claim(), f'{label}: claim disagrees with word spec')
        check(obj['full_word'] == (word_spec.claim() == 'word'),
              f'{label}: full_word disagrees with the word spec claim')
        expected_bits = word_spec.result_bits()
        check(sorted(bit['result_bit'] for bit in obj['bits']) == expected_bits,
              f'{label}: bits are not the word spec bijection')
        for bit in obj['bits']:
            expected = word_spec.per_bit(bit['result_bit'])
            # Each per-bit entry must carry its own proof identity: dropping
            # ``spec_sha256``/``raw_sha256``/``spec_version`` must not silently
            # fall through an optional check.
            check(bit.get('spec_sha256') is not None,
                  f'{label}: per-bit {bit["result_bit"]} is missing spec_sha256')
            check(bit['spec_sha256'] == expected.spec_sha256(),
                  f'{label}: per-bit {bit["result_bit"]} spec_sha256 does not match the word spec')
            check(bit['output_index'] == expected.output_index,
                  f'{label}: per-bit {bit["result_bit"]} output_index disagrees with the word spec')
            check(bit['module_prefix'] == f'Bit{bit["result_bit"]}', f'{label}: prefix mismatch')
            check(bit.get('spec_version') is not None,
                  f'{label}: per-bit {bit["result_bit"]} is missing spec_version')
            check(type(bit['spec_version']) is int and bit['spec_version'] == expected.spec_version,
                  f'{label}: per-bit {bit["result_bit"]} spec_version disagrees')
            check(bit.get('raw_sha256') is not None,
                  f'{label}: per-bit {bit["result_bit"]} is missing raw_sha256')
            check(bit['raw_sha256'] == obj['raw_sha256'],
                  f'{label}: per-bit {bit["result_bit"]} raw_sha256 disagrees with the aggregate AIG')
        theorem_suffix = ('conjunction' if obj['claim'] == 'conjunction'
                          else ('wordMac' if word_spec.base.c is not None else 'word'))
        expected_theorem = f'AffinityEngine.{module}.{theorem_suffix}'
        check(obj['aggregate_theorem'] == expected_theorem,
              f'{label}: aggregate theorem {obj["aggregate_theorem"]!r} != {expected_theorem!r}')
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
    'build-manifest': lambda obj, ctx: validate_build_manifest(obj, **ctx),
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
