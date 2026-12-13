"""Search one-unit affine quotient brackets using simulation only.

A sample fit is a proposal. Never report a circuit proved from this tool.
Independent-sample counterexamples are added to later bounded MILP rounds.
"""
from collections import defaultdict
from pathlib import Path
import argparse,json,random
import numpy as np
from scipy.sparse import csc_matrix
from scipy.optimize import milp,LinearConstraint,Bounds
from aigio import read
p=argparse.ArgumentParser()
p.add_argument("folder",type=Path);p.add_argument("--cuts",type=int,nargs="+",required=True)
p.add_argument("--out",type=Path,required=True)
p.add_argument("--pool",type=int,default=160);p.add_argument("--time",type=int,default=4)
o=p.parse_args()
n,g,_=read(o.folder/"original.aig");N,gg,_=read(o.folder/"reference-augmented.aig")
assert N==n and gg[:len(g)]==g
terms=defaultdict(list)
for k,l,c in json.loads((o.folder/"frontier.json").read_text())["after"]:terms[k].append((l,c))
def dat(count,seed):
 rng=random.Random(seed);mask=(1<<count)-1
 pts=[rng.getrandbits(n) for _ in range(count)]
 u=[0]+[sum(((p>>j)&1)<<k for k,p in enumerate(pts))for j in range(n)]
 for a,b in gg:u.append((u[a//2]^(mask if a&1 else 0))&(u[b//2]^(mask if b&1 else 0)))
 def arr(v):return np.unpackbits(np.frombuffer(v.to_bytes((count+7)//8,'little'),dtype=np.uint8),bitorder='little')[:count]
 q=np.zeros(count,dtype=np.int64); y={}
 for k in range(max(o.cuts)):
  q=(q+sum(c*arr(u[l//2]^(mask if l&1 else 0)).astype(np.int64)for l,c in terms[k]))//2
  if k+1 in o.cuts:y[k+1]=q.copy()
 return u,mask,arr,y
U,M,B,Y=dat(640,171912)
VU,VM,VB,VY=dat(8192,819417)
candidates={}
for v in range(1,n+len(g)+1):
 sig=U[v]
 if sig not in (0,M):candidates.setdefault(min(sig,sig^M),v)
ids=list(candidates.values()); X=np.array([B(U[v])for v in ids],dtype=np.float64).T
S=X-X.mean(axis=0)
norm=np.maximum(1e-10,np.linalg.norm(S,axis=0))
output=[]
for k in o.cuts:
 y=Y[k].astype(np.float64)
 yy=y-y.mean(); e=yy.copy()
 chosen=set()
 for i in range(18):
  score=np.abs(S.T@e)/norm
  order=np.argsort(-score,kind='stable')
  chosen.update(order[:5])
  j=int(order[0]); a=S[:,j]; e-=(a@e)/(norm[j]*norm[j])*a
 score=np.abs(S.T@yy)/norm
 pool=list(dict.fromkeys(list(sorted(chosen))+list(np.argsort(-score,kind='stable')[:o.pool])))[:o.pool]
 V=X[:,pool]; m=V.shape[1]; H=np.c_[np.ones(len(y)),V,-V]
 obj=np.r_[0.,np.ones(2*m)]
 search=[];keep=list(range(192));fit=None;stress_keep=[];stress_rows=[]
 for iteration in range(4):
  K=H[keep];L=y[keep];U2=y[keep]+1
  if stress_keep:
   K=np.r_[K,np.array(stress_rows)];L=np.r_[L,VY[k][stress_keep]];U2=np.r_[U2,VY[k][stress_keep]+1]
  K=np.r_[K,obj[None,:]];L=np.r_[L,0];U2=np.r_[U2,16]
  sol=milp(obj,integrality=np.ones(len(obj)),bounds=Bounds(np.r_[-16.,np.zeros(2*m)],np.r_[24.,np.full(2*m,2.)]),constraints=LinearConstraint(csc_matrix(K),L,U2),options={"time_limit":o.time,"random_seed":0})
  if sol.x is None:break
  c=np.rint(sol.x).astype(np.int64); f=H@c
  bad=np.flatnonzero((f<y)|(f>y+1))
  coeff=c[1:m+1]-c[m+1:]
  error=np.full(len(VY[k]),c[0],dtype=np.int64)
  for a,b in zip(pool,coeff):
   if b:error+=b*VB(VU[ids[a]]).astype(np.int64)
  error-=VY[k]
  vbad=np.flatnonzero((error<0)|(error>1))
  fit=dict(cut=k,iteration=iteration,training_bad=len(bad),stress_bad=len(vbad),residual_min=int(error.min()),residual_max=int(error.max()),offset=int(c[0]),terms=[(2*ids[a],int(b)) for a,b in zip(pool,coeff)if b])
  search.append(fit)
  new=[int(v) for v in vbad if int(v) not in stress_keep][:80]
  for v in new:
   x=np.array([VB(VU[ids[a]])[v] for a in pool],dtype=np.float64)
   stress_rows.append(np.r_[1.,x,-x]);stress_keep.append(v)
  if not len(bad) and not new:break
  have=set(keep);keep+=list(v for v in bad if v not in have)[:80]
 rec=dict(cut=k,pool=m,fit=fit,detail=search)
 output.append(rec);print(rec,flush=True)
 o.out.write_text(json.dumps(dict(qualification="sample only; no proof",records=output),indent=2))
