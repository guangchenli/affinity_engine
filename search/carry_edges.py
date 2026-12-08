#!/usr/bin/env python3
"""Cold carry proof search; exact external RUP screening, no Lean acceptance.

A state is an affine interval for the quotient at a column boundary.
Edges are independently checkable arithmetic range claims. Searches do not
read old carries, identities, certificates, or any case-specific selectors.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import heapq
import json
import os
from pathlib import Path
import subprocess

import nocert
from aigio import Builder, read
from certify_sparse_carry import dimacs, pack
from cold_peel_miter import table
from run_raw_frontier import save

HERE = Path(__file__).resolve().parent
MAX_EDGE_WINDOW = 13

@dataclass(frozen=True)
class Carry:
    cut: int
    offset: int
    width: int
    terms: tuple[tuple[int,int],...]

    @staticmethod
    def from_record(r):
        return Carry(r['cut'], r['offset'], int(r.get('bracket_only',False)),
                     tuple(sorted(map(tuple,r['terms']))))

    def encode(self):
        return dict(cut=self.cut,offset=self.offset,width=self.width,terms=self.terms)

def lin_offset(terms):
    return terms.get(-1,0)

def linear(terms):
    t=Counter()
    for l,c in terms:
        if l==1: t[-1]+=c
        elif l==-1: t[-1]+=c
        elif l&1: t[-1]+=c; t[l^1]-=c
        elif l: t[l]+=c
    return {l:c for l,c in t.items() if c}

def bounds(t):
    off=lin_offset(t)
    cs=[c for l,c in t.items() if l!=-1]
    return off+sum(min(0,c) for c in cs),off+sum(max(0,c) for c in cs)

def delta(src,dst,columns):
    den=1<<(dst.cut-src.cut)
    return linear([(-1,src.offset-dst.offset*den),*src.terms,
                   *((l,c<<(w-src.cut)) for w,l,c in columns if src.cut<=w<dst.cut),
                   *((l,-c*den) for l,c in dst.terms)])

class Rewriter:
    def __init__(self,rows):
        self.source_rows=rows
        self.rules=[]
        self.reverse=defaultdict(list)
        seen=set()
        for i,r in enumerate(rows):
            terms=tuple(sorted(linear(r['row']).items()))
            if not terms or terms in seen: continue
            seen.add(terms)
            j=len(self.rules)
            self.rules.append((i,terms))
            for l,c in terms:
                if l!=-1:
                    self.reverse[l].append((j,c))

    def limit(self,t,threshold,side,*,width=24,depth=35,actions=72,max_scale=1000):
        src=tuple(sorted(t.items()))
        def rank(t):
            lo,hi=bounds(dict(t))
            objective=max(0,threshold-lo) if side=='lower' else max(0,hi-threshold+1)
            return objective, hi-lo, len(t), max((abs(c) for l,c in t if l!=-1),default=0)
        visited={src}
        best=(src,())
        beam=[best]
        if rank(src)[0]==0:
            return dict(t),()
        for _ in range(depth):
            found={}
            for point,trace in beam:
                w=dict(point)
                opts=set()
                for l,c in point:
                    for j,coef in self.reverse[l]:
                        if c%coef==0 and abs(c//coef)<=max_scale:
                            opts.add((j,-c//coef))
                def estimate(act):
                    j,sc=act
                    row=self.rules[j][1]
                    gain=sum(abs(w.get(l,0))-abs(w.get(l,0)+sc*c) for l,c in row if l!=-1)
                    return -gain,j,sc
                for j,sc in heapq.nsmallest(actions,opts,key=estimate):
                    index,rule=self.rules[j]
                    u=dict(w)
                    for l,c in rule:
                        value=u.get(l,0)+sc*c
                        if value: u[l]=value
                        else: u.pop(l,None)
                    if len(u)>max(len(src)*2,16):
                        continue
                    state=tuple(sorted(u.items()))
                    if state not in visited and state not in found:
                        found[state]=trace+((index,sc),)
            beam=heapq.nsmallest(width,found.items(),key=lambda x:(rank(x[0]),x[0]))
            if not beam: break
            visited.update(x for x,_ in beam)
            if rank(beam[0][0])<rank(best[0]):
                best=beam[0]
            if rank(best[0])[0]==0:
                break
        return dict(best[0]),best[1]

    def recheck(self,n,g,start,final,steps):
        now=Counter(start)
        for ix,factor in steps:
            rule=self.source_rows[ix]
            leaves=sorted({p&~1 for p in rule['leaves'] if p>=2})
            if len(leaves)>8:
                raise ValueError('Local certificate too large')
            check=[(c, None if l==-1 else table(n,g,leaves,l)) for l,c in rule['row']]
            for j in range(1<<len(leaves)):
                if sum(c if u is None else c*((u>>j)&1) for c,u in check)!=0:
                    raise ValueError('Incorrect proposed local affine identity')
            for l,c in linear(rule['row']).items():
                now[l]+=factor*c
        if {k:v for k,v in now.items() if v}!=final:
            raise ValueError('Linear search replay mismatch')

def local_threshold(n,g,a,T,side,b=None):
    if b is None:
        b=Builder(n); b.gates=g[:]; b.canon={p:2*(n+i+1) for i,p in enumerate(g)}
    off=lin_offset(a)
    tokens=[]
    for l,c in sorted(a.items()):
        if l==-1: continue
        if c<0:
            off+=c; l^=1; c=-c
        tokens.extend((k,l) for k in range(c.bit_length()) if (c>>k)&1)
    tokens.sort()
    width=max(1,sum(1<<k for k,_ in tokens).bit_length()+1)
    z=pack(b,tokens,width)
    at=T-off
    if at<=0: less=0
    elif at>=1<<width: less=1
    else:
        eq=1; less=0
        for k in reversed(range(width)):
            t=(at>>k)&1
            if t: less=b.lor(less,b.land(eq,z['bits'][k]^1))
            eq=b.land(eq,z['bits'][k]^(t^1))
    root=less if side=='lower' else less^1
    return b,root,dict(pack=z,root=root,threshold=at,offset=off,side=side,
                       claims=f'value {">=" if side=="lower" else "<"} {T}')

def run_solver(solver,checker,here,seconds,mib):
    C=here/'mismatch.cnf'; L=here/'proof.lrat'
    tail=[str(C)] if nocert.enabled() else ['--lrat','--no-binary',str(C),str(L)]
    with (here/'solver.log').open('w') as log:
        call=['bash','-c','ulimit -f "$1"; shift; exec "$@"','bounded-solver',
              str(mib*1024),str(solver),*tail]
        try:
            rc=subprocess.run(call,timeout=seconds,stdout=log,stderr=subprocess.STDOUT).returncode
        except subprocess.TimeoutExpired:
            return 'timeout'
    if rc==10:
        return 'counterexample_to_local_abstraction'
    if rc!=20:
        return 'solver_no_verdict'
    if nocert.enabled():
        return 'rup_checked'
    with L.open() as f, (here/'proof-check.log').open('w') as log:
        rc=subprocess.run([str(checker),str(C)],stdin=f,stdout=log,stderr=subprocess.STDOUT,
                          timeout=max(30,seconds)).returncode
    if rc!=0: return 'rup_rejected'
    subprocess.run(['zstd','-q','--rm',str(L)],check=True)
    return 'rup_checked'

def run_edge(n,g,columns,s,d,folder,rewriter,solver,checker,seconds,max_width):
    folder.mkdir(parents=True)
    t=delta(s,d,columns)
    D=1<<(d.cut-s.cut)
    lim=(d.width+1)*D-s.width
    states={}
    for side,threshold in [('lower',0),('upper',lim)]:
        lo,hi=bounds(t)
        a,tr=t,()
        yes=lo>=threshold if side=='lower' else hi<threshold
        if not yes:
            a,tr=rewriter.limit(t,threshold,side,width=max_width,max_scale=2*D)
            rewriter.recheck(n,g,t,a,tr)
            lo,hi=bounds(a)
            yes=lo>=threshold if side=='lower' else hi<threshold
        here=folder/side;here.mkdir()
        trace=dict(source=s.encode(),dest=d.encode(),denominator=D,
                   side=side,threshold=threshold,initial=sorted(t.items()),
                   reduced=sorted(a.items()),bounds=[lo,hi],rewrites=tr)
        if yes:
            phase='arithmetic_screen_checked'
        else:
            b,root,query=local_threshold(n,g,a,threshold,side)
            C,live=dimacs(b.gates,n,root)
            (here/'mismatch.cnf').write_text(C)
            (here/'graph.hex').write_text(b.encode([root]).hex())
            (here/'nodes').write_text(' '.join(str(v-n-1) for v in live))
            trace.update(query=query,live_nodes=len(live))
            phase=run_solver(solver,checker,here,seconds,48)
        states[side]=phase
        save(here/'receipt.json',dict(trace,status=phase))
    accept={'rup_checked','arithmetic_screen_checked'}
    ok=all(x in accept for x in states.values())
    save(folder/'receipt.json',{'status':'cert_screen_pass' if ok else 'unclosed','checks':states,
                                'source':s.encode(),'dest':d.encode()})
    return ok, states

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('raw',type=Path);p.add_argument('frontier',type=Path);p.add_argument('roster',type=Path)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--solver',type=Path,required=True)
    p.add_argument('--checker',type=Path,default=HERE/'screen_rup.py')
    p.add_argument('--extra-affine',type=Path,nargs='*',default=[])
    p.add_argument('--seconds',type=int,default=12);p.add_argument('--beam',type=int,default=16)
    p.add_argument('--max-window',type=int,default=MAX_EDGE_WINDOW);p.add_argument('--jobs',type=int,default=4)
    p.add_argument('--extend',action='store_true',help='append new checks to an existing screened carry index')
    a=p.parse_args()
    manifest=json.loads(a.roster.read_text())
    sha=hashlib.sha256(a.raw.read_bytes()).hexdigest()
    if manifest['input_sha256']!=sha: p.error('roster does not match original')
    n0,g0,_=read(a.raw)
    n,g,_=read(a.frontier/'augmented.aig')
    if n!=n0 or g[:len(g0)]!=g0: p.error('augmented graph does not extend the original graph')
    data=json.loads((a.frontier/'weighted-frontiers.json').read_text())
    if not a.extend:
        a.out.mkdir(parents=True,exist_ok=False)
    rows=[json.loads(l) for f in [a.frontier/'affine.jsonl',*a.extra_affine] for l in f.read_text().splitlines() if l]
    rw=Rewriter(rows)
    start=Carry(0,0,0,())
    latest={start:None}
    seen=[]
    if a.extend:
        previous=json.loads((a.out/'index.json').read_text())
        if previous['original_sha256']!=sha:
            p.error('carry index does not match original')
        latest.update((Carry.from_record(dict(s,bracket_only=s['width'])),s['path'])
                      for s in previous['verified_up_to_screen_only'])
        seen=previous['attempts']
    attempted={(Carry.from_record(dict(x['base'],bracket_only=x['base']['width'])),
                Carry.from_record(dict(x['target'],bracket_only=x['target']['width']))) for x in seen}
    batch=len(seen)
    candidates=sorted({Carry.from_record(x) for x in manifest['exact']+manifest['interval']},
                      key=lambda x:(x.cut,x.width,x.offset,x.terms))
    def record():
        save(a.out/'index.json',{'original_sha256':sha,'verified_up_to_screen_only':
                    [dict(x.encode(),path=latest[x]) for x in latest],'attempts':seen,
                    'qualification':'carry arithmetic/RUP screening only; not Lean'})
    record()
    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        for j,target in enumerate(candidates):
            if a.extend and target in latest:
                continue
            opts=sorted((x for x in latest if 0<target.cut-x.cut<=a.max_window
                         and (x,target) not in attempted),
                        key=lambda x:(target.cut-x.cut+x.width*3,x.width,-x.cut,x.terms))[:a.jobs]
            items=[]
            for k,lo in enumerate(opts):
                name=f'cut{target.cut}-{j}-via{lo.cut}-{k}'
                if a.extend:
                    name=f'extend-{batch}-{name}'
                folder=a.out/name
                fut=pool.submit(run_edge,n,g,data['after'],lo,target,folder,rw,a.solver.resolve(),
                                a.checker.resolve(),a.seconds,a.beam)
                items.append((lo,folder,fut))
            for lower,folder,fut in items:
                ok,states=fut.result()
                seen.append({'base':lower.encode(),'target':target.encode(),'checks':states,'path':folder.name,
                             'status':'screened' if ok else 'unclosed'})
                if ok and target not in latest:
                    latest[target]=folder.name
            record()
            print(f'cut {target.cut} width {target.width} accepted {target in latest}',flush=True)

if __name__=='__main__':
    main()
