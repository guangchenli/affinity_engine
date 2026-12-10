#!/usr/bin/env python3
"""Kernel replay of freshly discovered Booth aliases' weighted compressor frontier."""
import argparse,json
from pathlib import Path
from aigio import read
from emit_booth_math import array,ast
from partial_product_model import STRIDE

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('original',type=Path);p.add_argument('frontier_dir',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    out=a.out.resolve();out.parent.mkdir(parents=True,exist_ok=True)
    d=a.frontier_dir.resolve()
    rawHex=out.parent/'fresh-source.hex';rawHex.write_text(a.original.read_bytes().hex())
    ar=d/'augmented.aig';h=out.parent/'fresh-augmented.hex';h.write_text(ar.read_bytes().hex())
    n,G,O=read(ar);nr,g0,p0=read(a.original)
    assert n==nr and G[:len(g0)]==g0
    m=json.loads((d/'summary.json').read_text()); width=m['product_bit']+1
    stride=STRIDE[m.get('model','radix8')]
    rows=json.loads((d/'row-aliases.json').read_text());ints=json.loads((d/'compressors.json').read_text())
    ws=json.loads((d/'weighted-frontiers.json').read_text())
    orig=[]
    for j,row in enumerate(rows):
        k=stride*j; sign=row['sign']; bits=row['reference_bits']; alt=dict(row['aliases'])
        if k>=width:break
        if sign:orig.append((k,sign))
        for col in range(k,width):
            d0=col-k
            l=alt.get(bits[d0],bits[d0]) if d0<len(bits)else sign
            if l:orig.append((col,l))
    # The standalone addend joins the frontier after compression; mirror it in
    # the start/finish tokens so the compressor replay and the modular frontier
    # stay consistent.
    na,nb=m['input_widths']; nc=m.get('c_width',0)
    for k in range(min(nc,width)):
        orig.append((k,2*(na+nb+k+1)))
    active=orig[:]
    skeleton=[];moves=[]
    for item in ints['steps']:
        x=item['consumed']
        assert len(x)<=3 and len(item['carry_terms'])==1
        b=item['column'];s=item['sum'];c=item['carry_terms'][0]
        p=(x+[0,0,0])[:3]
        moves.append((len(skeleton),b))
        skeleton.append(f'⟨{array(p)}, {s}, {c}, {ast(n,G,p,s)[0]}, {ast(n,G,p,c)[0]}⟩')
        for l in x:
            if l:active.remove((b,l))
        active[0:0]=[(b,s),(b+1,c)]
    frontier=[(j,l) for j,l,m in ws['after'] for _ in range(m)]
    name=out.stem
    s=f'''import ModularWeights
import CarryArithmetic
open PacSat AffinityEngine.FreeCutTruth AffinityEngine.Original AffinityEngine.WeightedTraceGeneric
open AffinityEngine.CarryArithmetic AffinityEngine.ModularWeights
namespace AffinityEngine.{name}
set_option maxHeartbeats 0
set_option maxRecDepth 100000
opaque source : Aig := fromFile (include_str "{rawHex}") #[] #[]
opaque F : Aig := fromFile (include_str "{h}") #[] #[]
def rows : List Row := [
  {(", "+chr(10)+"  ").join(skeleton)}
]
def moves : List Move := {moves}
def start : List Term := {orig}
def finish : List Term := {active}
def frontier : List Term := {frontier}
theorem extendsRaw : prefixCheck source F = true := by native_decide
theorem rowChecks : rows.all (Row.check F) = true := by native_decide
theorem moveChecks : replay rows moves start = some finish := by native_decide
theorem exactMoves (i : Nat → Bool) : total F i start = total F i finish :=
  replaySound F rows (fun r hr => List.all_eq_true.mp rowChecks r hr) i moves start finish moveChecks
theorem modulo (i : Nat → Bool) : total F i start % {1<<width} = total F i frontier % {1<<width} := by
  rw [exactMoves i]
  exact totalMod F i {1<<width} finish frontier (by native_decide)
#print axioms modulo
end AffinityEngine.{name}
'''
    out.write_text(s)

if __name__=='__main__':main()
