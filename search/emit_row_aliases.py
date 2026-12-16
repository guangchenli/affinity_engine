#!/usr/bin/env python3
"""Emit fresh exact LRAT checks for raw-discovered Booth row aliases."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
from aigio import Builder,read
from certify_sparse_carry import dimacs
import module_prefix as mp

def build(i,row,n,G,d,solver,base_module,base_field,prefix=''):
    aliases=row['aliases'][:]
    if row.get('reference_sign',row['sign'])!=row['sign']:
        aliases.append([row['reference_sign'],row['sign']])
    base=mp.prefixed_dir(d,prefix)
    bm=mp.module_name(base_module,prefix)
    ns=mp.namespace(f'FreshAlias{i}',prefix)
    module=base/f'FreshAlias{i}.lean'
    if not aliases:
        module.write_text(f'''
import PairCheck
import {bm}
open PacSat AffinityEngine.PairCheck
namespace {ns}
abbrev F := AffinityEngine.{bm}.{base_field}
def pairs : List Pair := []
theorem exact (i : Nat → Bool) (p : Pair) (h : p ∈ pairs) :
    F.denote i p.left = F.denote i p.right := by
  simp [pairs] at h
end {ns}
''')
        return
    root=0
    tree='(.leaf 0)'
    pairs=[]
    f=base/f'row{i}'
    f.mkdir(exist_ok=False)
    b=Builder(n)
    b.gates=G[:]
    b.canon={p:2*(n+j+1) for j,p in enumerate(G)}
    for l,r in aliases:
        x=b.land(l,r^1);y=b.land(l^1,r);z=b.lor(x,y)
        pairs.append((l,r,z,x,y))
        new=b.lor(root,z)
        if root==0:
            tree=f'(.leaf {z})'
        elif new != root:
            old=f'(.leaf {z})'
            a,h=b.gates[new//2-n-1]
            assert {a,h}=={root^1,z^1}
            tree=f'(.or {new} {tree} {old})' if a==root^1 else f'(.or {new} {old} {tree})'
        root=new
    C,live=dimacs(b.gates,n,root)
    (f/'graph.hex').write_text(b.encode([root]).hex())
    (f/'mismatch.cnf').write_text(C)
    (f/'nodes').write_text(' '.join(str(k-n-1)for k in live))
    pairsLean='['+', '.join('⟨'+', '.join(map(str,x))+'⟩' for x in pairs)+']'
    with (f/'solve.log').open('w') as log:
        rc=subprocess.run([str(solver),'--lrat','--no-binary',str(f/'mismatch.cnf'),str(f/'proof.lrat')],
                          timeout=35,stdout=log,stderr=subprocess.STDOUT).returncode
    if rc!=20:
        raise ValueError(f'row {i} solver status {rc}')
    module.write_text(f'''
import TseitinLast
import PairCheck
import {bm}
open PacSat AffinityEngine.Original AffinityEngine.Tseitin AffinityEngine.CertifiedLRAT
open AffinityEngine.OrTree AffinityEngine.PairCheck AffinityEngine.FreeCutTruth
namespace {ns}
set_option maxHeartbeats 0
set_option maxRecDepth 100000
abbrev F := AffinityEngine.{bm}.{base_field}
opaque graph : Aig := fromFile (include_str "{f}/graph.hex") #[] #[]
theorem graphPrefix : prefixCheck F graph = true := by native_decide
private def C := include_str "{f}/mismatch.cnf"
private def P := include_str "{f}/proof.lrat"
private def ns := readNodes (include_str "{f}/nodes")
def tree : Tree := {tree}
def pairs : List Pair := {pairsLean}
private theorem treeOk : tree.check graph = true := by native_decide
private theorem treeHead : tree.head = {root} := by native_decide
private theorem pairsOk : pairs.all (pairCheck graph) = true := by native_decide
private theorem covered : pairs.all (fun a => decide (a.bad ∈ tree.leaves)) = true := by native_decide
private theorem pairBound : pairs.all (fun a => decide (a.left < 2*F.M ∧ a.right < 2*F.M)) = true := by native_decide
theorem rootFalse (i : Nat → Bool) : graph.denote i {root} = false :=
  parsedUnsat_root_false_last graph (by native_decide) {root} (by native_decide) ns
    (by
      have H : ns.all (fun k => decide (k < graph.ands.size)) = true := by native_decide
      simpa [List.all_eq_true] using H)
    C (by native_decide) (exactCheck_sound _ P.toUTF8 (by native_decide)) i
theorem exact (i : Nat → Bool) (p : Pair) (h : p ∈ pairs) :
    F.denote i p.left = F.denote i p.right := by
  have b := of_decide_eq_true (List.all_eq_true.mp pairBound p h)
  have q := of_decide_eq_true (List.all_eq_true.mp covered p h)
  have falseBad := leafFalse graph tree treeOk i (treeHead ▸ rootFalse i) _ q
  exact (prefixDenote graphPrefix i _ b.1).trans
    ((pairSound graph p (List.all_eq_true.mp pairsOk p h) i falseBad).trans
      (prefixDenote graphPrefix i _ b.2).symm)
end {ns}
''')
    print(i,len(pairs),len(live),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('manifest',type=Path)
    p.add_argument('prefix',type=Path)
    p.add_argument('out',type=Path);p.add_argument('solver',type=Path)
    p.add_argument('--base-module',default='CarryCut9Final')
    p.add_argument('--base-field',default='frontier')
    mp.add_argument(p)
    a=p.parse_args();P=mp.validated(p,a.module_prefix)
    d=a.out.resolve();d.mkdir(exist_ok=True,parents=True)
    n,g,_=read(a.prefix)
    rows=json.loads(a.manifest.read_text())
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda w:build(*w,n,g,d,a.solver.resolve(),a.base_module,a.base_field,P),enumerate(rows)))

if __name__=='__main__':
    main()
