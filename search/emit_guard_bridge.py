#!/usr/bin/env python3
"""Compose a reflected nested endpoint chain into an exact quotient interface."""
import argparse,json,re
from pathlib import Path
import module_prefix as mp

def load(p):return json.loads(p.read_text())
def nm(pre,p):
    return pre+'_'.join(re.sub('[^a-zA-Z0-9_]','_',s) for s in p.relative_to('/tmp').parts)
def checkkey(x):
    return x['cut'],x['offset'],x['width'],tuple(map(tuple,x['terms']))
def coeff(x):
    return [(0,x['offset']),*map(tuple,x['terms'])]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('evidence',type=Path);p.add_argument('out',type=Path)
    p.add_argument('--frontier-module',default='FreshRawInput')
    p.add_argument('--endpoint-path',help='directory name of the selected checked refinement')
    mp.add_argument(p)
    a=p.parse_args();PFX=mp.validated(p,a.module_prefix)
    E=a.evidence.resolve()
    alljson=load(E/'edges/index.json')
    endpoints=load(E/'endpoint/index.json')
    endpoint=next(x for x in endpoints['attempts'] if x['status']=='screened'
                  and (a.endpoint_path is None or x['path']==a.endpoint_path))
    folder=E/'endpoint'/endpoint['path']
    by={checkkey(x['target']):x['base'] for x in reversed(alljson['attempts'])if x['status']=='screened'}
    dst=endpoint['dst'];start=endpoint['src'];rev=[dst,start]
    while rev[-1]['width']:
        rev.append(by[checkkey(rev[-1])])
    chain=rev[::-1]
    assert len(chain)>=3
    cuts=[z['cut']for z in chain]
    FJ=load(E/'frontier/weighted-frontiers.json')['after']
    imports=[]
    lower=folder/'coarse-lower';upper=folder/'coarse-upper'
    for f in (lower,upper):imports.append(mp.module_name(nm('Bound_',f),PFX))
    branches={}
    for tag in ('lower','upper'):
        ep=folder/f'{tag}-endpoint'
        branch=ep/load(ep/'status.json')['path']
        direct=branch.name=='direct-remainder'
        ctx=branch if direct else branch/'remainder'
        c0=ctx/'coarse' if direct else branch/'implies_guard'
        imports.append(mp.module_name(nm('Select_',c0),PFX))
        stages=[]
        for j in range(len(chain)-2,0,-1):
            proof=ctx/'coarse';B=nm('Bound_',proof)
            details=load(proof/'receipt.json')
            nextSel=None
            if j>1:
                other=ctx/'inner/coarse'
                nextSel=nm('Select_',other)
                imports.append(mp.module_name(nextSel,PFX))
            stages.append((j,ctx,B,details,nextSel))
            imports.append(mp.module_name(B,PFX))
            ctx=ctx/'inner'
        branches[tag]=c0,stages
    mod=a.out.stem
    s=''.join('import '+m+'\n'for m in dict.fromkeys(imports))+f'''import {mp.module_name(a.frontier_module,PFX)}
import SearchArithmetic
import LinearBinding
open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric
open AffinityEngine.CarryArithmetic AffinityEngine.LinearBinding AffinityEngine.LinearTrace
open AffinityEngine.SearchArithmetic
namespace {mp.namespace(mod,PFX)}
set_option maxHeartbeats 0
set_option maxRecDepth 80000
set_option linter.unusedSimpArgs false
abbrev F := AffinityEngine.{mp.module_name(a.frontier_module,PFX)}.F
'''
    for z in chain:
        k=z['cut']
        low=[(j,l)for j,l,m in FJ if j<k for _ in range(m)]
        s+=f'''
def terms{k} : List Term := {low}
def lin{k} : Linear := {coeff(z)}
def q{k} (i : Nat → Bool) : Int := Int.ofNat (total F i terms{k} / {1<<k})
def l{k} (i : Nat → Bool) : Int := eval (valuation F i) lin{k}
def s{k} (i : Nat → Bool) : Prop := InCarry (q{k} i) (l{k} i) {z['width']}
'''
    for a0,b0 in zip(cuts,cuts[1:]):
        gap=b0-a0;den=1<<gap
        M=[(j-a0,l)for j,l,m in FJ if a0<=j<b0 for _ in range(m)]
        s+=f'''
def mid{b0} : List Term := {M}
def mix{b0} (i : Nat → Bool) : Int := Int.ofNat (total F i mid{b0})
def diffLin{b0} : Linear := lin{a0} ++ wpLinear mid{b0} ++ scale (-{den}) lin{b0}
def diff{b0} (i : Nat → Bool) : Int := eval (valuation F i) diffLin{b0}
theorem diffVal{b0} (i : Nat → Bool) :
  diff{b0} i = l{a0} i + mix{b0} i - ({den}:Int) * l{b0} i := by
  simp only [diff{b0},diffLin{b0},l{a0},l{b0},mix{b0},evalAppend,wpSound,evalScale,Int.neg_mul,Int.sub_eq_add_neg]
theorem trans{b0} (i : Nat → Bool) :
  q{b0} i = (q{a0} i + mix{b0} i) / ({den}:Int) := by
  have W := sameTotal F i terms{b0} (terms{a0} ++ mid{b0}.map (bump {a0})) (by native_decide)
  rw [totalAppend,totalShift] at W
  unfold q{b0}
  rw [W]
  exact intQuotientAt (total F i terms{a0}) (total F i mid{b0}) {a0} {gap}
theorem residual{b0} (i : Nat → Bool) :
    q{b0} i - l{b0} i = (diff{b0} i + (q{a0} i - l{a0} i)) / ({den}:Int) := by
  have Q : diff{b0} i + (q{a0} i-l{a0} i) = q{a0} i+mix{b0} i-({den}:Int)*l{b0} i := by
    rw [diffVal{b0}]; ring
  rw [Q,Int.sub_mul_ediv_left _ _ (by decide),trans{b0} i]
'''
    def align(label,other,k):
        p2=mp.namespace(other,PFX)
        return f'''
private theorem {label} (i : Nat → Bool) :
    eval (valuation {p2}.F i) {p2}.initial = diff{k} i := by
  have H := affinePrefix F {p2}.F (by native_decide) i {p2}.initial (by native_decide)
  exact H.symm.trans (equalAffine F i {p2}.initial diffLin{k} (by native_decide))
'''
    for tag,leaf in [('L',lower),('U',upper)]:
        s+=align(f'topAlign{tag}',nm('Bound_',leaf),dst['cut'])
    prevHyp=' '.join(f'(hs{k} : s{k} i)'for k in cuts[:-1])
    prevArgs=' '.join(f'hs{k}'for k in cuts[:-1])
    for direction,(c0,stages) in branches.items():
        tag='L' if direction=='lower'else 'U'; desired=int(tag=='L')
        s+=align(f'endpointAlign{tag}',nm('Select_',c0),dst['cut'])
        for j,ctx,B,M,nextSel in reversed(stages):
            cut=cuts[j];prev=cuts[j-1];P=1<<(cut-prev)
            s+=align(f'boundAlign{tag}{cut}',B,cut)
            if nextSel:s+=align(f'selAlign{tag}{cut}',nextSel,cut)
            assumption=M['assumption'];M0=mp.namespace(B,PFX);Htag=f'need{tag}{cut}'
            s+=f'''
private theorem {Htag} (i : Nat → Bool) {prevHyp}
    (guard : {M0}.F.denote i {assumption} = true) :
    q{cut} i - l{cut} i = {desired} := by
  have R := {M0}.bound i{' guard' if assumption!=1 else ''}
  rw [boundAlign{tag}{cut} i] at R
  have pd := hs{prev}
  have cur := hs{cut}
  unfold s{prev} InCarry at pd
  unfold s{cut} InCarry at cur
'''
            cmp='≤' if desired else '<'
            rhs=f'({P}:Int) ≤ diff{cut} i + (q{prev} i - l{prev} i)' if desired else f'diff{cut} i + (q{prev} i-l{prev} i) < ({P}:Int)'
            s+=f'  have attr : {rhs} := by\n'
            if not nextSel:
                s+='    omega\n'
            else:
                sel=mp.namespace(nextSel,PFX)
                Pnext=load(ctx/'inner/coarse/receipt.json')['assumption']
                s+=f'''    by_cases h : diff{cut} i = ({P-1}:Int)
    · have h0 : eval (valuation {sel}.F i) {sel}.initial = ({P-1}:Int) := by
        rw [selAlign{tag}{cut} i]
        exact h
      have p := prefixDenote (by native_decide : prefixCheck {M0}.F {sel}.F = true) i {assumption} (by native_decide)
      have gp : {sel}.F.denote i {assumption} = true := p.symm.trans guard
      have nextG : {sel}.F.denote i {Pnext} = true := {sel}.explains i h0 gp
      have V := need{tag}{prev} i {prevArgs} nextG
      omega
    · omega
'''
            if desired:
                s+=f'''  have result : 1 ≤ q{cut} i - l{cut} i := by
    rw [residual{cut} i]
    exact (Int.le_ediv_iff_mul_le (by decide : (0:Int) < {P})).mpr (by simpa using attr)
  omega
'''
            else:
                s+=f'''  have result : q{cut} i - l{cut} i < 1 := by
    rw [residual{cut} i]
    exact (Int.ediv_lt_iff_lt_mul (by decide : (0:Int) < {P})).mpr (by simpa using attr)
  omega
'''
    top=cuts[-1];bl=cuts[-2];D=1<<(top-bl)
    s+=f'''
theorem compose (i : Nat → Bool) {prevHyp} : s{top} i := by
  have Lo := {mp.namespace(nm('Bound_',lower),PFX)}.bound i
  have Hi := {mp.namespace(nm('Bound_',upper),PFX)}.bound i
  rw [topAlignL i] at Lo
  rw [topAlignU i] at Hi
  have hB := hs{bl}
  unfold s{bl} InCarry at hB
'''
    for direction,(topSel,stages) in branches.items():
        tag='L' if direction=='lower'else 'U';S0=mp.namespace(nm("Select_",topSel),PFX)
        desired=int(tag=='L')
        rhs=f'0 ≤ diff{top} i + (q{bl} i-l{bl} i)' if desired else f'diff{top} i + (q{bl} i-l{bl} i) < ({D}:Int)'
        hval=-1 if desired else D-1
        bb=stages[0][2];guard=stages[0][3]['assumption']
        s+=f'''  have end{tag} : {rhs} := by
    by_cases H : diff{top} i = ({hval}:Int)
    · have H0 : eval (valuation {S0}.F i) {S0}.initial = ({hval}:Int) := by rw [endpointAlign{tag} i]; exact H
      have predicate := {S0}.explains i H0
      have p := prefixDenote (by native_decide :
          prefixCheck {S0}.F AffinityEngine.{mp.module_name(bb,PFX)}.F = true) i {guard} (by native_decide)
      have result := need{tag}{bl} i {prevArgs} (p.symm.trans predicate)
      omega
    · omega
'''
    s+=f'''  have Z : q{top} i-l{top} i = 0 := by
    rw [residual{top} i]
    have A : (0:Int) ≤ (diff{top} i + (q{bl} i-l{bl} i)) / ({D}:Int) :=
      (Int.le_ediv_iff_mul_le (by decide : (0:Int)<{D})).mpr (by simpa using endL)
    have B : (diff{top} i + (q{bl} i-l{bl} i)) / ({D}:Int) < 1 :=
      (Int.ediv_lt_iff_lt_mul (by decide : (0:Int)<{D})).mpr (by simpa using endU)
    omega
  unfold s{top} InCarry
  omega

#print axioms compose
end {mp.namespace(mod,PFX)}
'''
    a.out.write_text(s)
if __name__=='__main__':main()
