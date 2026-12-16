#!/usr/bin/env python3
"""Emit comparisons and their conjunctions for the discovered guard selectors."""
import argparse,json,re,shutil
from pathlib import Path
from emit_edge_bound import generate
import module_prefix as mp

def stem(prefix,leaf):
    return prefix+'_'.join(re.sub('[^a-zA-Z0-9_]','_',x) for x in leaf.relative_to('/tmp').parts)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('refinement',type=Path);p.add_argument('out',type=Path)
    p.add_argument('rules',type=Path,nargs='+')
    mp.add_argument(p)
    a=p.parse_args();P=mp.validated(p,a.module_prefix)
    p0=a.refinement.resolve();out=a.out.resolve();out.mkdir(exist_ok=True,parents=True)
    for tag in ('lower','upper'):
        ep=p0/f'{tag}-endpoint';ck=json.loads((ep/'status.json').read_text())
        branch=ep/ck['path']
        direct=branch.name=='direct-remainder'
        remainder=branch if direct else branch/'remainder'
        todo=[(remainder/'coarse',branch/'selector.json','direct')] if direct else [
            (branch/'implies_guard',None,'guard')]
        for sub in sorted(remainder.rglob('endpoint.json')):
            todo.append((sub.parent/'inner/coarse',sub,'inner'))
        for g,metaPath,kind in todo:
            a0=json.loads((metaPath or g/'receipt.json').read_text());G=stem('Run_',g)
            select=stem('Select_',g)
            outmod=mp.dest(out,select,P)
            names=[]
            for side in ('lower','upper'):
                v=a0[side]
                nm=select+'_'+side
                tmp=mp.prefixed_dir(out,P)/nm;tmp.mkdir(exist_ok=True)
                shutil.copyfile(g/'graph.hex',tmp/'graph.hex')
                R={key:a0[key]for key in ('initial','reduced','rewrites')}
                R.update(comparison=v,root=v['root'])
                (tmp/'receipt.json').write_text(json.dumps(R))
                dest=mp.dest(out,nm,P)
                generate(tmp,a.rules,G,dest,bind_only=True,prefix=P)
                names.append(mp.module_name(nm,P))
            lower,upper=names
            U=a0['upper']['root'];L=a0['lower']['root']
            z=a0['root'] if metaPath else a0['condition']
            k=a0['lower']['threshold']+a0['lower']['offset']
            assert a0['upper']['threshold']+a0['upper']['offset']==k+1
            msg=f'''import {lower}
import {upper}
import PairCheck
open PacSat AffinityEngine.PairCheck AffinityEngine.LinearTrace
open AffinityEngine.OrTree AffinityEngine.SearchArithmetic
namespace {mp.namespace(select,P)}
set_option maxHeartbeats 0
set_option maxRecDepth 45000
abbrev F := AffinityEngine.{mp.module_name(G,P)}.graph
abbrev initial := AffinityEngine.{lower}.initial
theorem selects (i : Nat → Bool) :
  F.denote i {z} = decide (eval (valuation F i) initial = ({k}:Int)) := by
  have V := andValue F {z} {L^1} {U^1} (by native_decide) i
  have LE := (negVal F i {L}).trans (congrArg Bool.not (AffinityEngine.{lower}.interpreted i))
  have UR := (negVal F i {U}).trans (congrArg Bool.not (AffinityEngine.{upper}.interpreted i))
  have C : AffinityEngine.{upper}.initial = initial := rfl
  have UE := UR.trans (congrArg (fun lin : Linear => !decide (({k+1}:Int) ≤ eval (valuation F i) lin)) C)
  exact V.trans ((andBoth LE UE).trans (eqWithinUnit _ _))
'''
            # Both interpretation inputs are definitionally identical since the
            # two comparisons share the same affine expression.
            msg=msg.replace('  change initial = AffinityEngine.'+upper+'.initial in *\\n','')
            if kind=='guard':
                u=a0['root'];g0=a0['guard_lit']
                msg+=f'''
theorem explains (i : Nat → Bool) (H : eval (valuation F i) initial = ({k}:Int)) :
  F.denote i {g0} = true := by
  have e : F.denote i {z} = true := (selects i).trans (decide_eq_true_eq.mpr H)
  have A := andValue F {u} {z} {g0^1} (by native_decide) i
  have N := negVal F i {g0}
  change F.denote i {g0^1} = !F.denote i {g0} at N
  rw [N, e, AffinityEngine.{mp.module_name(G,P)}.rootFalse i] at A
  cases z0 : F.denote i {g0}
  · simp [z0] at A
  · rfl
'''
            elif kind=='direct':
                assert z==json.loads((g/'receipt.json').read_text())['assumption']
                msg+=f'''
theorem explains (i : Nat → Bool) (H : eval (valuation F i) initial = ({k}:Int)) :
    F.denote i {z} = true :=
  (selects i).trans (decide_eq_true_eq.mpr H)
'''
            else:
                cond=a0['combined_condition']
                child=json.loads((g/'receipt.json').read_text())['assumption']
                assert child==cond
                parent=json.loads((metaPath.parent/'coarse/receipt.json').read_text())['assumption']
                msg+=f'''
theorem explains (i : Nat → Bool) (H : eval (valuation F i) initial = ({k}:Int))
    (P : F.denote i {parent} = true) :
    F.denote i {cond} = true := by
  have e : F.denote i {z} = true := (selects i).trans (decide_eq_true_eq.mpr H)
  have A := andValue F {cond} {parent} {z} (by native_decide) i
  simp only [P,e,Bool.and_true] at A
  exact A
'''
            msg+=f'#print axioms explains\nend {mp.namespace(select,P)}\n'
            outmod.write_text(msg)
            print('\t'.join([*(str(mp.dest(out,select+'_'+side,P))for side in ('lower','upper')),str(outmod)]))
if __name__=='__main__':main()
