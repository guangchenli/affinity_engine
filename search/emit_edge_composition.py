#!/usr/bin/env python3
"""Compose the typed bounds for a generated direct edge into a carry interface."""
import argparse,json
from pathlib import Path
import module_prefix as mp

def enc(x):
    return [(0,x['offset']),*map(tuple,x['terms'])]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path);p.add_argument('frontier',type=Path)
    p.add_argument('lo_module');p.add_argument('hi_module');p.add_argument('out',type=Path)
    p.add_argument('--frontier-module',default='FreshRawInput')
    mp.add_argument(p)
    a=p.parse_args();P=mp.validated(p,a.module_prefix)
    v=json.loads((a.folder/'receipt.json').read_text())
    src=v['source']; dst=v['dest']
    q0,q1=src['cut'],dst['cut']; d=q1-q0; D=1<<d
    lo=mp.namespace(a.lo_module,P);hi=mp.namespace(a.hi_module,P)
    name=a.out.stem
    frontier=mp.module_name(a.frontier_module,P)
    W=json.loads(a.frontier.read_text())['after']
    first=[(j,k)for j,k,m in W if j<q0 for _ in range(m)]
    whole=[(j,k)for j,k,m in W if j<q1 for _ in range(m)]
    mid=[(j-q0,k)for j,k,m in W if q0<=j<q1 for _ in range(m)]
    s=f'''import {frontier}
import {mp.module_name(a.lo_module,P)}
import {mp.module_name(a.hi_module,P)}
import SearchArithmetic
import LinearBinding
open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric
open AffinityEngine.CarryArithmetic AffinityEngine.SearchArithmetic
open AffinityEngine.LinearBinding AffinityEngine.LinearTrace
namespace {mp.namespace(name,P)}
set_option maxHeartbeats 700000
set_option maxRecDepth 90000
abbrev F := AffinityEngine.{frontier}.F
def srcTerms : List Term := {first}
def dstTerms : List Term := {whole}
def midTerms : List Term := {mid}
def srcLin : Linear := {enc(src)}
def dstLin : Linear := {enc(dst)}
def start : Linear := srcLin ++ wpLinear midTerms ++ scale (-{D}) dstLin

def lowerInput (i : Nat → Bool) : Prop :=
  InCarry (Int.ofNat (total F i srcTerms / {1<<q0}))
    (eval (valuation F i) srcLin) {src['width']}

def upperResult (i : Nat → Bool) : Prop :=
  InCarry (Int.ofNat (total F i dstTerms / {1<<q1}))
    (eval (valuation F i) dstLin) {dst['width']}

private theorem window (i : Nat → Bool) :
    Int.ofNat (total F i dstTerms / {1<<q1}) =
    (Int.ofNat (total F i srcTerms / {1<<q0}) + Int.ofNat (total F i midTerms)) / {D} := by
  have W := sameTotal F i dstTerms (srcTerms ++ midTerms.map (bump {q0})) (by native_decide)
  rw [totalAppend,totalShift] at W
  rw [W]
  exact intQuotientAt (total F i srcTerms) (total F i midTerms) {q0} {d}

private theorem startEval (i : Nat → Bool) :
  eval (valuation F i) start =
  eval (valuation F i) srcLin + Int.ofNat (total F i midTerms) -
    {D} * eval (valuation F i) dstLin := by
  simp only [start,evalAppend,wpSound,evalScale,Int.neg_mul,Int.sub_eq_add_neg]

private theorem loPrefix : prefixCheck F {lo}.F = true := by native_decide
private theorem hiPrefix : prefixCheck F {hi}.F = true := by native_decide

private theorem loBound (i : Nat → Bool) : 0 ≤ eval (valuation F i) start := by
  have E := equalAffine F i start {lo}.initial (by native_decide)
  have B := affinePrefix F {lo}.F loPrefix i {lo}.initial (by native_decide)
  rw [E,B]
  exact {lo}.bound i

private theorem hiBound (i : Nat → Bool) :
    eval (valuation F i) start < ({(dst['width']+1)*D-src['width']}:Int) := by
  have E := equalAffine F i start {hi}.initial (by native_decide)
  have B := affinePrefix F {hi}.F hiPrefix i {hi}.initial (by native_decide)
  rw [E,B]
  exact {hi}.bound i

theorem follows (i : Nat → Bool) (H : lowerInput i) : upperResult i := by
  unfold upperResult
  rw [window]
  have lo := loBound i
  have hi := hiBound i
  rw [startEval i] at lo hi
  exact bridge (Int.ofNat (total F i srcTerms / {1<<q0})) (Int.ofNat (total F i midTerms))
    (eval (valuation F i) srcLin) ({src['width']}:Int) (eval (valuation F i) dstLin)
    ({dst['width']}:Int) ({D}:Int) (by decide) H lo hi

#print axioms follows
end {mp.namespace(name,P)}
'''
    a.out.write_text(s)

if __name__=='__main__':main()
