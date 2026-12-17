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


def ref_equality(prefix, ref, top_ref):
    names = ['product'] + (['addend'] if top_ref == 'result' else [])
    unfold = [f'AffinityEngine.{prefix}.InputSpec.{top_ref}',
              f'AffinityEngine.{ref}.InputSpec.{top_ref}']
    for n in names:
        unfold.append(f'AffinityEngine.{prefix}.InputSpec.{n}')
        unfold.append(f'AffinityEngine.{ref}.InputSpec.{n}')
    unfold.append(f'AffinityEngine.{prefix}.FreshWord.inputNat')
    unfold.append(f'AffinityEngine.{ref}.FreshWord.inputNat')
    return (f'private theorem refEq{prefix} (i : Nat → Bool) :\n'
            f'    AffinityEngine.{prefix}.InputSpec.{top_ref} i = '
            f'AffinityEngine.{ref}.InputSpec.{top_ref} i := by\n'
            f'  simp only [{", ".join(unfold)}]\n')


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
    for e in entries:
        prefix = f'Bit{e.result_bit}'
        run_dir = a.runs / prefix
        status = json.loads((run_dir / 'status.json').read_text())
        if status.get('lean_end_to_end') != 'audited':
            raise SystemExit(f'{prefix}: not audited ({status.get("lean_end_to_end")})')
        if status['raw_sha256'] != raw_sha:
            raise SystemExit(f'{prefix}: raw_sha256 disagrees with the aggregate AIG')
        if status['spec_sha256'] != spec.per_bit(e.result_bit).spec_sha256():
            raise SystemExit(f'{prefix}: spec_sha256 disagrees with the word spec')
        sig = operand_signature(status['spec'])
        if signature is None:
            signature = sig
        elif sig != signature:
            raise SystemExit(f'{prefix}: operand specification differs from the reference bit')
        manifest_path, manifest = find_manifest(run_dir, prefix)
        bits.append({'result_bit': e.result_bit, 'output_index': e.output_index,
                     'module_prefix': prefix, 'literal': outputs[e.output_index],
                     'manifest': str(manifest_path), 'roots': manifest['roots'],
                     'olean_dir': str(run_dir / 'oleans'),
                     **{f: status.get(f) for f in IDENTITY}})

    with_addend = spec.base.c is not None
    top_name = 'mac' if with_addend else 'mult'
    top_ref = 'result' if with_addend else 'product'
    width = spec.base.result_width
    full = spec.is_full_word()
    theorem = 'wordMac' if (full and with_addend) else ('word' if full else 'conjunction')

    imports = '\n'.join(f'import {b["module_prefix"]}.End2End' for b in bits)
    plits = ', '.join(str(b['literal']) for b in bits)
    refeqs = '\n'.join(ref_equality(b['module_prefix'], ref, top_ref)
                       for b in bits if b['module_prefix'] != ref)
    bittheorems = '\n'.join(bit_theorem(b['module_prefix'], ref, b['result_bit'],
                                        b['output_index'], b['literal'], top_name, top_ref)
                            for b in bits)
    rhs = f'AffinityEngine.{ref}.InputSpec.{top_ref} i'
    names = [f'bit{b["result_bit"]}' for b in bits]

    if full:
        body = f'''theorem {theorem} (i : Nat → Bool) :
    outputWord source poLits i = ({rhs}) % 2^{width} := by
  rw [outputWord]
  simp only [poLits, List.map_cons, List.map_nil, {", ".join(names)}]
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
