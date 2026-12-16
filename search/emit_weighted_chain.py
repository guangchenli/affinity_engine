#!/usr/bin/env python3
"""Combine generated local carry interfaces and the terminal AIG proof."""
import argparse,re
from pathlib import Path
from receipt_route import load, read_route
import module_prefix as mp

def code(path):return '_'.join(re.sub('[^a-zA-Z0-9_]','_',s)for s in path.relative_to('/tmp').parts)
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('evidence',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--frontier-module',default='FreshRawInput')
    p.add_argument('--bridge-module',default='GuardBridge')
    p.add_argument('--terminal-module',default='RawTerminal')
    mp.add_argument(p)
    a=p.parse_args();P=mp.validated(p,a.module_prefix)
    E=a.evidence.resolve()
    tail,steps=read_route(E)
    high=tail['candidate']['cut']
    oname=mp.namespace(a.out.stem,P)
    front=mp.module_name(a.frontier_module,P)
    term=mp.namespace(a.terminal_module,P)
    n=tail['orig']
    spec=load(E/'frontier/summary.json')
    target,order=spec['product_bit'],spec['output_index']
    modules=[front,mp.module_name(a.terminal_module,P)]
    names=[]
    for step in steps:
        stem = a.bridge_module+'_'+step.folder.name.replace('-','_') if step.bridge else (
            'CheckedEdge_'+code(step.folder))
        name=mp.module_name(stem,P)
        modules.append(name)
        names.append('AffinityEngine.'+name)
    s=''.join('import '+x+'\n'for x in dict.fromkeys(modules))+f'''
open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric
open AffinityEngine.CarryArithmetic AffinityEngine.LinearTrace AffinityEngine.SearchArithmetic
namespace {oname}
set_option maxHeartbeats 0
set_option maxRecDepth 75000
abbrev F := AffinityEngine.{front}.F
abbrev source := {term}.source

'''
    if steps:
        first=names[0]
        last=names[-1]
        s+=f'''
private theorem atCarry (i : Nat → Bool) :
    {last}.{f"s{high}" if steps[-1].bridge else "upperResult"} i := by
  have h0 : {first}.lowerInput i := by
    simp [{first}.lowerInput, InCarry, {first}.srcTerms, {first}.srcLin,
      total,eval,valuation]
'''
        for index,(step,name) in enumerate(zip(steps,names)):
            src,dst=step.source['cut'],step.dest['cut']
            if step.bridge:
                args=[src]
                prev=index
                while steps[prev].source['width']:
                    prev-=1
                    args.append(steps[prev].source['cut'])
                call=' '.join(f'h{k}' for k in reversed(args))
                s+=f'  have h{dst} := {name}.compose i {call}\n'
            else:
                s+=f'  have h{dst} := {name}.follows i h{src}\n'
        s+=f'  exact h{high}\n'
    s+=f'''
private theorem graphPrefix : prefixCheck F {term}.G = true := by native_decide

private theorem terminalPremise (i : Nat → Bool) :
    Int.ofNat (total {term}.G i {term}.lowTokens / {1<<high}) =
    eval (valuation {term}.G i) {term}.carryLin := by
'''
    if not steps:
        s+=f'  simp [{term}.lowTokens, {term}.carryLin, total, eval, valuation]\n'
    else:
        terms=f'{last}.terms{high}' if steps[-1].bridge else f'{last}.dstTerms'
        linear=f'{last}.lin{high}' if steps[-1].bridge else f'{last}.dstLin'
        s+=f'''  have H := atCarry i
  change InCarry (Int.ofNat (total F i {terms} / {1<<high}))
    (eval (valuation F i) {linear}) 0 at H
  have h : Int.ofNat (total F i {terms} / {1<<high}) =
      eval (valuation F i) {linear} := le_antisymm (by simpa only [add_zero] using H.2) H.1
  have t := totalPrefix F {term}.G graphPrefix i {terms} (by native_decide)
  have r := affinePrefix F {term}.G graphPrefix i {linear} (by native_decide)
  change Int.ofNat (total {term}.G i {terms} / {1<<high}) =
    eval (valuation {term}.G i) {linear}
  rw [← t,← r]
  exact h
'''
    s+=f'''

theorem bitProof (i : Nat → Bool) :
    total F i AffinityEngine.{front}.frontier / {1<<target} % 2 =
    bitN (source.denote i {n}) := by
  have t := totalPrefix F {term}.G graphPrefix i AffinityEngine.{front}.frontier (by native_decide)
  rw [t]
  exact {term}.closedFromCarry i (terminalPremise i)

theorem retained (i : Nat → Bool) :
    (source.outputs[{order}]?).map (source.denote i) =
    some (decide (total F i AffinityEngine.{front}.frontier / {1<<target} % 2 = 1)) := by
  rw [show source.outputs[{order}]? = some {n} by native_decide]
  change some (source.denote i {n}) = _
  apply congrArg some
  have B := congrArg (fun v : Nat => decide (v = 1)) (bitProof i)
  have E : source.denote i {n} = decide (bitN (source.denote i {n}) = 1) := by
    cases source.denote i {n} <;> decide
  exact E.trans B.symm

#print axioms retained
end {oname}
'''
    a.out.write_text(s)
if __name__=='__main__':main()
