#!/usr/bin/env python3
"""Kernel replay of freshly discovered Booth aliases' weighted compressor frontier.

Each compressor step is emitted as an ``AffineFrontier.Rel``: the frontier
tokens it consumes (the arithmetic operands) are listed separately from the
verification leaves (primary inputs). For the common case the operands form a
structural cut, so the sum and carry are expressed directly over them; when
synthesis has reassociated the partial products, the tokens and outputs are
instead expanded to the operand primary inputs and the full-adder relation is
checked by exhaustive truth table over those leaves.
"""
import argparse,json
from pathlib import Path
from aigio import read
from emit_booth_math import array,ast
from partial_product_model import STRIDE
import module_prefix as mp


def supports(n, gates):
    """Primary-input support of every literal (indexed by literal // 2)."""
    sup=[set()]+[{2*j} for j in range(1,n+1)]
    for i,(a,b) in enumerate(gates,n+1):
        sup.append(sup[a//2]|sup[b//2])
    return sup


def step_row(n,G,sup,consumed,s,c):
    """The pins, term list and sum/carry expressions of one compressor step."""
    operands=list(consumed)
    try:
        sum_expr=ast(n,G,operands,s)[0]
        carry_expr=ast(n,G,operands,c)[0]
    except (AssertionError,ValueError):
        leaves=sorted(set().union(*(sup[l//2] for l in [*operands,s,c])))
        terms=[(l,ast(n,G,leaves,l)[0]) for l in operands]
        sum_expr=ast(n,G,leaves,s)[0]
        carry_expr=ast(n,G,leaves,c)[0]
        return array(leaves),terms,sum_expr,carry_expr
    terms=[(l,f'(.arg {k})') for k,l in enumerate(operands)]
    return array(operands),terms,sum_expr,carry_expr


def fmt_terms(terms):
    return '['+', '.join(f'({l}, {e})' for l,e in terms)+']'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('original',type=Path);p.add_argument('frontier_dir',type=Path)
    p.add_argument('out',type=Path)
    mp.add_argument(p)
    a=p.parse_args();P=mp.validated(p,a.module_prefix)
    out=a.out.resolve();out.parent.mkdir(parents=True,exist_ok=True)
    d=a.frontier_dir.resolve()
    rawHex=out.parent/'fresh-source.hex';rawHex.write_text(a.original.read_bytes().hex())
    ar=d/'augmented.aig';h=out.parent/'fresh-augmented.hex';h.write_text(ar.read_bytes().hex())
    n,G,O=read(ar);nr,g0,p0=read(a.original)
    assert n==nr and G[:len(g0)]==g0
    m=json.loads((d/'summary.json').read_text()); width=m['product_bit']+1
    model=m.get('model','radix8')
    if 'spec' in m:
        from input_spec import InputSpec
        spec=InputSpec.from_obj(m['spec'])
    else:
        from input_spec import legacy_unsigned, mac_unsigned
        nw,nbw=m['input_widths'];ncw=m.get('c_width',0)
        spec=mac_unsigned(nw,nbw,ncw,0,0) if ncw else legacy_unsigned(nw,nbw,0,0)
    from partial_product_model import row_layout
    shifts=row_layout(model,spec,m.get('swap_operands',False))
    rows=json.loads((d/'row-aliases.json').read_text());ints=json.loads((d/'compressors.json').read_text())
    ws=json.loads((d/'weighted-frontiers.json').read_text())
    sup=supports(n,G)
    orig=[]
    # The recorded rows are keyed by their *real* row ID, not by list position:
    # a signed correction row may be omitted while a later row is present, so
    # ``enumerate`` would read the wrong shift (and drop a contributed row).
    for row in rows:
        k=shifts[row['row']]; sign=row['sign']; bits=row['reference_bits']; alt=dict(row['aliases'])
        if k>=width:continue
        if sign:orig.append((k,sign))
        for col in range(k,width):
            d0=col-k
            l=alt.get(bits[d0],bits[d0]) if d0<len(bits)else sign
            if l:orig.append((col,l))
    # The standalone addend joins the frontier after compression; mirror it in
    # the start/finish tokens so the compressor replay and the modular frontier
    # stay consistent. Signed C reuses the same S_c = U_c - 2^nc s_c tokens the
    # search frontier built, read from the operand bit sources (not a hardcoded
    # contiguous literal), so the start list and the frontier agree exactly.
    from input_spec import signed_addend_terms
    for col,lit in signed_addend_terms(spec,width):
        orig.append((col,lit))
    active=orig[:]
    skeleton=[];moves=[];row_source=[]
    for item in ints['steps']:
        x=item['consumed']
        assert len(x)<=3 and len(item['carry_terms'])==1
        b=item['column'];s=item['sum'];c=item['carry_terms'][0]
        pins,terms,sum_expr,carry_expr=step_row(n,G,sup,x,s,c)
        moves.append((len(skeleton),b))
        skeleton.append((pins,terms,s,c))
        row_source.append(f'⟨{pins}, {fmt_terms(terms)}, {s}, {c}, {sum_expr}, {carry_expr}⟩')
        for l in x:
            if l:active.remove((b,l))
        active[0:0]=[(b,s),(b+1,c)]
    frontier=[(j,l) for j,l,m in ws['after'] for _ in range(m)]
    name=out.stem
    full=mp.namespace(name,P)
    s=f'''import ModularWeights
import CarryArithmetic
import AffineFrontier
open PacSat AffinityEngine.FreeCutTruth AffinityEngine.Original AffinityEngine.WeightedTraceGeneric
open AffinityEngine.CarryArithmetic AffinityEngine.ModularWeights AffinityEngine.AffineFrontier
namespace {full}
set_option maxHeartbeats 0
set_option maxRecDepth 100000
opaque source : Aig := fromFile (include_str "{rawHex}") #[] #[]
opaque F : Aig := fromFile (include_str "{h}") #[] #[]
def rows : List Rel := [
  {(", "+chr(10)+"  ").join(row_source)}
]
def moves : List Move := {moves}
def start : List Term := {orig}
def finish : List Term := {active}
def frontier : List Term := {frontier}
theorem extendsRaw : prefixCheck source F = true := by native_decide
theorem rowChecks : rows.all (Rel.check F) = true := by native_decide
theorem moveChecks : replay rows moves start = some finish := by native_decide
theorem exactMoves (i : Nat → Bool) : total F i start = total F i finish :=
  replaySound F rows (fun r hr => List.all_eq_true.mp rowChecks r hr) i moves start finish moveChecks
theorem modulo (i : Nat → Bool) : total F i start % {1<<width} = total F i frontier % {1<<width} := by
  rw [exactMoves i]
  exact totalMod F i {1<<width} finish frontier (by native_decide)
#print axioms modulo
end {full}
'''
    out.write_text(s)

if __name__=='__main__':main()
