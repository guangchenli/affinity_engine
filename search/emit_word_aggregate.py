#!/usr/bin/env python3
"""Assemble a whole-word theorem from independently audited per-bit proofs (M3 line C).

For every result bit of a ``WordSpec`` this imports the bit's ``End2End``
theorem (isolated by ``--module-prefix Bit{k}``) and combines them into a single
``AffinityEngine.Word.End2End`` module.  The per-bit sources are the same AIG up
to file path, so the bits are transported onto one reference source with the
existing ``prefixCheck``/``prefixDenote`` bridge; the shared operand words are
identified by unfolding the identical per-bit definitions.

A complete (bijective) map yields ``word`` (no addend) / ``wordMac`` (with an
addend), stating ``outputWord source poLits i = result i % 2^W`` -- the modular
wraparound result.  A partial map yields ``conjunction`` only.  The aggregate is
emitted together with a manifest listing every per-bit manifest, root and
identity, so it can be compiled and axiom-audited by ``lean_build_graph.py``.
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from aigio import read
from input_spec import (InputSpec, operand_literals, operand_roles,
                        operand_is_contiguous)
from lean_build_graph import AmbiguousModule, find_source
from partial_product_model import MODELS, row_kinds
import module_prefix as mp
from word_spec import load_word_spec

HERE = Path(__file__).resolve().parent
IDENTITY = ('raw_sha256', 'spec_sha256', 'spec_version')

# Names the generated aggregate resolves *relative to its own namespace*
# (``AffinityEngine.Word.End2End``) or through the opened foundation namespaces.
# Lean tries the current namespace first, so an imported declaration of the same
# last component -- e.g. an ``abbrev AffinityEngine.Word.End2End.ReqSource.source``
# smuggled into a per-bit proof source -- shadows the intended
# ``AffinityEngine.ReqSource.source`` and re-binds ``reqSource`` to the wrong
# circuit (the re-audit's B1 namespace shadowing).  Every trusted external
# reference is therefore rewritten to its absolute ``_root_`` name, which can
# only be affected by redeclaring the exact name (a hard Lean error) and never by
# a closer same-suffix declaration.  Directives (``import``/``open``/``namespace``
# /``end``/``set_option``) and comments are left untouched.
_DIRECTIVE_PREFIXES = ('import ', 'open ', 'namespace ', 'end ', 'set_option ')
_ROOT_REF_SUBS = (
    (re.compile(r'\bOption\.some\.inj\b'), '_root_.Option.some.inj'),
    (re.compile(r'\bAig\.denote_zero\b'), '_root_.PacSat.Aig.denote_zero'),
    (re.compile(r'\bAig\.denote_one\b'), '_root_.PacSat.Aig.denote_one'),
    (re.compile(r'\bList\.map_cons\b'), '_root_.List.map_cons'),
    (re.compile(r'\bList\.map_nil\b'), '_root_.List.map_nil'),
    (re.compile(r'\bList\.cons\.inj\b'), '_root_.List.cons.inj'),
    (re.compile(r'\bList\.getD_cons_zero\b'), '_root_.List.getD_cons_zero'),
    (re.compile(r'\bList\.getD_cons_succ\b'), '_root_.List.getD_cons_succ'),
    (re.compile(r'\bif_true\b'), '_root_.if_true'),
    (re.compile(r'\bif_false\b'), '_root_.if_false'),
    (re.compile(r'\bmod_pow_eq_wordOfBits\b'),
     '_root_.AffinityEngine.WordAggregation.mod_pow_eq_wordOfBits'),
    (re.compile(r'\boutputWord\b'), '_root_.AffinityEngine.WordAggregation.outputWord'),
    (re.compile(r'\baigEq_sound\b'), '_root_.PacSat.aigEq_sound'),
    (re.compile(r'\bReqSource\.source\b'), '_root_.AffinityEngine.ReqSource.source'),
)

# The aggregate refuses to compile if *any* imported proof source introduces a
# declaration under the aggregate's own module prefix (``AffinityEngine.Word``)
# that is not one of the aggregate's own declarations (or an auxiliary of one,
# e.g. the equation lemma of ``poLits`` or a ``native_decide`` stub).  This is
# the runtime companion to the ``_root_`` rewriting: the genuine per-bit and
# requested modules live under ``AffinityEngine.Bit{k}`` / ``AffinityEngine.{ref}``
# and never declare in the aggregate's prefix, so a foreign name there is a
# smuggled shadow declaration and the build must fail rather than let it change
# name resolution (the re-audit's B1).
AGGREGATE_NAMESPACE_GUARD = '''open Lean Elab Command in
def aeGuardAggregateNamespace (root : Name) (expected : List Name) : CommandElabM Unit := do
  let env \u2190 getEnv
  let mut foreign : List Name := []
  for (n, _) in env.constants.toList do
    if root.isPrefixOf n then
      unless expected.any (fun b => b.isPrefixOf n) do
        foreign := n :: foreign
  unless foreign.isEmpty do
    throwError m!"AE_AGGREGATE_NAMESPACE_SHADOW foreign declaration(s) under {root}: {foreign}"
'''


def _root_qualify(text):
    """Rewrite every trusted external reference in a generated aggregate fragment.

    The aggregate is emitted inside ``AffinityEngine.Word.End2End`` and Lean's
    name resolution prefers that namespace (and the opened foundation namespaces)
    over the absolute names, so any imported same-suffix declaration can re-bind
    a trusted reference.  Rewriting to ``_root_`` makes the reference immune to
    such shadowing.  Directives and comments are left verbatim.
    """
    out = []
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith(_DIRECTIVE_PREFIXES) or stripped.startswith('--'):
            out.append(line)
            continue
        line = line.replace('AffinityEngine.', '_root_.AffinityEngine.')
        for pattern, replacement in _ROOT_REF_SUBS:
            line = pattern.sub(replacement, line)
        out.append(line)
    result = '\n'.join(out)
    if text.endswith('\n'):
        result += '\n'
    return result


def find_manifest(run_dir, prefix):
    for path in sorted(Path(run_dir).rglob('build-manifest.json')):
        try:
            m = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        if m.get('audit_theorem', '').startswith(f'AffinityEngine.{prefix}.End2End.'):
            return path, m
    raise ValueError(f'no End2End manifest for {prefix} under {run_dir}')


def operand_signature(spec_obj):
    """The operand-only content of a per-bit InputSpec (ignoring the selected bit)."""
    return {k: v for k, v in spec_obj.items() if k not in ('result_bit', 'output_index')}


def bit_meta(run_dir):
    """The search's ``(model, swap, math_sign_rows)`` for one proven bit.

    The search model is a semantic parameter: a missing or unknown model is
    rejected instead of silently defaulting to ``radix8``, because a default
    would let a proof built for one partial-product model be folded into an
    aggregate that re-derives its reference from a different one.
    """
    path = run_dir / 'search' / 'frontier' / 'summary.json'
    if not path.is_file():
        raise SystemExit(f'{run_dir}: no search summary; cannot bind the search model metadata')
    summary = json.loads(path.read_text())
    model = summary.get('model')
    if model not in MODELS:
        raise SystemExit(f'{run_dir}: missing or unknown search model {model!r}')
    return (model, bool(summary.get('swap_operands', False)),
            tuple(summary.get('math_sign_rows', [])))


def module_name(entry, roots):
    """The generated module name of ``entry`` relative to one of the manifest roots."""
    entry = Path(entry).resolve()
    for root in roots:
        root = Path(root).resolve()
        if entry.is_relative_to(root):
            return '.'.join(entry.relative_to(root).with_suffix('').parts)
    raise SystemExit(f'{entry} is outside the manifest roots {roots}')


def _emitter(cmd, prefix, what):
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f'{prefix}: could not regenerate {what} for the requested '
                         f'spec ({result.stderr.strip()[-500:]})')


def bind_imported_sources(run_dir, prefix, per, meta, audit, roots):
    """Bind the *actual imported* proof dependencies to the requested spec.

    The audit index records the sha256 of every generated source it compiled.
    Regenerating the spec-dependent modules (``FreshWord``, every ``FreshRow``
    and ``InputSpec``) from the requested per-bit spec, with the run's own saved
    arithmetic rows and augmented AIG, must reproduce those sources byte for byte;
    otherwise the imported proof was built for a different specification and the
    certificate is refused.  This is a *content* binding, not an editable JSON
    hash: the requested specification deterministically regenerates the audited
    bytes, so a synchronised relabel of ``status.spec``/``spec_sha256`` and the
    per-bit manifest cannot re-point an old proof at a new specification.

    Every module is resolved through the manifest's *ordered roots exactly as the
    compiler will* and its resolved path is verified (not a fixed
    ``proof-source/rows`` location), and a duplicate module resolution is
    refused.  Otherwise a shadowing root could be compiled while this verifier
    read a different root's file (the re-audit's B1 source-root shadowing).
    Returns ``{module_name: verified_sha256}`` so the rebuild's compiled sources
    can be compared against the same expectations.
    """
    model, swap, math_sign_rows = meta
    ar = run_dir / 'search' / 'frontier' / 'augmented.aig'
    ir = run_dir / 'proof-source' / prefix / 'arithmetic-rows.json'
    # The saved search evidence is *mandatory*: it is the only non-editable input
    # from which the requested specification deterministically regenerates the
    # audited spec modules.  A missing ``augmented.aig``/``arithmetic-rows.json``
    # must refuse the certificate rather than silently fall back to the shared
    # imported ``FreshWord``/``FreshRow`` definitions (the re-audit's B1/B).
    if not ar.is_file():
        raise SystemExit(f'{prefix}: the saved search evidence augmented.aig is missing; '
                         f'refusing to bind the imported proof to the requested word spec')
    if not ir.is_file():
        raise SystemExit(f'{prefix}: the saved search evidence arithmetic-rows.json is missing; '
                         f'refusing to bind the imported proof to the requested word spec')
    tmp = Path(tempfile.mkdtemp(prefix='ae-regen-', dir='/tmp'))
    try:
        d = mp.prefixed_dir(tmp, prefix)
        spec_file = d / 'input-spec.json'
        spec_file.write_text(per.canonical_json() + '\n')
        cmd = [sys.executable, str(HERE / 'emit_booth_math.py'), str(ar), str(ir), str(d),
               '--input-spec', str(spec_file), '--base-module', 'FreshRawInput',
               '--base-field', 'F', '--model', model,
               '--math-sign-rows', *map(str, math_sign_rows), '--module-prefix', prefix]
        if swap:
            cmd.append('--swap-operands')
        _emitter(cmd, prefix, 'the generated word/row modules')
        _emitter([sys.executable, str(HERE / 'emit_math_join.py'), str(d / 'InputSpec.lean'),
                  '--input-spec', str(spec_file), '--fresh-input-module', 'FreshRawInput',
                  '--product-bit', str(per.result_bit), '--model', model,
                  '--module-prefix', prefix] + (['--swap-operands'] if swap else []),
                 prefix, 'the generated specification module')
        # The *on-disk* audited spec modules are the immutable reference: the
        # requested spec must regenerate them byte for byte.  Comparing against
        # the resolved proof sources (not only the editable audit-index hashes)
        # means an attacker who synchronises ``status``/manifest/index JSON and
        # deletes the search evidence cannot re-point an old proof at a new
        # specification (the re-audit's B1/B ``regen`` variant).
        resolved_roots = [Path(r).resolve() for r in roots]
        modules = ['FreshWord'] + [p.stem for p in sorted(d.glob('FreshRow*.lean'))] + ['InputSpec']
        artifacts = audit.get('proof_artifacts', {})
        expected = {}
        for name in modules:
            digest = hashlib.sha256((d / f'{name}.lean').read_bytes()).hexdigest()
            module = f'{prefix}.{name}'
            try:
                disk = find_source(module, resolved_roots)
            except AmbiguousModule as exc:
                raise SystemExit(f'{prefix}: {exc}')
            if disk is None:
                raise SystemExit(f'{prefix}: the audited spec module {module} is not present '
                                 f'under the manifest roots {resolved_roots}')
            if hashlib.sha256(disk.read_bytes()).hexdigest() != digest:
                raise SystemExit(f'{prefix}: the resolved audited {name} source {disk} was built '
                                 f'for a different specification than the requested word spec')
            if module not in artifacts:
                raise SystemExit(f'{prefix}: the audit index does not cover the spec module {name}')
            if artifacts[module].get('source_sha256') != digest:
                raise SystemExit(f'{prefix}: the audited {name} source was built for a '
                                 f'different specification than the requested word spec')
            expected[name] = digest
        return expected
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def rebuild_bit_proof(prefix, manifest, out_root, lean, lean_paths, cpus, seconds):
    """Recompile the per-bit proof from its verified on-disk sources.

    The stored per-bit olean is *not* trusted even when its recorded content hash
    matches the index: the re-audit's B1/C keeps every original olean and every
    olean hash but rewrites the spec-dependent sources (``FreshWord``,
    ``FreshRow*``, ``InputSpec``) and their index source hashes to a different
    specification, so the compiled definitions actually imported disagree with
    the on-disk sources.  ``bind_imported_sources`` has already proven the on-disk
    spec sources byte-identical to the requested spec's regeneration; recompiling
    the whole proof graph from those sources then forces the imported definitions
    to *be* the requested ones -- an old proof recompiled against a different
    operand interpretation no longer typechecks.  The fresh oleans replace the
    stored ones in the aggregate's import path.
    """
    if lean is None:
        raise SystemExit(f'{prefix}: no Lean executable supplied; cannot rebuild the imported '
                         f'proof from the verified sources')
    entry = Path(manifest['entry']).resolve()
    oleans = out_root / 'rebuild-oleans' / prefix
    logs = out_root / 'rebuild-logs' / prefix
    cmd = [sys.executable, str(HERE / 'lean_build_graph.py'), str(entry),
           '--roots', *[str(Path(r).resolve()) for r in manifest['roots']],
           '--lean', str(Path(lean).absolute()), '--oleans', str(oleans), '--logs', str(logs),
           '--audit', manifest['audit_theorem'], '--jobs', '1', '--cpus', str(cpus),
           '--seconds', str(seconds)]
    for path in lean_paths:
        cmd += ['--lean-path', str(Path(path).resolve())]
    if subprocess.run(cmd).returncode != 0:
        raise SystemExit(f'{prefix}: rebuilding the imported proof from the verified sources '
                         f'did not audit (the imported certificate disagrees with the requested '
                         f'specification)')
    index = logs / 'index.json'
    if not index.is_file():
        raise SystemExit(f'{prefix}: the rebuilt proof wrote no audit index')
    rebuild = json.loads(index.read_text())
    if not rebuild.get('independently_audited', False):
        raise SystemExit(f'{prefix}: the proof rebuilt from the verified sources was not '
                         f'independently audited')
    return oleans, rebuild


def check_rebuilt_sources(prefix, rebuild, expected):
    """The rebuild must compile *exactly* the spec sources the verifier checked.

    ``bind_imported_sources`` resolved and verified each spec-dependent module
    against the requested spec's regeneration; the fresh compile records the
    sha256 of every source it actually compiled.  Requiring byte-identity ties the
    build plan to the verified source paths and content, so a shadowing root that
    the compiler would silently prefer is refused even if the duplicate-resolution
    guard were bypassed (the re-audit's B1 source-root shadowing).
    """
    artifacts = rebuild.get('proof_artifacts', {})
    for name, digest in expected.items():
        module = f'{prefix}.{name}'
        rec = artifacts.get(module)
        if not rec or rec.get('status') != 'pass' or rec.get('source_sha256') != digest:
            raise SystemExit(f'{prefix}: the rebuilt proof compiled a different {name} source '
                             f'than the verified requested specification')


def generate_request_spec(out_root, ref, per, model, swap):
    """Generate the requested-spec reference module and return its import name.

    Produced by the same emitter that generates the per-bit ``InputSpec``, but
    from the *requested* WordSpec's per-bit specification.  It lives under the
    non-colliding top-level module directory ``ReqSpec`` (so the aggregate's own
    olean directory never shadows the imported ``{ref}`` oleans) while its
    namespace stays ``AffinityEngine.{ref}.ReqInputSpec`` (selected by
    ``--module-prefix``), so the aggregate can prove the imported reference
    agrees with it (see ``req_equality``).  A requested-spec relabel that does
    not match the audited proof leaves no such proof, so the kernel audit fails.

    ``ReqInputSpec`` references the same generated operand modules
    (``FreshWord``/``FreshRow*``/``FreshRawInput``) as the imported ``InputSpec``
    (the emitters are shared by construction), so the requested operand
    *semantics* is only independent of the imported proof because
    ``bind_imported_sources`` resolves those modules through the manifest roots,
    verifies the resolved sources byte-identical to the requested spec's own
    regeneration, and ``check_rebuilt_sources`` forces the rebuild to compile
    exactly those bytes.  The shared operand definitions are therefore the
    *verified requested* ones, never an unverified imported copy.
    """
    dest = mp.dest(out_root / 'ReqSpec', 'ReqInputSpec', ref)
    dest.parent.mkdir(parents=True, exist_ok=True)
    spec_file = dest.with_suffix('.spec.json')
    spec_file.write_text(per.canonical_json() + '\n')
    cmd = [sys.executable, str(HERE / 'emit_math_join.py'), str(dest),
           '--input-spec', str(spec_file), '--fresh-input-module', 'FreshRawInput',
           '--product-bit', str(per.result_bit), '--model', model, '--module-prefix', ref]
    if swap:
        cmd.append('--swap-operands')
    _emitter(cmd, ref, 'the requested-spec reference module')
    return f'ReqSpec.{ref}.ReqInputSpec'


def generate_request_source(out_root, aig):
    """Emit a Lean module whose opaque ``source`` is the *requested* raw AIG.

    The imported ``WeightedChain.source`` is the raw circuit the per-bit proof
    was audited against.  The aggregate states its theorem about this freshly
    embedded requested circuit, and proves (``reqSourceEq``, by ``aigEq`` +
    ``aigEq_sound`` + ``native_decide``) that it is the *same* ``Aig`` as the
    imported source.  Editing an internal gate of the requested AIG therefore
    makes the ``native_decide`` equation false and the kernel audit fails, so an
    aggregate can no longer be attributed to a circuit the proof never saw (the
    re-audit's B1/A).  The bytes live in a sidecar hex file next to the module.
    """
    hex_path = out_root / 'ReqSource.hex'
    hex_path.write_text(aig.read_bytes().hex())
    dest = out_root / 'ReqSource.lean'
    dest.write_text(
        'import PacSat.Aiger\n'
        'namespace AffinityEngine.ReqSource\n'
        f'opaque source : _root_.PacSat.Aig := _root_.PacSat.fromFile (include_str "{hex_path}") #[] #[]\n'
        'end AffinityEngine.ReqSource\n')
    return 'ReqSource'


def verify_bit_evidence(run_dir, prefix, per, raw_sha, meta):
    """Bind one per-bit certificate to the requested specification before reuse.

    A per-bit certificate is only folded into the aggregate when every link in
    the chain request -> saved status -> emitted manifest -> audited index ->
    imported olean agrees with the *logic* specification.  In particular
    ``status.spec`` must re-hash to the requested per-bit spec, so editing a
    ``spec_sha256`` field can no longer re-point an old certificate (for example
    a signed-C proof) at a new specification (an unsigned-C one).  Beyond the
    editable JSON identity the *actual imported* proof dependencies are bound by
    regenerating the spec-dependent modules from the requested spec and
    requiring byte-identity with the audited sources (``bind_imported_sources``),
    and the aggregate separately proves the requested semantics equals the
    imported one in Lean (``req_equality``).  Returns ``(manifest_path,
    manifest, expected_sources)`` where ``expected_sources`` maps each verified
    spec module to the sha256 the rebuild must compile; any disagreement raises
    ``SystemExit``.
    """
    run_dir = Path(run_dir)
    status_path = run_dir / 'status.json'
    if not status_path.is_file():
        raise SystemExit(f'{prefix}: no status.json under {run_dir}')
    status = json.loads(status_path.read_text())
    if status.get('lean_end_to_end') != 'audited':
        raise SystemExit(f'{prefix}: not audited ({status.get("lean_end_to_end")})')
    if status.get('raw_sha256') != raw_sha:
        raise SystemExit(f'{prefix}: raw_sha256 disagrees with the aggregate AIG')
    if 'spec' not in status:
        raise SystemExit(f'{prefix}: the status carries no saved specification')
    # Recompute the identity from the saved status spec rather than trusting the
    # stored hash fields (the counterexample only edited those fields).
    status_spec = InputSpec.from_obj(status['spec'])
    if status_spec.canonical_json() != per.canonical_json():
        raise SystemExit(f'{prefix}: status.spec disagrees with the word spec')
    if status_spec.spec_sha256() != per.spec_sha256():
        raise SystemExit(f'{prefix}: status.spec re-hash disagrees with the word spec')
    if status_spec.spec_version != per.spec_version:
        raise SystemExit(f'{prefix}: status.spec version disagrees with the word spec')
    if status.get('spec_sha256') != per.spec_sha256():
        raise SystemExit(f'{prefix}: spec_sha256 disagrees with the word spec')
    if status.get('spec_version') != per.spec_version:
        raise SystemExit(f'{prefix}: spec_version disagrees with the word spec')
    manifest_path, manifest = find_manifest(run_dir, prefix)
    if manifest.get('audit_theorem') != status.get('audit_theorem'):
        raise SystemExit(f'{prefix}: manifest and status theorem names disagree')
    for field in ('raw_sha256', 'spec_sha256', 'spec_version'):
        if field in manifest and manifest[field] != status.get(field):
            raise SystemExit(f'{prefix}: manifest {field} disagrees with the status')
    if manifest.get('status') != 'sources_generated_not_audited':
        raise SystemExit(f'{prefix}: the manifest is not a freshly generated source index')
    if not manifest.get('entry') or not manifest.get('roots'):
        raise SystemExit(f'{prefix}: the manifest has no entry/roots')
    entry = Path(manifest['entry'])
    if not entry.is_file():
        raise SystemExit(f'{prefix}: the manifest entry {entry} is missing')
    entry_module = module_name(entry, manifest['roots'])
    theorem = str(status.get('audit_theorem', ''))
    if not theorem.startswith(f'AffinityEngine.{entry_module}.'):
        raise SystemExit(f'{prefix}: the audited theorem {theorem!r} does not belong to {entry_module}')
    # The audit index proves the imported entry module, and the installed olean
    # must be the one that index audited.
    if not status.get('lean_audit'):
        raise SystemExit(f'{prefix}: the status carries no audit index path')
    audit_path = Path(status['lean_audit'])
    if not audit_path.is_file():
        raise SystemExit(f'{prefix}: the audit index {audit_path} is missing')
    audit = json.loads(audit_path.read_text())
    if not audit.get('independently_audited'):
        raise SystemExit(f'{prefix}: the audit index is not independently audited')
    if audit.get('entry') != entry_module:
        raise SystemExit(f'{prefix}: the audit index entry disagrees with the manifest')
    artifact = audit.get('proof_artifacts', {}).get(entry_module)
    if not artifact or artifact.get('status') != 'pass':
        raise SystemExit(f'{prefix}: the audit index did not pass the entry module {entry_module}')
    if artifact.get('source_sha256') != hashlib.sha256(entry.read_bytes()).hexdigest():
        raise SystemExit(f'{prefix}: the audited source differs from the proof source on disk')
    olean = run_dir / 'oleans' / Path(*entry_module.split('.')).with_suffix('.olean')
    if not olean.is_file():
        raise SystemExit(f'{prefix}: the audited olean {olean} is missing')
    # Existence is not enough: the imported olean must be the *content* the
    # independent audit compiled, so a swapped/stale olean at the same path is
    # refused.  The audit index records the compiled object's sha256.
    recorded_olean = artifact.get('olean_sha256')
    if not recorded_olean:
        raise SystemExit(f'{prefix}: the audit index did not record the compiled olean hash; '
                         f'the certificate predates olean-content binding')
    if hashlib.sha256(olean.read_bytes()).hexdigest() != recorded_olean:
        raise SystemExit(f'{prefix}: the compiled olean on disk is not the one the audit index recorded')
    expected = bind_imported_sources(run_dir, prefix, per, meta, audit, manifest['roots'])
    return manifest_path, manifest, expected


def ref_equality(prefix, ref, top_ref, spec, ref_leaf='InputSpec'):
    """Unsigned per-bit reference equality (``InputSpec.{product,result}``).

    Contiguous operands unfold to ``inputNat`` reads; a sparse/fixed operand
    unfolds ``wordOf`` and rewrites each ``F.denote i l`` back to ``i l`` (the
    operand bits are primary inputs or 0/1 constants).  ``ref_leaf`` selects the
    module the ``ref`` side is read from: the whole-word aggregate points the
    reference at the freshly generated requested-spec module (``ReqInputSpec``)
    rather than the imported one, so the transported statement is stated in the
    requested semantics.
    """
    names = ['product'] + (['addend'] if top_ref == 'result' else [])
    unfold = [f'AffinityEngine.{prefix}.InputSpec.{top_ref}',
              f'AffinityEngine.{ref}.{ref_leaf}.{top_ref}']
    for n in names:
        unfold.append(f'AffinityEngine.{prefix}.InputSpec.{n}')
        unfold.append(f'AffinityEngine.{ref}.{ref_leaf}.{n}')
    sparse = any(bit.kind == 'const' for op in spec.operands() for bit in op.bits) \
        or any(not operand_is_contiguous(op) for op in spec.operands())
    if not sparse:
        unfold.append(f'AffinityEngine.{prefix}.FreshWord.inputNat')
        unfold.append(f'AffinityEngine.{ref}.FreshWord.inputNat')
        return (f'private theorem refEq{prefix} (i : Nat → Bool) :\n'
                f'    AffinityEngine.{prefix}.InputSpec.{top_ref} i = '
                f'AffinityEngine.{ref}.{ref_leaf}.{top_ref} i := by\n'
                f'  simp only [{", ".join(unfold)}]\n')
    lits = sorted({l for op in spec.operands() for l in operand_literals(op) if l > 1})
    for p, leaf in ((prefix, 'InputSpec'), (ref, ref_leaf)):
        unfold += [f'AffinityEngine.{p}.FreshWord.wordOf',
                   f'AffinityEngine.{p}.FreshWord.inputNat']
        # ``emit_math_join`` only defines ``cNat`` when an addend is present, so
        # an unsigned fixed/sparse word *without* C must never unfold it.
        if spec.c is not None:
            unfold.append(f'AffinityEngine.{p}.{leaf}.cNat')
    shared = ['AffinityEngine.FreshBoothBase.wh', 'AffinityEngine.FreshBoothBase.val',
              'Aig.denote_zero', 'Aig.denote_one', 'List.map_cons', 'List.map_nil']
    pi = [f'AffinityEngine.{p}.FreshWord.pi i {l} (by decide) (by decide) (by decide)'
          for p in (prefix, ref) for l in lits]
    body = ',\n    '.join(unfold + shared + pi)
    # With an addend the sparse goal keeps a residual arithmetic component, so
    # ``ring`` is required (this path is byte-compatible with the pre-M4 emitter).
    # Without an addend ``simp`` already closes the goal, where a bare ``ring``
    # would fail with "No goals to be solved"; ``try ring`` covers both.
    finish = '  ring\n' if spec.c is not None else '  try ring\n'
    return (f'private theorem refEq{prefix} (i : Nat → Bool) :\n'
            f'    AffinityEngine.{prefix}.InputSpec.{top_ref} i = '
            f'AffinityEngine.{ref}.{ref_leaf}.{top_ref} i := by\n'
            f'  simp only [\n    {body}]\n'
            f'{finish}')


def _pi_facts(prefix, lits):
    return [f'AffinityEngine.{prefix}.FreshWord.pi i {l} (by decide) (by decide) (by decide)'
            for l in lits if l > 1]


READ_GETD_CONGR = '''private theorem read_getD_congr (f g : Nat → Bool) (ls : List Nat)
    (hm : ls.map f = ls.map g) (h0 : f 0 = g 0) :
    ∀ k, f (ls.getD k 0) = g (ls.getD k 0) := by
  induction ls with
  | nil => intro k; simpa using h0
  | cons l ls ih =>
    have hp : f l = g l ∧ ls.map f = ls.map g := List.cons.inj hm
    intro k
    cases k with
    | zero => simpa only [List.getD_cons_zero] using hp.1
    | succ k => simpa only [List.getD_cons_succ] using ih hp.2 k
'''


def signed_aInput_eq(prefix, ref, spec, swap):
    """``Bit{prefix}.aInput = Bit{ref}.aInput`` as functions.

    For a contiguous recoder both readers have the identical ``i``-based body.
    For a sparse/fixed recoder the reader is ``F.denote i (recoderLits.getD k 0)``
    with a *variable* index; rather than simplify that index (impossible), we
    prove the two evaluated *literal lists* agree under the ``pi``/const facts and
    lift the equality through ``getD`` (``read_getD_congr``).
    """
    recoder, _ = operand_roles(spec, swap)
    nr = recoder.width
    if operand_is_contiguous(recoder):
        return (f'private theorem aInputEq{prefix} (i : Nat → Bool) :\n'
                f'    AffinityEngine.{prefix}.FreshWord.aInput i = '
                f'AffinityEngine.{ref}.FreshWord.aInput i := by\n'
                f'  funext k\n'
                f'  simp only [AffinityEngine.{prefix}.FreshWord.aInput, '
                f'AffinityEngine.{ref}.FreshWord.aInput]\n'
                f'  split_ifs <;> rfl\n')
    lits = sorted({l for l in operand_literals(recoder) if l > 1})
    facts = _pi_facts(prefix, lits) + _pi_facts(ref, lits)
    fact_list = ',\n      '.join(facts)
    p = f'AffinityEngine.{prefix}.FreshWord'
    r = f'AffinityEngine.{ref}.FreshWord'
    if recoder.signed:
        tail = (f'  funext k\n'
                f'  by_cases hk : k < {nr}\n'
                f'  · simp only [{p}.aInput, {r}.aInput, hk, if_true]\n'
                f'    rw [hrec]\n'
                f'    exact hd k\n'
                f'  · simp only [{p}.aInput, {r}.aInput, hk, if_false]\n'
                f'    rw [hrec]\n'
                f'    exact hd ({nr} - 1)\n')
    else:
        # An *unsigned* sparse recoder reads ``F.denote i (recoderLits.getD k 0)``
        # for every k (there is no sign-extension branch), so the read agrees at
        # the same ``k``, never at ``nr - 1``.
        tail = (f'  funext k\n'
                f'  simp only [{p}.aInput, {r}.aInput]\n'
                f'  rw [hrec]\n'
                f'  exact hd k\n')
    return (f'private theorem aInputEq{prefix} (i : Nat → Bool) :\n'
            f'    {p}.aInput i = {r}.aInput i := by\n'
            f'  have hrec : {r}.recoderLits = {p}.recoderLits := by decide\n'
            f'  have hm : {p}.recoderLits.map ({p}.F.denote i) = '
            f'{p}.recoderLits.map ({r}.F.denote i) := by\n'
            f'    simp only [{p}.recoderLits, List.map_cons, List.map_nil,\n'
            f'      Aig.denote_zero, Aig.denote_one,\n      {fact_list}]\n'
            f'  have hd := read_getD_congr _ _ {p}.recoderLits hm '
            f'(by simp only [Aig.denote_zero])\n'
            f'{tail}')


def signed_ref_equality(prefix, ref, spec, model, swap, with_addend,
                        top_ref='resultNat', ref_leaf='InputSpec'):
    """``resultNat`` is definitionally equal across the per-bit modules.

    The per-bit modules are generated from the same AIG with the same spec
    (only ``result_bit`` differs, which never enters ``resultNat``), so the
    model-specific right-hand sides differ only in their module prefix.  For a
    contiguous recoder this unfolds the whole signed chain down to the operand
    primary-input reads and rewrites every ``F.denote i l`` back to ``i l``.
    For a sparse/fixed recoder it instead rewrites ``aInput`` through the
    extensional ``aInputEq`` lemma (never unfolding the variable ``getD`` index).
    ``ref_leaf`` selects the ``ref`` side module, so the aggregate can transport
    each bit onto the freshly generated requested-spec semantics.
    """
    recoder, data = operand_roles(spec, swap)
    sparse = not operand_is_contiguous(recoder)
    kinds = row_kinds(model, spec, swap)
    corr_data = kinds.index('corr_data') if 'corr_data' in kinds else None
    ab_signed = spec.a.signed or spec.b.signed
    lits = sorted({l for op in spec.operands() for l in operand_literals(op) if l > 1})
    opens, unfolds, pi = [], [], []
    for p, leaf in ((prefix, 'InputSpec'), (ref, ref_leaf)):
        opens += [f'AffinityEngine.{p}.{leaf}.{top_ref}',
                  f'AffinityEngine.{p}.{leaf}.resultS',
                  f'AffinityEngine.{p}.{leaf}.productS',
                  f'AffinityEngine.{p}.FreshWord.w1']
        if ab_signed:
            opens.append(f'AffinityEngine.{p}.FreshWord.wRec')
        if corr_data is not None:
            opens += [f'AffinityEngine.{p}.FreshRow{corr_data}.control',
                      f'AffinityEngine.{p}.FreshRow{corr_data}.ctlLit']
        if with_addend:
            opens += [f'AffinityEngine.{p}.{leaf}.addendS',
                      f'AffinityEngine.{p}.{leaf}.cLinear',
                      f'AffinityEngine.{p}.{leaf}.cNat']
        if not sparse:
            unfolds.append(f'AffinityEngine.{p}.FreshWord.aInput')
        for l in lits:
            pi.append(f'AffinityEngine.{p}.FreshWord.pi i {l} '
                      '(by decide) (by decide) (by decide)')
    shared = ['AffinityEngine.FiniteMux.QuadLit.read',
              'AffinityEngine.SignedArithmetic.codeNeg',
              'AffinityEngine.FreshBoothBase.wh',
              'AffinityEngine.FreshBoothBase.val',
              'AffinityEngine.FreshBoothBase.bi',
              'Aig.denote_zero', 'Aig.denote_one',
              'List.map_cons', 'List.map_nil']
    if with_addend:
        shared += ['AffinityEngine.LinearTrace.valuation',
                   'AffinityEngine.LinearTrace.eval',
                   'AffinityEngine.LinearTrace.wpSound',
                   'AffinityEngine.LinearTrace.evalAppend',
                   'AffinityEngine.FreshBoothBase.cols',
                   'AffinityEngine.WeightedTraceGeneric.total',
                   'AffinityEngine.WeightedTraceGeneric.weightAt']
    body = ',\n    '.join(opens + shared + pi)
    tail = (f'  rw [aInputEq{prefix} i]\n  all_goals ring\n' if sparse
            else f'  unfold {" ".join(unfolds)}\n  ring\n')
    return (f'private theorem refEq{prefix} (i : Nat → Bool) :\n'
            f'    AffinityEngine.{prefix}.InputSpec.{top_ref} i = '
            f'AffinityEngine.{ref}.{ref_leaf}.{top_ref} i := by\n'
            f'  simp only [\n    {body}]\n'
            f'{tail}')


def req_equality(ref, spec, model, swap, with_addend, top_ref):
    """The imported reference semantics equals the freshly generated requested one.

    The aggregate folds every per-bit proof onto ``AffinityEngine.{ref}.ReqInputSpec``
    -- the reference module freshly generated from the requested WordSpec -- and
    must prove it agrees with the *imported* ``AffinityEngine.{ref}.InputSpec``
    the per-bit proof was audited against.  Both modules share the generated
    ``FreshWord``/``FreshRow`` definitions of the reference prefix, so the
    equality is the same definitional unfolding as the cross-bit ``refEq``
    bridges (``simp``/``ring`` closes when the requested spec is the one the
    proof was built for).  A synchronised relabel that changes the requested
    signedness (or layout/model) while keeping the old proof makes the two spec
    definitions disagree, so no proof of this equality exists and the kernel
    audit fails.

    The shared operand definitions are not an ``import``-trust escape hatch:
    ``bind_imported_sources`` resolves ``FreshWord``/``FreshRow*``/``InputSpec``
    through the manifest's ordered roots (refusing a duplicate resolution),
    verifies the *resolved* sources byte-identical to the requested spec's
    regeneration, and ``check_rebuilt_sources`` makes the rebuilt proof compile
    exactly those verified bytes.  So the operand modules this equality unfolds
    are the verified requested ones -- a shadowing-root substitution cannot make
    one side read a different operand interpretation (the re-audit's B1).
    """
    if spec.any_signed():
        recoder, _ = operand_roles(spec, swap)
        kinds = row_kinds(model, spec, swap)
        corr_data = kinds.index('corr_data') if 'corr_data' in kinds else None
        ab_signed = spec.a.signed or spec.b.signed
        lits = sorted({l for op in spec.operands() for l in operand_literals(op) if l > 1})
        opens = []
        for leaf in ('InputSpec', 'ReqInputSpec'):
            opens += [f'AffinityEngine.{ref}.{leaf}.{top_ref}',
                      f'AffinityEngine.{ref}.{leaf}.resultS',
                      f'AffinityEngine.{ref}.{leaf}.productS']
            if with_addend:
                opens += [f'AffinityEngine.{ref}.{leaf}.addendS',
                          f'AffinityEngine.{ref}.{leaf}.cLinear',
                          f'AffinityEngine.{ref}.{leaf}.cNat']
        opens.append(f'AffinityEngine.{ref}.FreshWord.w1')
        if ab_signed:
            opens.append(f'AffinityEngine.{ref}.FreshWord.wRec')
        if corr_data is not None:
            opens += [f'AffinityEngine.{ref}.FreshRow{corr_data}.control',
                      f'AffinityEngine.{ref}.FreshRow{corr_data}.ctlLit']
        shared = ['AffinityEngine.FiniteMux.QuadLit.read',
                  'AffinityEngine.SignedArithmetic.codeNeg',
                  'AffinityEngine.FreshBoothBase.wh',
                  'AffinityEngine.FreshBoothBase.val',
                  'AffinityEngine.FreshBoothBase.bi',
                  'Aig.denote_zero', 'Aig.denote_one',
                  'List.map_cons', 'List.map_nil']
        if with_addend:
            shared += ['AffinityEngine.LinearTrace.valuation',
                       'AffinityEngine.LinearTrace.eval',
                       'AffinityEngine.LinearTrace.wpSound',
                       'AffinityEngine.LinearTrace.evalAppend',
                       'AffinityEngine.FreshBoothBase.cols',
                       'AffinityEngine.WeightedTraceGeneric.total',
                       'AffinityEngine.WeightedTraceGeneric.weightAt']
        pi = [f'AffinityEngine.{ref}.FreshWord.pi i {l} '
              '(by decide) (by decide) (by decide)' for l in lits]
        body = ',\n    '.join(opens + shared + pi)
    else:
        names = ['product'] + (['addend'] if top_ref == 'result' else [])
        unfold = []
        for leaf in ('InputSpec', 'ReqInputSpec'):
            unfold.append(f'AffinityEngine.{ref}.{leaf}.{top_ref}')
            for n in names:
                unfold.append(f'AffinityEngine.{ref}.{leaf}.{n}')
        sparse = any(bit.kind == 'const' for op in spec.operands() for bit in op.bits) \
            or any(not operand_is_contiguous(op) for op in spec.operands())
        pi = []
        if sparse:
            lits = sorted({l for op in spec.operands() for l in operand_literals(op) if l > 1})
            unfold += [f'AffinityEngine.{ref}.FreshWord.wordOf',
                       f'AffinityEngine.{ref}.FreshWord.inputNat']
            for leaf in ('InputSpec', 'ReqInputSpec'):
                if spec.c is not None:
                    unfold.append(f'AffinityEngine.{ref}.{leaf}.cNat')
            unfold += ['AffinityEngine.FreshBoothBase.wh', 'AffinityEngine.FreshBoothBase.val',
                       'Aig.denote_zero', 'Aig.denote_one',
                       'List.map_cons', 'List.map_nil']
            pi = [f'AffinityEngine.{ref}.FreshWord.pi i {l} '
                  '(by decide) (by decide) (by decide)' for l in lits]
        else:
            unfold.append(f'AffinityEngine.{ref}.FreshWord.inputNat')
        body = ',\n    '.join(unfold + pi)
    return (f'private theorem reqEq (i : Nat → Bool) :\n'
            f'    AffinityEngine.{ref}.InputSpec.{top_ref} i = '
            f'AffinityEngine.{ref}.ReqInputSpec.{top_ref} i := by\n'
            f'  simp only [\n    {body}]\n'
            f'  try ring\n')


def bit_theorem(prefix, ref, k, order, literal, top_name, top_ref, ref_leaf):
    src = f'AffinityEngine.{prefix}.WeightedChain.source'
    refsrc = f'AffinityEngine.{ref}.WeightedChain.source'
    rhs = f'AffinityEngine.{ref}.{ref_leaf}.{top_ref} i'
    if prefix == ref:
        ref_line = '  rw [reqEq i] at d\n'
    else:
        ref_line = f'  rw [refEq{prefix} i] at d\n'
    return (f'private theorem bit{k} (i : Nat → Bool) :\n'
            f'    AffinityEngine.{ref}.WeightedChain.source.denote i {literal} =\n'
            f'      decide (({rhs} / 2^{k}) % 2 = 1) := by\n'
            f'  have h := AffinityEngine.{prefix}.End2End.{top_name} i\n'
            f'  rw [show {src}.outputs[{order}]? = some {literal} by native_decide] at h\n'
            f'  have d : {src}.denote i {literal} =\n'
            f'      decide ((AffinityEngine.{prefix}.InputSpec.{top_ref} i / 2^{k}) % 2 = 1) :=\n'
            f'    Option.some.inj h\n'
            f'{ref_line}'
            f'  exact (AffinityEngine.Original.prefixDenote\n'
            f'    (by native_decide : AffinityEngine.Original.prefixCheck {refsrc} {src} = true)\n'
            f'    i {literal} (by native_decide)).trans d\n')


def conjunction_proof(names, i):
    if len(names) == 1:
        return f'{names[0]} {i}'
    return '⟨' + f'{names[0]} {i}, ' + conjunction_proof(names[1:], i) + '⟩'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('aig', type=Path)
    p.add_argument('word_spec', type=Path)
    p.add_argument('--runs', type=Path, required=True, help='run_word output directory')
    p.add_argument('--out', type=Path, required=True, help='aggregate Lean root')
    p.add_argument('--module-prefix', default='Word')
    p.add_argument('--report', type=Path)
    p.add_argument('--lean', type=Path,
                   help='Lean executable used to recompile the imported per-bit proofs from '
                        'their verified sources (required for a sound aggregate)')
    p.add_argument('--lean-path', type=Path, action='append', default=[],
                   help='extra LEAN_PATH entries for the per-bit proof rebuild')
    p.add_argument('--cpus', type=int, default=0)
    p.add_argument('--lean-seconds', type=int, default=220)
    a = p.parse_args()
    P = mp.validated(p, a.module_prefix)
    namespace = mp.namespace('End2End', P)

    spec = load_word_spec(a.word_spec)
    n_pi, _, outputs = read(a.aig)
    spec.validate(pi_count=n_pi)
    raw_sha = hashlib.sha256(a.aig.read_bytes()).hexdigest()
    entries = spec.po_map
    ref = f'Bit{entries[0].result_bit}'

    bits = []
    signature = None
    metas = []
    for e in entries:
        prefix = f'Bit{e.result_bit}'
        run_dir = a.runs / prefix
        per = spec.per_bit(e.result_bit)
        meta = bit_meta(run_dir)
        # Bind the saved status, the per-bit manifest, the audit index, the
        # imported olean and the regenerated spec-dependent sources to the
        # requested per-bit spec *before* any rebuild directory is created, so
        # an old certificate cannot be re-pointed at a different specification
        # by editing a hash field.
        manifest_path, manifest, expected = verify_bit_evidence(run_dir, prefix, per, raw_sha, meta)
        # Recompile the whole per-bit proof from the verified on-disk sources (which
        # were just proven equal to the requested spec's regeneration) and import
        # those oleans: the stored ones are never trusted on their recorded hash
        # alone (the re-audit's B1/C source/olean separation).
        rebuilt, rebuild_index = rebuild_bit_proof(prefix, manifest, a.out, a.lean,
                                                   a.lean_path, a.cpus, a.lean_seconds)
        # The fresh compile must have compiled *exactly* the spec sources that were
        # verified against the requested regeneration (path + content), binding the
        # build plan to the verified sources (the re-audit's B1 shadowing).
        check_rebuilt_sources(prefix, rebuild_index, expected)
        status = json.loads((run_dir / 'status.json').read_text())
        sig = operand_signature(status['spec'])
        if signature is None:
            signature = sig
        elif sig != signature:
            raise SystemExit(f'{prefix}: operand specification differs from the reference bit')
        metas.append(meta)
        bits.append({'result_bit': e.result_bit, 'output_index': e.output_index,
                     'module_prefix': prefix, 'literal': outputs[e.output_index],
                     'manifest': str(manifest_path), 'roots': manifest['roots'],
                     'olean_dir': str(rebuilt),
                     **{f: status.get(f) for f in IDENTITY}})

    with_addend = spec.base.c is not None
    signed = spec.base.any_signed()
    # Validate the cross-bit model/swap agreement up front (an input-validation
    # failure, not something to discover while assembling Lean): the reference
    # re-derivation and every cross-bit bridge assume one partial-product model
    # and one Booth operand order shared by all bits.
    if any((m[0], m[1]) != (metas[0][0], metas[0][1]) for m in metas):
        raise SystemExit('whole-word aggregation needs one search model and operand swap '
                         'for every bit (pass an explicit --model); cross-model aggregation '
                         'is not audited')
    model, swap, _math_sign = metas[0]
    top_name = 'mac' if with_addend else 'mult'
    top_ref = 'resultNat' if signed else ('result' if with_addend else 'product')
    width = spec.base.result_width
    full = spec.is_full_word()
    theorem = 'wordMac' if (full and with_addend) else ('word' if full else 'conjunction')

    # The reference semantics is re-derived from *this* build's requested spec,
    # not read from the imported per-bit proof: ``ReqInputSpec`` is generated
    # under the reference module prefix from the requested WordSpec and the
    # aggregate proves the imported reference agrees with it (``reqEq``), so a
    # synchronised identity relabel that changes the requested signedness (or
    # layout/model) cannot be proved and the kernel audit fails.
    req_module = generate_request_spec(a.out, ref, spec.per_bit(entries[0].result_bit),
                                       model, swap)
    # Bind the requested *raw circuit* to the imported proof at the Lean level:
    # ``ReqSource.source`` is the requested AIG freshly embedded here, and the
    # aggregate proves (kernel-checked ``native_decide`` on the structural
    # ``aigEq``) that it is the very circuit the per-bit proofs denote.  This is
    # a content equation, not a comparison of editable JSON hash fields.
    req_source_module = generate_request_source(a.out, a.aig)
    ref_leaf = 'ReqInputSpec'
    imports = '\n'.join([f'import {b["module_prefix"]}.End2End' for b in bits]
                        + [f'import {req_module}', f'import {req_source_module}'])
    plits = ', '.join(str(b['literal']) for b in bits)
    if signed:
        recoder, _ = operand_roles(spec.base, swap)
        sparse = not operand_is_contiguous(recoder)
        head = []
        if sparse:
            head.append(READ_GETD_CONGR)
            head += [signed_aInput_eq(b['module_prefix'], ref, spec.base, swap)
                     for b in bits if b['module_prefix'] != ref]
        head += [signed_ref_equality(b['module_prefix'], ref, spec.base, model, swap,
                                     with_addend, top_ref, ref_leaf=ref_leaf)
                 for b in bits if b['module_prefix'] != ref]
        head.append(req_equality(ref, spec.base, model, swap, with_addend, top_ref))
        refeqs = '\n'.join(head)
    else:
        refeqs = '\n'.join(
            [ref_equality(b['module_prefix'], ref, top_ref, spec.base, ref_leaf=ref_leaf)
             for b in bits if b['module_prefix'] != ref]
            + [req_equality(ref, spec.base, model, swap, with_addend, top_ref)])
    bittheorems = '\n'.join(bit_theorem(b['module_prefix'], ref, b['result_bit'],
                                         b['output_index'], b['literal'], top_name, top_ref,
                                         ref_leaf)
                            for b in bits)
    rhs = f'AffinityEngine.{ref}.{ref_leaf}.{top_ref} i'
    names = [f'bit{b["result_bit"]}' for b in bits]

    if full:
        # Rewrite each pasted bit *one occurrence at a time* rather than with a
        # set of simp rules: a degenerate word can repeat a source literal (for
        # example the two constant-zero top bits of ``fixed_unsigned(2,3,['a:1=0'])``
        # give ``poLits = [12,14,16,0,0]``), and both ``simp`` and ``rw`` would
        # then apply one bit's equation to both positions, so the assembled list
        # could not match ``mod_pow_eq_wordOfBits``.  ``nth_rewrite 1`` consumes
        # the leftmost remaining occurrence each step, which is exactly position
        # ``k`` once positions ``0..k-1`` are rewritten.
        rewrites = '\n  '.join(f'nth_rewrite 1 [{n} i]' for n in names)
        body = f'''theorem {theorem} (i : Nat → Bool) :
    outputWord reqSource poLits i = ({rhs}) % 2^{width} := by
  rw [reqSourceEq]
  rw [outputWord]
  simp only [poLits, List.map_cons, List.map_nil]
  {rewrites}
  exact mod_pow_eq_wordOfBits ({rhs}) {width}

#print axioms {theorem}
'''
    else:
        conj = ' ∧\n'.join(
            f'    (reqSource.denote i {b["literal"]} = decide ((({rhs}) / 2^{b["result_bit"]}) % 2 = 1))'
            for b in bits)
        body = f'''theorem conjunction (i : Nat → Bool) :
{conj} := by
  rw [reqSourceEq]
  exact {conjunction_proof(names, "i")}

#print axioms conjunction
'''

    # The aggregate's trusted references are rewritten to their absolute
    # ``_root_`` names so an imported declaration cannot shadow them by name
    # resolution (the re-audit's B1 namespace shadowing), and a compile-time
    # environment guard rejects any foreign declaration smuggled under the
    # aggregate's own module prefix.
    # With an explicit module prefix the guard rejects any foreign declaration
    # under ``AffinityEngine.<P>`` (the aggregate module's whole parent, which no
    # genuine per-bit/requested module declares in).  With the empty prefix that
    # would include the foundation, so the guard is narrowed to the aggregate's
    # own ``AffinityEngine.End2End`` namespace (root-qualification still covers the
    # parent-level shadowing that the narrower guard does not see).
    guard_root = f'AffinityEngine.{P}' if P else namespace
    expected = ', '.join(f'`{namespace}.{n}'
                         for n in ('source', 'reqSource', 'poLits', 'reqSourceEq', theorem))
    guard = f'run_cmd _root_.aeGuardAggregateNamespace `{guard_root} [{expected}]\n'
    inner = _root_qualify(f'''abbrev source := AffinityEngine.{ref}.WeightedChain.source
abbrev reqSource := ReqSource.source
def poLits : List Nat := [{plits}]

-- The requested raw AIG must be the imported proof's circuit, proved in Lean.
theorem reqSourceEq : reqSource = source := aigEq_sound (by native_decide)

{refeqs}{bittheorems}
{body}''')
    source = f'''{imports}
import WordAggregation
open PacSat AffinityEngine.FreeCutTruth
open AffinityEngine.WordAggregation
{AGGREGATE_NAMESPACE_GUARD}
namespace {namespace}
set_option maxRecDepth 60000

{inner}
{guard}end {namespace}
'''
    dest = mp.dest(a.out, 'End2End', P)
    dest.write_text(source)

    # The aggregate compiles only itself; the independently audited per-bit
    # modules are supplied as oleans on the Lean path.
    roots = [str(a.out.resolve())]
    olean_dirs = [b['olean_dir'] for b in bits]
    desc = {
        'claim': spec.claim(), 'full_word': full,
        'aggregate_theorem': f'{namespace}.{theorem}',
        'entry': str(dest), 'roots': roots, 'olean_dirs': olean_dirs, 'spec': spec.obj(),
        'word_sha256': spec.word_sha256(), 'raw_sha256': raw_sha,
        'bits': bits, 'status': 'sources_generated_not_audited',
    }
    report = a.report or (a.out / 'word-aggregate-manifest.json')
    Path(report).write_text(json.dumps(desc, indent=2) + '\n')
    print(json.dumps({k: desc[k] for k in ('claim', 'aggregate_theorem', 'entry')}, indent=2))


if __name__ == '__main__':
    main()
