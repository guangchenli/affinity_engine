"""Sample-only candidate discovery for sparse signed carry amounts.

Find affine integer combinations of *original* gate values, then test on
independent inputs and feed survivors to exact certificate generation.
No solver status or simulation result here is a proof.
"""
from pathlib import Path
from collections import defaultdict
from hashlib import sha256
import argparse, json, random
import numpy as np
from scipy.optimize import linprog, milp, LinearConstraint, Bounds
from scipy.sparse import csc_matrix
from aigio import read
from carry_bound import prefix_carry_is_zero
from carry_sampling import make_points as makepoints, special_vectors

# Cost the LP pays for an augmented-graph signal so an original-gate solution is
# still preferred whenever one exists.  Original in-window gates cost 1, other
# original gates 4; admitting augmented signals only ever restores dimensions the
# original gates provably lack (signed Booth high-bit correction rows).
AUGMENTED_COST = 8.
# How many preceding frontier columns count as "neighbouring" in the second
# augmented fallback before the expensive OMP/MILP pool is attempted.
AUGMENTED_WINDOW = 6

def bits(n,g,points):
 m=(1<<len(points))-1
 u=[0]+[sum(((p>>i)&1)<<j for j,p in enumerate(points)) for i in range(n)]
 support=[0]+[1<<k for k in range(n)]
 for a,b in g:
  u.append((u[a//2]^(m if a&1 else 0))&(u[b//2]^(m if b&1 else 0)))
  support.append(support[a//2]|support[b//2])
 return u,m,support

def vec(b,v):
 return np.frombuffer(int.to_bytes(b,(v+7)//8,'little'),dtype=np.uint8).copy()

def arr(u,n):
 return np.unpackbits(vec(u,n),bitorder='little')[:n].astype(np.int64)

def lowest_output(n,g,outs):
 first=[len(outs)+5]*(n+len(g)+1)
 for i,l in enumerate(outs):
  first[l//2]=min(first[l//2],i)
 for v in range(n+len(g),n,-1):
  for l in g[v-n-1]:
   first[l//2]=min(first[l//2],first[v])
 return first

def make_local_fit(n,g,outs,ga,bycolumn,last):
 first=lowest_output(n,g,outs)
 # Keep the local LP's random-first samples separate from the global fitter.
 points=[]
 for seed in (190917,923106):
  rng=random.Random(seed)
  points.extend(rng.getrandbits(n) for _ in range(512))
 points.extend(special_vectors(n))
 u,mask,support=bits(n,ga,points)
 N=len(points)
 targets=[np.zeros(N,dtype=np.int64)]
 for j in range(last):
  total=targets[-1].copy()
  for l,c in bycolumn[j]:
   total+=c*arr(u[l//2]^(mask if l&1 else 0),N)
  targets.append(total>>1)

 n_orig=n+len(g)
 def frontier_augmented(k,lo):
  # Whitelist *only* the augmented-graph variables the frontier's own ``after``
  # columns below a cut actually reference.  A signed Booth splice keeps its
  # high-bit correction row out of the original AIG (see booth_splice.py), so a
  # high exact-carry target is inexpressible over original gates alone and needs
  # exactly these missing dimensions.  The pool is read from the real frontier,
  # never from the whole augmented AIG, so no later reference-product node with
  # no proof value can enter the candidate set.
  return list(dict.fromkeys(l>>1 for j in range(max(0,lo),max(0,k))
                            for l,c in bycolumn[j] if l>>1>n_orig))

 def fit(k,bound,extra=()):
  y=targets[k]
  for a,b in ((0,1),(1,2),(2,4)):
   ids=list(dict.fromkeys(
        [v for v in range(1,n_orig+1)
         if not support[v]&~bound and u[v] not in (0,mask)
         and (k-a<=first[v]<=k+b or (v<=n and first[v]>=k-16))]
        +[v for v in extra if not support[v]&~bound and u[v] not in (0,mask)]))
   m=len(ids)
   if not m:continue
   X=np.array([arr(u[v],N) for v in ids]).T
   L=min(m,320)
   W=np.c_[np.ones(L),X[:L],-X[:L]]
   cost=np.r_[0.,np.tile([(1. if first[v]>=k else 4.) if v<=n_orig
                          else AUGMENTED_COST for v in ids],2)]
   res=linprog(cost,A_eq=W,b_eq=y[:L],bounds=[(None,None)]+[(0,4)]*(2*m),
               options={'maxiter':100000,'simplex_dual_edge_weight_strategy':'dantzig'})
   if res.x is None:continue
   coef=np.rint(res.x[1:m+1]-res.x[m+1:]).astype(np.int64)
   offset=round(res.x[0])
   if np.all(X@coef+offset==y):
    return dict(cut=k,pool=m,status=int(res.status),samples=N,errors=0,
                offset=offset,terms=[(2*v,int(c)) for v,c in zip(ids,coef) if c],
                method='local-lp',evidence='affine')
  return None
 return fit,frontier_augmented

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('original',type=Path); p.add_argument('augmented',type=Path);p.add_argument('frontier',type=Path)
p.add_argument('--first',type=int,default=4);p.add_argument('--last',type=int,default=20)
p.add_argument('--only',type=int,nargs='+')
p.add_argument('--pool',type=int,default=384)
p.add_argument('--omp-steps',type=int,default=18)
p.add_argument('--max-coeff',type=int,default=2);p.add_argument('--max-l1',type=int,default=16)
p.add_argument('--seconds',type=float,default=1.5)
p.add_argument('--out',type=Path,required=True)
o=p.parse_args()
n,g,outs=read(o.original);na,ga,_=read(o.augmented)
assert n==na and ga[:len(g)]==g
frontier=json.loads(o.frontier.read_text()); terms=frontier['after']
assert all(w>=0 and w<frontier['width'] and 0<=l<2*(n+len(ga)+1) and c>0 for w,l,c in terms if w<o.last)
pts=makepoints(n,512,190917)+makepoints(n,512,923106)
u,mask,support=bits(n,ga,pts)
n_orig=n+len(g)
def literal(l):return u[l//2]^(mask if l&1 else 0)
N=len(pts)
train=512
records=[]
# Exact column recurrence on sampled inputs avoids large-word overflow:
# floor((fraction_less_than_one + q + count)/2) = floor((q+count)/2).
queued={}
target=np.zeros(N,dtype=np.int64)
scope=0; bycolumn=defaultdict(list)
for w,l,c in terms:bycolumn[w].append((l,c))
for j in range(o.last):
 C=np.zeros(N,dtype=np.int64)
 for l,c in bycolumn[j]:
  C+=arr(literal(l),N)*c; scope|=support[l//2]
 target=(target+C)>>1
 queued[j+1]=(target.copy(),scope)
local_fit,frontier_augmented=make_local_fit(n,g,outs,ga,bycolumn,o.last)
for k in (o.only or range(o.first,o.last+1)):
 y,bound=queued[k]
 # Structural prefix bound: the column sum below cut k cannot reach 2**k, so the
 # carry out of that prefix is identically zero. This is provable from the
 # normalized frontier weights alone and must be preferred over any sample-only
 # fit, because a sampled alias to a constant target is otherwise
 # indistinguishable from the real constant carry.
 if prefix_carry_is_zero(terms,k):
  row=dict(cut=k,pool=0,status=0,samples=N,errors=0,offset=0,terms=[],
           method='prefix-bound',evidence='prefix-bound')
  records.append(row);print(row,flush=True);continue
 # Sampled-constant target: keep the constant carry as an explicit candidate so
 # the external screen -- not the sample -- decides, and so a direct alias
 # cannot silently displace a genuinely constant carry. This is retained
 # alongside any alias/affine candidate for the same cut.
 if int(max(y))==int(min(y)):
  row=dict(cut=k,pool=0,status=0,samples=N,errors=0,offset=int(max(y)),terms=[],
           method='constant',evidence='constant')
  records.append(row);print(row,flush=True)
 if int(max(y))<=1 and int(min(y))>=0:
  wanted=int.from_bytes(np.packbits(y.astype(np.uint8),bitorder='little').tobytes(),'little')
  candidates=list(dict.fromkeys([*range(1,n_orig+1),*frontier_augmented(k,0)]))
  aliases=[2*v+o0 for v in candidates if not support[v]&~bound for o0 in (0,1) if (u[v]^(mask if o0 else 0))==wanted]
  if aliases:
   l=min(aliases,key=lambda k:(support[k//2].bit_count(),k))
   row=dict(cut=k,pool=len(aliases),status=0,samples=N,errors=0,offset=l%2,terms=[(l&~1,-1 if l&1 else 1)],direct=True,evidence='alias')
   records.append(row);print(row,flush=True);continue
 row=local_fit(k,bound)
 if row is None:
  # Progressive augmented fallback: first the immediately preceding frontier
  # column's augmented correction signals, then a few neighbouring columns, and
  # only then the expensive OMP/MILP pool.  An original-gate solution, when one
  # exists, has already been returned by the legacy call above.
  near=frontier_augmented(k,k-1)
  if near:
   row=local_fit(k,bound,near)
  if row is None:
   wide=frontier_augmented(k,k-AUGMENTED_WINDOW)
   if wide:
    row=local_fit(k,bound,wide)
 if row is not None:
  records.append(row);print(row,flush=True);continue
 # Normalize sign through coefficients and deduplicate sampled signatures only.
 by={}
 for v in dict.fromkeys([*range(1,n_orig+1),*frontier_augmented(k,0)]):
  if support[v]&~bound or u[v] in (0,mask):continue
  key=min(u[v],u[v]^mask)
  if key not in by or (support[v].bit_count(),v)<(support[by[key]].bit_count(),by[key]):
   by[key]=v
 ids=sorted(by.values())
 if not ids:
  records.append(dict(cut=k,pool=0,status='no_candidates'));continue
 X=np.array([arr(u[j],N) for j in ids]).T
 original_pool=len(ids)
 if len(ids)>o.pool:
  T=X[:train].astype(np.float64)
  T-=T.mean(axis=0)
  norm=np.linalg.norm(T,axis=0)
  den=np.maximum(norm,1e-12)
  obs=y[:train].astype(np.float64)
  obs-=obs.mean()
  base=np.abs(T.T@obs)/den
  order=np.argsort(-base,kind='stable')
  best={}
  result=None
  rem=obs.copy();choose=[]
  for i in range(o.omp_steps):
   sc=(T.T@rem)/den
   sel=np.argsort(-np.abs(sc),kind='stable')
   for rank,j in enumerate(sel[:30]):
    if int(j) not in best:best[int(j)]=(rank,i)
    else:best[int(j)]=min(best[int(j)],(rank,i))
   j=next(int(j)for j in sel if int(j) not in choose)
   choose.append(j)
   U=T[:,choose]
   beta=np.linalg.lstsq(U,obs,rcond=None)[0]
   rem=obs-U@beta
   coeff=np.rint(beta).astype(np.int64)
   offset=int(np.rint(y[:train].mean()-X[:train,choose].mean(axis=0)@coeff))
   if np.sum(abs(coeff))<=o.max_l1 and all(abs(x)<=o.max_coeff for x in coeff) and np.all(X[:,choose]@coeff+offset==y):
    result=dict(cut=k,pool=len(choose),status=0,samples=N,errors=0,offset=offset,
                terms=[(2*ids[q],int(v)) for q,v in zip(choose,coeff) if v], method='greedy-integer',
                evidence='affine')
    break
   if np.linalg.norm(rem)<1e-9:break
  else:
   result=None
  if 'result' in locals() and result is not None:
   records.append(result);print(result,flush=True)
   del result
   continue
  # Keep OMP basis, its alternatives, and ranked correlation as independent sources.
  pick=list(dict.fromkeys(choose+[int(k)for k in order[:o.pool//3]]+
          [i for i,_ in sorted(best.items(),key=lambda z:z[1])]+list(map(int,order))))
  pick=sorted(pick[:o.pool])
  X=X[:,pick];ids=[ids[j]for j in pick]
 # Split coefficients into positive and negative parts for a true L1 budget.
 W=np.c_[np.ones(N,dtype=np.int64),X,-X]
 weights=np.r_[0.,np.ones(2*len(ids))]
 cap=np.r_[o.max_l1+int(max(y)),np.full(2*len(ids),o.max_coeff)]
 lo=np.r_[-cap[0],np.zeros(2*len(ids))]
 selected=list(range(train));res=None
 for turn in range(3):
  Z=np.r_[W[selected],weights[None,:]]
  c=LinearConstraint(csc_matrix(Z),np.r_[y[selected],-np.inf],np.r_[y[selected],o.max_l1])
  res=milp(weights,integrality=np.ones(len(weights)),bounds=Bounds(lo,cap),constraints=c,
           options={'time_limit':o.seconds,'mip_rel_gap':0.0,'random_seed':0})
  if res.x is None:break
  coef=np.rint(res.x).astype(np.int64)
  bad=np.flatnonzero(W@coef!=y)
  if not len(bad):break
  selected+=bad.tolist()[:128]
 row=dict(cut=k,pool=len(ids),original_pool=original_pool,max_quantile=int(max(y)),status=int(res.status),samples=N,evidence='affine')
 if res.x is not None:
  coef=np.rint(res.x).astype(np.int64)
  d=coef[1:1+len(ids)]-coef[1+len(ids):]
  row.update(errors=int(np.sum(W@coef!=y)),offset=int(coef[0]),terms=[(2*j,int(v)) for j,v in zip(ids,d) if v])
 # Rescue a fit that produced no sample-exact candidate -- whether the MILP
 # stopped on its time limit or finished with a sub-optimal incumbent -- so the
 # candidate set does not depend on whether a wall-clock timeout happened.
 if row.get('errors')!=0 and original_pool>o.pool:
  probe=[i for i,j in enumerate(pick) if j in best and best[j][0]<10]
  m=len(probe)
  if 0<m<=128:
   cols=np.r_[0,1+np.array(probe),1+len(ids)+np.array(probe)]
   root=milp(weights[cols],integrality=1,bounds=Bounds(lo[cols],cap[cols]),
             constraints=LinearConstraint(c.A[:,cols],c.lb,c.ub),
             options={'node_limit':1,'mip_rel_gap':0.0,'random_seed':0})
   if root.success:
    coef=np.rint(root.x).astype(np.int64)
    if np.all(W[:,cols]@coef==y):
     d=coef[1:1+m]-coef[1+m:]
     row.update(pool=m,status=int(root.status),method='omp-root',errors=0,
                offset=int(coef[0]),terms=[(2*ids[i],int(v)) for i,v in zip(probe,d) if v],
                evidence='affine')
 records.append(row)
 print(row,flush=True)
o.out.write_text(json.dumps(dict(input_sha=sha256(o.original.read_bytes()).hexdigest(),records=records,qualification='sample candidates only'),indent=2)+'\n')
