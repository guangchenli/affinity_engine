#!/usr/bin/env python3
"""Refine abstract one-unit carries with local endpoint certificates.

The recursive lower obligation only references the previous interval plus its
digit. Candidate cubes are learned from regenerated simulations; completeness
is determined by exact proofs, never the simulations.
"""
import argparse,json,heapq,random,hashlib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict, deque
import numpy as np
from aigio import read
from carry_edges import Carry,Rewriter,bounds,delta,local_threshold,run_solver
from p63_certify_sparse_carry import cone,dimacs
from run_raw_frontier import save

def state(r):
    return Carry(r['cut'],r['offset'],r['width'],tuple(map(tuple,r['terms'])))

def sampled(n,g,columns,cut,size):
    rng=random.Random(901735)
    points=[]
    for j in range(size):
        p,q=rng.getrandbits(n),rng.getrandbits(n)
        points.append((p,p&q,p|q)[j%3])
    M=(1<<size)-1
    # Construct bit signatures linearly in sample size before bit packing.
    cols=np.transpose(np.array([[(p>>j)&1 for j in range(n)] for p in points],dtype=np.uint8))
    sig=[0]+[int.from_bytes(np.packbits(r,bitorder='little').tobytes(),'little') for r in cols]
    def sv(l): return sig[l//2]^(M if l&1 else 0)
    for l,r in g:
        sig.append(sv(l)&sv(r))
    def arr(l):
        raw=sv(l).to_bytes((size+7)//8,'little')
        return np.unpackbits(np.frombuffer(raw,dtype=np.uint8),bitorder='little')[:size].astype(np.int64)
    rc={0:np.zeros(size,dtype=np.int64)}
    cols={}
    for k,l,c in columns:
        cols.setdefault(k,[]).append((l,c))
    for j in range(cut):
        w=rc[j].copy()
        for l,c in cols.get(j,[]):
            w+=c*arr(l)
        rc[j+1]=w//2
    return sig,M,arr,rc

def scores(arr,t,size):
    out=np.full(size,t.get(-1,0),dtype=np.int64)
    for l,c in t.items():
        if l!=-1: out+=c*arr(l)
    return out

def mask(arr):
    return int.from_bytes(np.packbits(arr.astype(np.uint8),bitorder='little').tobytes(),'little')

def cubes(sig,M,n,groot,wanted,wrong,nodes,beam):
    if not wanted or not wrong:
        return []
    feat={}
    for v in sorted(set(range(1,n+1))|set(nodes)):
        if v>n+len(groot):continue
        for ph in (0,1):
            l=2*v+ph;s=sig[v]^(M if ph else 0)
            if s&wanted==wanted and s&wrong!=wrong:
                feat.setdefault(s&wrong,l)
    pool=sorted(feat.items(),key=lambda x:(x[0].bit_count(),x[1]))[:1200]
    front=[(wrong,())];visited={wrong};sol=[]
    for _ in range(7):
        nxt={}
        for remain,seq in front:
            for bits,l in pool:
                y=remain&bits
                if y in visited:continue
                hit=tuple(sorted((*seq,l)))
                if y==0:
                    sol.append(hit)
                elif y not in nxt or hit<nxt[y]:
                    nxt[y]=hit
        if sol:break
        front=heapq.nsmallest(beam,nxt.items(),key=lambda p:(p[0].bit_count(),p[1]))
        visited.update(r for r,q in front)
        if not front:break
    return sorted(set(sol),key=lambda q:(len(q),q))[:12]

def implied(g,n,l):
    "Unit consequences of asserting a literal. Return a checkable trail."
    clauses=[]
    where=defaultdict(list)
    def add(*ls):
        row=tuple(dict.fromkeys(z for z in ls if z))
        if 1 in row or any(z^1 in row for z in row):return
        j=len(clauses);clauses.append(row)
        for z in row:where[z].append(j)
    for k,(x,y) in enumerate(g,n+1):
        z=2*k
        add(z^1,x);add(z^1,y);add(z,x^1,y^1)
    values={0:0}; reasons=[]; q=deque([(l,None)])
    def value(l):
        v=values.get(l//2)
        return None if v is None else (v^(l&1))
    while q:
        v,via=q.popleft()
        x=value(v)
        if x==1:continue
        if x==0:return values,reasons,True
        values[v//2]=1^(v&1)
        reasons.append((v,via))
        for j in where[v^1]:
            c=clauses[j]
            if any(value(t)==1 for t in c):continue
            inline=[t for t in c if value(t) is None]
            if not inline:return values,reasons,True
            if len(inline)==1:q.append((inline[0],c))
    return values,reasons,False

def substitute(a,known):
    new={}
    use=[]
    off=a.get(-1,0)
    for l,c in a.items():
        if l==-1:continue
        if l//2 in known:
            value=known[l//2]^(l&1)
            off+=value*c
            use.append((l,value))
        else:new[l]=c
    if off:new[-1]=off
    return new,use

class Refiner:
    def __init__(self,n,g,g0,columns,rw,solver,checker,seconds,beam,out):
        self.n=n;self.g=g;self.g0=g0;self.columns=columns;self.rw=rw
        self.solver=solver;self.checker=checker;self.seconds=seconds;self.beam=beam;self.out=out
    def solve(self,b,root,folder,trace):
        folder.mkdir(parents=True,exist_ok=False)
        cnf,live=dimacs(b.gates,b.n,root)
        (folder/'graph.hex').write_text(b.encode([root]).hex())
        (folder/'nodes').write_text(' '.join(str(k-b.n-1) for k in live))
        (folder/'mismatch.cnf').write_text(cnf)
        status=run_solver(self.solver,self.checker,folder,self.seconds,64)
        save(folder/'receipt.json',dict(trace,status=status,root=root,live=len(live)))
        return status=='rup_checked'
    def shrink(self,start,threshold,side,P):
        end,trace=self.rw.limit(start,threshold,side,width=self.beam,depth=40,max_scale=2*P)
        self.rw.recheck(self.n,self.g,start,end,trace)
        return end,trace
    def range(self,r,threshold,side,folder,P,b=None,condition=1):
        # The Lean bound checker replays unconditional affine rewrites.
        # Express the guard in the SAT query so every accepted bound can be replayed.
        reduced,rewrites=self.shrink(r,threshold,side,P)
        b,violate,trace=local_threshold(self.n,self.g,reduced,threshold,side,b=b)
        info=dict(initial=sorted(r.items()),reduced=sorted(reduced.items()),
                  rewrite=rewrites,comparison=trace,assumption=condition)
        return self.solve(b,b.land(violate,condition),folder,info)
    def equality(self,r,k,P,b=None):
        # Share the smaller of the two independently reduced affine forms
        # between both comparisons. Each trace is separately rechecked.
        l,ltr=self.shrink(r,k,'lower',P)
        h,htr=self.shrink(r,k+1,'upper',P)
        t,tr=min(((l,ltr),(h,htr)),key=lambda z:(len(z[0]),bounds(z[0])[1]-bounds(z[0])[0]))
        b,v,down=local_threshold(self.n,self.g,t,k,'lower',b=b)
        b,w,up=local_threshold(self.n,self.g,t,k+1,'upper',b=b)
        return b,b.land(v^1,w^1),dict(initial=sorted(r.items()),reduced=sorted(t.items()),rewrites=tr,
                                       lower=down,upper=up)
    def correction(self,chain,desired,b,cond,folder):
        if len(chain)<2:
            return False
        base,dest=chain[-2:]
        P=1<<(dest.cut-base.cut)
        R=delta(base,dest,self.columns)
        side='lower' if desired else 'upper'
        threshold=P-base.width if desired else P
        # Suffices except at R=P-1 when the previous state is itself in an interval.
        if not self.range(R,threshold,side,folder/'coarse',P,b=b,condition=cond):
            return False
        if not base.width:
            return True
        b,end,info=self.equality(R,P-1,P,b=b)
        next_cond=b.land(cond,end)
        folder.mkdir(parents=True,exist_ok=True)
        save(folder/'endpoint.json',dict(info,root=end,combined_condition=next_cond))
        return self.correction(chain[:-1],desired,b,next_cond,folder/'inner')
    def check_endpoint(self,chain,terminal,R,P,sig,fullmask,arr,quot,desired,M):
        trigger=-1 if desired else P-1
        folder=self.out/('lower-endpoint' if desired else 'upper-endpoint')
        folder.mkdir()
        b,root,receipt=self.equality(R,trigger,P)
        H=mask(scores(arr,R,M)==trigger)
        src=chain[-1]
        f=scores(arr,dict(src.terms)|{-1:src.offset},M)
        delta_q=quot[src.cut]-f
        opposite=mask(delta_q!=desired)
        if H&opposite:
            save(folder/'status.json',{'reason':'sample refutes endpoint candidate',
                 'counterexamples':(H&opposite).bit_count()})
            return False
        found=cubes(sig,fullmask,self.n,self.g0,H,opposite,cone(b.gates,b.n,root),self.beam)
        for j,C in enumerate(found):
            c=1
            for l in C: c=b.land(c,l)
            p=folder/f'branch{j}'
            if not self.solve(b,b.land(root,c^1),p/'implies_guard',
                              dict(receipt,guard=C,condition=root,guard_lit=c,
                                   endpoint=trigger,source=src.encode(),dest=terminal.encode())):
                continue
            if self.correction(chain,desired,b,c,p/'remainder'):
                save(folder/'status.json',{'guard':C,'path':p.name,'qualified':'screened'})
                return True
        # A witness-free sample is not a proof. Try a direct local endpoint
        # check as a fallback without assigning any cut lit by hand.
        direct=folder/'direct-remainder'
        direct.mkdir()
        save(direct/'selector.json',dict(receipt,root=root))
        ok=self.correction(chain,desired,b,root,direct)
        save(folder/'status.json',{'learned_cubes':len(found),'path':'direct-remainder','closed':ok})
        return ok
    def bridge(self,chain,dst,size):
        source=chain[-1]
        P=1<<(dst.cut-source.cut)
        R=delta(source,dst,self.columns)
        self.out.mkdir(parents=True,exist_ok=False)
        lo=self.range(R,-1,'lower',self.out/'coarse-lower',P)
        hi=self.range(R,P,'upper',self.out/'coarse-upper',P)
        if not lo or not hi:
            return False
        sig,M,arr,quot=sampled(self.n,self.g,self.columns,dst.cut,size)
        with ThreadPoolExecutor(max_workers=2) as pool:
            x=[pool.submit(self.check_endpoint,chain,dst,R,P,sig,M,arr,quot,desired,size) for desired in (1,0)]
            return all(z.result() for z in x)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('raw',type=Path);p.add_argument('front',type=Path);p.add_argument('roster',type=Path)
    p.add_argument('screened',type=Path);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--solver',type=Path,required=True);p.add_argument('--checker',type=Path,required=True)
    p.add_argument('--seconds',type=int,default=55);p.add_argument('--beam',type=int,default=28)
    p.add_argument('--attempts',type=int,default=5);p.add_argument('--samples',type=int,default=65536)
    p.add_argument('--prefer-short-chain',action='store_true')
    p.add_argument('--extend',action='store_true',help='try previously untested refinements in the existing output')
    p.add_argument('--stop-after-success',action='store_true')
    a=p.parse_args()
    supported=json.loads(a.screened.read_text())
    candidates=json.loads(a.roster.read_text())
    sha=hashlib.sha256(a.raw.read_bytes()).hexdigest()
    assert supported['original_sha256']==candidates['input_sha256']==sha
    n,g0,_=read(a.raw);N,g,_=read(a.front/'augmented.aig');assert n==N and g[:len(g0)]==g0
    columns=json.loads((a.front/'weighted-frontiers.json').read_text())['after']
    rows=[json.loads(l)for f in sorted(a.front.glob('affine*.jsonl')) for l in f.read_text().splitlines()if l]
    rw=Rewriter(rows)
    a.out.mkdir(exist_ok=a.extend,parents=True)
    parents={state(z['target']):state(z['base']) for z in reversed(supported['attempts']) if z['status']=='screened'}
    closed={state(z) for z in supported['verified_up_to_screen_only']}
    index=a.out/'index.json'
    history=json.loads(index.read_text())['attempts'] if a.extend and index.exists() else []
    tried={(state(r['src']),state(r['dst'])) for r in history}
    work=[]
    for d in [Carry.from_record(x) for x in candidates['exact']]:
        if d in closed: continue
        for s in closed:
            if s.width==1 and 0<d.cut-s.cut<=16 and (s,d) not in tried:
                chain=[s]
                while chain[-1].width:
                    chain.append(parents[chain[-1]])
                chain.reverse()
                work.append((d,s,chain))
    width=json.loads((a.front/'weighted-frontiers.json').read_text())['width']
    work.sort(key=lambda i:(i[0].cut < 7*width//8, i[0].cut-i[1].cut+(14*len(i[2]) if a.prefer_short_chain else 0),len(i[2]),i[0].cut,i[1].terms))
    for k,(d,s,chain) in enumerate(work[:a.attempts],start=len(history)):
        folder=a.out/f'try{k}-{s.cut}-{d.cut}'
        R=Refiner(n,g,g0,columns,rw,a.solver.resolve(),a.checker.resolve(),a.seconds,a.beam,folder)
        ok=R.bridge(chain,d,a.samples)
        entry={'src':s.encode(),'dst':d.encode(),'status':'screened' if ok else 'unclosed','path':folder.name}
        history.append(entry)
        save(index,{'attempts':history,'qualification':'external checked screening, not Lean'})
        print(entry,flush=True)
        if ok and a.stop_after_success:
            break

if __name__=='__main__':
    main()
