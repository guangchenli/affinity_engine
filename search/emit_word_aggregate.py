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
from pathlib import Path

from aigio import read
from input_spec import (InputSpec, operand_literals, operand_roles,
                        operand_is_contiguous)
from partial_product_model import row_kinds
import module_prefix as mp
from word_spec import load_word_spec

IDENTITY = ('raw_sha256', 'spec_sha256', 'spec_version')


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
    """The search's ``(model, swap, math_sign_rows)`` for one proven bit."""
    path = run_dir / 'search' / 'frontier' / 'summary.json'
    if not path.is_file():
        return ('radix8', False, ())
    summary = json.loads(path.read_text())
    return (summary.get('model', 'radix8'), bool(summary.get('swap_operands', False)),
            tuple(summary.get('math_sign_rows', [])))


def module_name(entry, roots):
    """The generated module name of ``entry`` relative to one of the manifest roots."""
    entry = Path(entry).resolve()
    for root in roots:
        root = Path(root).resolve()
        if entry.is_relative_to(root):
            return '.'.join(entry.relative_to(root).with_suffix('').parts)
    raise SystemExit(f'{entry} is outside the manifest roots {roots}')


def verify_bit_evidence(run_dir, prefix, per, raw_sha):
    """Bind one per-bit certificate to the requested specification before reuse.

    A per-bit certificate is only folded into the aggregate when every link in
    the chain request -> saved status -> emitted manifest -> audited index ->
    imported olean agrees with the *logic* specification.  In particular
    ``status.spec`` must re-hash to the requested per-bit spec, so editing a
    ``spec_sha256`` field can no longer re-point an old certificate (for example
    a signed-C proof) at a new specification (an unsigned-C one).  Returns
    ``(manifest_path, manifest)``; any disagreement raises ``SystemExit``.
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
    return manifest_path, manifest


def ref_equality(prefix, ref, top_ref, spec):
    """Unsigned per-bit reference equality (``InputSpec.{product,result}``).

    Contiguous operands unfold to ``inputNat`` reads; a sparse/fixed operand
    unfolds ``wordOf`` and rewrites each ``F.denote i l`` back to ``i l`` (the
    operand bits are primary inputs or 0/1 constants).
    """
    names = ['product'] + (['addend'] if top_ref == 'result' else [])
    unfold = [f'AffinityEngine.{prefix}.InputSpec.{top_ref}',
              f'AffinityEngine.{ref}.InputSpec.{top_ref}']
    for n in names:
        unfold.append(f'AffinityEngine.{prefix}.InputSpec.{n}')
        unfold.append(f'AffinityEngine.{ref}.InputSpec.{n}')
    sparse = any(bit.kind == 'const' for op in spec.operands() for bit in op.bits) \
        or any(not operand_is_contiguous(op) for op in spec.operands())
    if not sparse:
        unfold.append(f'AffinityEngine.{prefix}.FreshWord.inputNat')
        unfold.append(f'AffinityEngine.{ref}.FreshWord.inputNat')
        return (f'private theorem refEq{prefix} (i : Nat → Bool) :\n'
                f'    AffinityEngine.{prefix}.InputSpec.{top_ref} i = '
                f'AffinityEngine.{ref}.InputSpec.{top_ref} i := by\n'
                f'  simp only [{", ".join(unfold)}]\n')
    lits = sorted({l for op in spec.operands() for l in operand_literals(op) if l > 1})
    for p in (prefix, ref):
        unfold += [f'AffinityEngine.{p}.FreshWord.wordOf',
                   f'AffinityEngine.{p}.FreshWord.inputNat']
        # ``emit_math_join`` only defines ``cNat`` when an addend is present, so
        # an unsigned fixed/sparse word *without* C must never unfold it.
        if spec.c is not None:
            unfold.append(f'AffinityEngine.{p}.InputSpec.cNat')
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
            f'AffinityEngine.{ref}.InputSpec.{top_ref} i := by\n'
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


def signed_ref_equality(prefix, ref, spec, model, swap, with_addend, top_ref='resultNat'):
    """``resultNat`` is definitionally equal across the per-bit modules.

    The per-bit modules are generated from the same AIG with the same spec
    (only ``result_bit`` differs, which never enters ``resultNat``), so the
    model-specific right-hand sides differ only in their module prefix.  For a
    contiguous recoder this unfolds the whole signed chain down to the operand
    primary-input reads and rewrites every ``F.denote i l`` back to ``i l``.
    For a sparse/fixed recoder it instead rewrites ``aInput`` through the
    extensional ``aInputEq`` lemma (never unfolding the variable ``getD`` index).
    """
    recoder, data = operand_roles(spec, swap)
    sparse = not operand_is_contiguous(recoder)
    kinds = row_kinds(model, spec, swap)
    corr_data = kinds.index('corr_data') if 'corr_data' in kinds else None
    ab_signed = spec.a.signed or spec.b.signed
    lits = sorted({l for op in spec.operands() for l in operand_literals(op) if l > 1})
    opens, unfolds, pi = [], [], []
    for p in (prefix, ref):
        opens += [f'AffinityEngine.{p}.InputSpec.{top_ref}',
                  f'AffinityEngine.{p}.InputSpec.resultS',
                  f'AffinityEngine.{p}.InputSpec.productS',
                  f'AffinityEngine.{p}.FreshWord.w1']
        if ab_signed:
            opens.append(f'AffinityEngine.{p}.FreshWord.wRec')
        if corr_data is not None:
            opens += [f'AffinityEngine.{p}.FreshRow{corr_data}.control',
                      f'AffinityEngine.{p}.FreshRow{corr_data}.ctlLit']
        if with_addend:
            opens += [f'AffinityEngine.{p}.InputSpec.addendS',
                      f'AffinityEngine.{p}.InputSpec.cLinear',
                      f'AffinityEngine.{p}.InputSpec.cNat']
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
            f'AffinityEngine.{ref}.InputSpec.{top_ref} i := by\n'
            f'  simp only [\n    {body}]\n'
            f'{tail}')


def bit_theorem(prefix, ref, k, order, literal, top_name, top_ref):
    src = f'AffinityEngine.{prefix}.WeightedChain.source'
    refsrc = f'AffinityEngine.{ref}.WeightedChain.source'
    rhs = f'AffinityEngine.{ref}.InputSpec.{top_ref} i'
    ref_line = f'  rw [refEq{prefix} i] at d\n' if prefix != ref else ''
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
        # Bind the saved status, the per-bit manifest, the audit index and the
        # imported olean to the requested per-bit spec *before* any rebuild
        # directory is created, so an old certificate cannot be re-pointed at a
        # different specification by editing a hash field.
        manifest_path, manifest = verify_bit_evidence(run_dir, prefix, per, raw_sha)
        status = json.loads((run_dir / 'status.json').read_text())
        sig = operand_signature(status['spec'])
        if signature is None:
            signature = sig
        elif sig != signature:
            raise SystemExit(f'{prefix}: operand specification differs from the reference bit')
        here = bit_meta(run_dir)
        metas.append(here)
        bits.append({'result_bit': e.result_bit, 'output_index': e.output_index,
                     'module_prefix': prefix, 'literal': outputs[e.output_index],
                     'manifest': str(manifest_path), 'roots': manifest['roots'],
                     'olean_dir': str(run_dir / 'oleans'),
                     **{f: status.get(f) for f in IDENTITY}})

    with_addend = spec.base.c is not None
    signed = spec.base.any_signed()
    if signed and any(m != metas[0] for m in metas):
        raise SystemExit('signed whole-word aggregation needs one search model/swap for '
                         'every bit (pass an explicit --model); cross-model aggregation is '
                         'not audited yet')
    model, swap, _math_sign = metas[0]
    top_name = 'mac' if with_addend else 'mult'
    top_ref = 'resultNat' if signed else ('result' if with_addend else 'product')
    width = spec.base.result_width
    full = spec.is_full_word()
    theorem = 'wordMac' if (full and with_addend) else ('word' if full else 'conjunction')

    imports = '\n'.join(f'import {b["module_prefix"]}.End2End' for b in bits)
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
                                     with_addend, top_ref)
                 for b in bits if b['module_prefix'] != ref]
        refeqs = '\n'.join(head)
    else:
        refeqs = '\n'.join(ref_equality(b['module_prefix'], ref, top_ref, spec.base)
                           for b in bits if b['module_prefix'] != ref)
    bittheorems = '\n'.join(bit_theorem(b['module_prefix'], ref, b['result_bit'],
                                        b['output_index'], b['literal'], top_name, top_ref)
                            for b in bits)
    rhs = f'AffinityEngine.{ref}.InputSpec.{top_ref} i'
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
    outputWord source poLits i = ({rhs}) % 2^{width} := by
  rw [outputWord]
  simp only [poLits, List.map_cons, List.map_nil]
  {rewrites}
  exact mod_pow_eq_wordOfBits ({rhs}) {width}

#print axioms {theorem}
'''
    else:
        conj = ' ∧\n'.join(
            f'    (source.denote i {b["literal"]} = decide ((({rhs}) / 2^{b["result_bit"]}) % 2 = 1))'
            for b in bits)
        body = f'''theorem conjunction (i : Nat → Bool) :
{conj} := by
  exact {conjunction_proof(names, "i")}

#print axioms conjunction
'''

    source = f'''{imports}
import WordAggregation
open PacSat AffinityEngine.FreeCutTruth
open AffinityEngine.WordAggregation
namespace {namespace}
set_option maxRecDepth 60000

abbrev source := AffinityEngine.{ref}.WeightedChain.source
def poLits : List Nat := [{plits}]

{refeqs}{bittheorems}
{body}
end {namespace}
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
