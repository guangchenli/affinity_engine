#!/usr/bin/env python3
"""Check a generated terminal AIG relation against its exact carry interface."""
import argparse,json
from pathlib import Path
from aigio import Builder,read
from emit_booth_math import ast,array

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('result',type=Path);p.add_argument('frontier',type=Path)
    p.add_argument('cnf_module');p.add_argument('out',type=Path)
    a=p.parse_args()
    r=json.loads((a.result/'receipt.json').read_text())
    assert r['status']=='rup_checked'
    F=json.loads(a.frontier.read_text())
    low=[];mid=[];whole=[]
    cut=r['candidate']['cut'];d=r['window_width']-1;M=2**(d+1)
    for j,l,m in F['after']:
        whole.extend([(j,l)]*m)
        (low if j<cut else mid).extend([(j if j<cut else j-cut,l)]*m)
    filename=a.result/'graph.hex'
    graph=a.result/'terminal.aig';graph.write_bytes(bytes.fromhex(filename.read_text()))
    n,g,o=read(graph)
    src=r['orig'];target=r['expected'];bad=r['root']
    b=Builder(n);b.gates=g[:];b.canon={f:2*(n+j+1)for j,f in enumerate(g)}
    h1=b.land(src,target^1);h2=b.land(src^1,target)
    assert b.lor(h1,h2)==bad and g==b.gates
    active=[tuple(t)for t in r['normalized_terms']];ps=active[:];rows=[];moves=[]
    for w,l,m,c,s,k in r['pack_trace']:
        X=[l,m,c]
        for u in X:
            if u:active.remove((w,u))
        active[0:0]=[(w,s),(w+1,k)]
        moves.append((len(rows),w))
        rows.append(f'⟨{array(X)}, {s}, {k}, {ast(n,g,X,s)[0]}, {ast(n,g,X,k)[0]}⟩')
    mod=a.out.stem;cnf=a.cnf_module
    carry=r['candidate']['terms']
    carry=[(0,r['candidate']['offset'])]+list(map(tuple,carry))
    wc=list(enumerate(r['word']))
    wc_rows='[\n  '+',\n  '.join(rows)+'\n]'
    name=f'PowerSCA.{cnf}'
    S=f'''import {cnf}
import P63ColdSearchArithmetic
import P63ColdModularWeights
import P63ColdLinearBinding
import P63ColdPairCheck
open PacSat PowerSCA.FreeCutTruth PowerSCA.P63WeightedTraceGeneric PowerSCA.Original
open PowerSCA.P63ColdCarryArithmetic PowerSCA.ColdSearchArithmetic
open PowerSCA.P63ColdModularWeights PowerSCA.P63ColdLinearTrace PowerSCA.P63ColdLinearBinding
open PowerSCA.P63ColdPairCheck
namespace PowerSCA.{mod}
set_option maxHeartbeats 0
set_option maxRecDepth 80000
abbrev G := {name}.graph
abbrev source := {name}.original
def frontier : List Term := {whole}
def lowTokens : List Term := {low}
def midTokens : List Term := {mid}
def carryLin : Linear := {carry}
def start : List Term := {ps}
def finish : List Term := {active}
def wordTerms : List Term := {wc}
def localRows : List Row := {wc_rows}
def moves : List P63WeightedTraceGeneric.Move := {moves}

private theorem rowsOK : localRows.all (Row.check G) = true := by native_decide
private theorem route (i : Nat → Bool) : total G i start = total G i finish :=
  replaySound G localRows (fun r h => List.all_eq_true.mp rowsOK r h) i moves start finish (by native_decide)

private theorem split (i : Nat → Bool) :
  total G i frontier = total G i lowTokens + 2^{cut} * total G i midTokens := by
  have H := sameTotal G i frontier (lowTokens ++ midTokens.map (bump {cut})) (by native_decide)
  rw [H,totalAppend,totalShift]

private theorem rawWord (i : Nat → Bool)
    (carryExact : Int.ofNat (total G i lowTokens / 2^{cut}) = eval (valuation G i) carryLin) :
    (total G i lowTokens / 2^{cut} + total G i midTokens) % {M} = (total G i wordTerms) % {M} := by
  have eq := canonicalModuloSound (valuation G i) ({M}:Int) (carryLin ++ wpLinear midTokens)
    (wpLinear start) (by native_decide)
  rw [evalAppend,wpSound,wpSound,←carryExact] at eq
  change Int.ofNat (total G i lowTokens / 2^{cut} + total G i midTokens) % {M}
    = Int.ofNat (total G i start) % {M} at eq
  have E : (total G i lowTokens / 2^{cut} + total G i midTokens) % {M} =
    total G i start % {M} := Int.ofNat_inj.mp eq
  rw [E,route i]
  exact totalMod G i {M} finish wordTerms (by native_decide)

private theorem rawToTerminal (i : Nat → Bool) : source.denote i {src} = G.denote i {target} :=
  (prefixDenote {name}.extendsRaw i {src} (by native_decide)).trans
    (pairSound G ⟨{src},{target},{bad},{h1},{h2}⟩ (by native_decide) i ({name}.rootFalse i))

theorem closedFromCarry (i : Nat → Bool)
    (carryExact : Int.ofNat (total G i lowTokens / 2^{cut}) = eval (valuation G i) carryLin) :
    (total G i frontier / {1<<(cut+d)}) % 2 = bitN (source.denote i {src}) := by
  have D := rawWord i carryExact
  have Q : total G i frontier / 2^({cut}+{d}) =
       (total G i lowTokens / 2^{cut} + total G i midTokens) / 2^{d} := by
    rw [split i,quotientAt]
  norm_num only [Nat.reducePow,Nat.reduceAdd] at Q
  rw [Q,rawToTerminal i]
  have m : (total G i lowTokens / 2^{cut} + total G i midTokens) / {1<<d} % 2 =
    total G i wordTerms / {1<<d} % 2 := by omega
  norm_num only [Nat.reducePow] at m
  rw [m]
  have A (b : Bool) : bitN b ≤ 1 := by cases b <;> decide
  simp only [wordTerms,total,weightAt,Nat.reducePow,Nat.add_zero,one_mul]
'''
    for j,l in wc:
        S+=f'  have h{j} := A (G.denote i {l})\n'
    S+=f'''  omega
#print axioms closedFromCarry
end PowerSCA.{mod}
'''
    a.out.write_text(S)

if __name__=='__main__': main()
