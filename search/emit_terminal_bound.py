#!/usr/bin/env python3
"""Check a generated terminal AIG relation against its exact carry interface."""
import argparse,json
from pathlib import Path
from aigio import Builder,read
from emit_pack_replay import pack_replay
import module_prefix as mp

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('result',type=Path);p.add_argument('frontier',type=Path)
    p.add_argument('cnf_module');p.add_argument('out',type=Path)
    mp.add_argument(p)
    a=p.parse_args();P=mp.validated(p,a.module_prefix)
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
    active=[tuple(t)for t in r['normalized_terms']];ps=active[:]
    for w,l,m,c,s,k in r['pack_trace']:
        X=[l,m,c]
        for u in X:
            if u:active.remove((w,u))
        active[0:0]=[(w,s),(w+1,k)]
    mod=mp.namespace(a.out.stem,P);cnf=mp.module_name(a.cnf_module,P)
    carry=r['candidate']['terms']
    carry=[(0,r['candidate']['offset'])]+list(map(tuple,carry))
    wc=list(enumerate(r['word']))
    name=f'AffinityEngine.{cnf}'
    S=f'''import {cnf}
import SearchArithmetic
import ModularWeights
import LinearBinding
import PairCheck
import AffineCertificate
open PacSat AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric AffinityEngine.Original
open AffinityEngine.CarryArithmetic AffinityEngine.SearchArithmetic
open AffinityEngine.ModularWeights AffinityEngine.LinearTrace AffinityEngine.LinearBinding
open AffinityEngine.PairCheck
namespace {mod}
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
'''
    S+=pack_replay(n,g,r['pack_trace'],'start','finish','G','route')
    S+=f'''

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
'''
    # Legacy unsigned text must stay byte-identical (M3 compatibility).  The
    # original ending unfolds ``total``/``weightAt`` and hands the residual
    # arithmetic to ``omega``.  That only fails when the reference word reuses
    # one literal at several positions (fixed/sparse constant-folded top bits),
    # where the residual goal has a non-linear ``bitN`` atom ``omega`` cannot
    # discharge; there the shared digit lemma reads the bit off directly.  Keep
    # the ``omega`` tail whenever the word literals are distinct.
    word=r['word']
    if len(set(word))==len(word):
        S+='''  have A (b : Bool) : bitN b ≤ 1 := by cases b <;> decide
  simp only [wordTerms,total,weightAt,Nat.reducePow,Nat.add_zero,one_mul]
'''
        for j,l in wc:
            S+=f'  have h{j} := A (G.denote i {l})\n'
        S+='''  omega
'''
    else:
        S+=f'''  have hlen : {d} < ({r['word']} : List Nat).length := by decide
  have h := AffinityEngine.WeightedTraceGeneric.total_mapIdx_digit G i ({r['word']} : List Nat) {d} hlen
  simpa [wordTerms, List.mapIdx_cons] using h
'''
    S+=f'''#print axioms closedFromCarry
end {mod}
'''
    a.out.write_text(S)

if __name__=='__main__': main()
