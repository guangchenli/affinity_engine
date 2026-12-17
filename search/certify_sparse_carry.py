"""Construct exact local mismatch proofs for sampled affine carry candidates."""
from collections import Counter
import argparse,json,os,subprocess,resource
from pathlib import Path
from aigio import Builder,read
import nocert

CONFLICT_HANG_SECONDS=int(os.environ.get('AFFINITY_ENGINE_HANG_SECONDS','600') or '600')

def pack(b,terms,w):
 actual=list(terms); seq=[]; H=[[]for _ in range(w+1)]
 for c,l in terms:H[c].append(l)
 def step(c,x,y,z):
  s,k=b.full_adder(x,y,z)
  for l in (x,y,z):
   if l:actual.remove((c,l))
  actual[0:0]=[(c,s),(c+1,k)]
  seq.append((c,x,y,z,s,k))
  return s,k
 for c in range(w):
  while len(H[c])>2:
   sm,cr=step(c,H[c].pop(),H[c].pop(),H[c].pop())
   if sm:H[c].append(sm)
   if cr:H[c+1].append(cr)
 bits=[];ca=0
 for c in range(w):
  q=(H[c]+[0,0])[:2]
  sm,ca=step(c,*q,ca)
  bits.append(sm)
 assert ca==0 and not H[w]
 assert Counter((c,l) for c,l in actual if l)==Counter((c,l) for c,l in enumerate(bits) if l)
 return dict(initial=terms,final=actual,seq=seq,bits=bits)

def cone(g,n,root,stops=()):
 live=set();todo=[root//2]
 while todo:
  v=todo.pop()
  if v<=n or v in live or v in stops:continue
  live.add(v);todo.extend(x//2 for x in g[v-n-1])
 return sorted(live)

def gate_cofactors(builder, root, cut):
    """Substitute both values of an internal cut, sharing unaffected fanins."""
    n, gates = builder.n, builder.gates
    cut //= 2
    cofactors = {cut: (0, 1)}
    pins = {2 * cut}

    def value(lit, bit):
        pair = cofactors.get(lit // 2)
        return lit if pair is None else pair[bit] ^ (lit & 1)

    for node in cone(gates, n, root):
        if node == cut:
            continue
        x, y = gates[node - n - 1]
        if x // 2 not in cofactors and y // 2 not in cofactors:
            continue
        pins.update(lit & ~1 for lit in (x, y) if lit > 1 and lit // 2 not in cofactors)
        cofactors[node] = tuple(builder.land(value(x, bit), value(y, bit)) for bit in (0, 1))
    if cut <= n or root // 2 not in cofactors:
        raise ValueError('Expected an internal AND gate in the selected cone')
    return value(root, 0), value(root, 1), sorted(pins)

def dimacs(g,n,root,stops=(),required=()):
 live=cone(g,n,root,stops)
 if required: live=sorted(set(live).union(required))
 def enc(l):return (l//2+1)*(-1 if l&1 else 1)
 clauses=[(-1,)]
 for v in live:
  x,y=map(enc,g[v-n-1]);z=v+1
  clauses.extend([(-z,x),(-z,y),(z,-x,-y)])
 clauses.append((enc(root),))
 return 'p cnf '+str(n+len(g)+1)+' '+str(len(clauses))+'\n'+''.join(' '.join(map(str,row))+' 0\n'for row in clauses),live

def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('directory',type=Path);p.add_argument('solver',type=Path)
 p.add_argument('--after',type=int,default=8);p.add_argument('--seconds',type=int,default=12)
 p.add_argument('--conflicts',type=int,default=5000000,help='cap CaDiCaL conflicts per query instead of time (default 5000000)')
 o=p.parse_args(); d=o.directory
 front=json.loads((d/'frontier.json').read_text())['after']
 n,g,_=read(d/'reference-augmented.aig')
 n0,g0,_=read(d/'original.aig')
 assert n==n0 and g[:len(g0)]==g0
 C=json.loads((d/'fit-result.json').read_text())['records']
 for r in C:
  if r['cut']<=o.after or r.get('errors')!=0:continue
  cut=r['cut'];bias=sum(-c for _,c in r['terms'] if c<0)-r['offset']
  if bias<0: continue
  # Carry terms may reference the augmented frontier's correction signals, not
  # only the original gate prefix: this builder and the CNF below both evaluate
  # on the augmented graph, whose literal range is 2*(n+len(g)+1).  The
  # original graph is still required to be a prefix (checked above).
  assert all(0<=l<2*(n+len(g)+1) and l%2==0 for l,_ in r['terms'])
  A=[(k,l) for k,l,w in front if k<cut for _ in range(w)]
  L=A+[(cut+k,1) for k in range(bias.bit_length()) if (bias>>k)&1]
  R=[(0,l^(c<0)) for l,c in r['terms'] for _ in range(abs(c))]
  w=max(sum(1<<k for k,_ in L).bit_length()-cut,sum(1<<k for k,_ in R).bit_length())+1
  b=Builder(n);b.gates=g[:];b.canon={p:2*(i+n+1)for i,p in enumerate(g)}
  l=pack(b,L,cut+w);rr=pack(b,R,w)
  root=0; pairs=[];tree='(.leaf 0)'
  for x,y in zip(l['bits'][cut:],rr['bits']):
   if x==y:
    pairs.append([x,y,0,0,0]);continue
   a=b.land(x,y^1);z=b.land(x^1,y);bad=b.lor(a,z)
   pairs.append([x,y,bad,a,z])
   if bad==0 or bad==root:continue
   if root==0:tree=f'(.leaf {bad})';root=bad
   else:
    new=b.lor(root,bad)
    assert new&1 and new!=root and new!=bad
    p0=b.gates[new//2-n-1][0]
    e=f'(.leaf {bad})'
    tree=f'(.or {new} {tree} {e})' if p0==root^1 else f'(.or {new} {e} {tree})'
    root=new
  target=d/f'exact-sparse-cut{cut}';target.mkdir(exist_ok=False)
  (target/'graph.hex').write_text(b.encode([root]).hex())
  cnf,live=dimacs(b.gates,n,root)
  (target/'mismatch.cnf').write_text(cnf)
  (target/'nodes').write_text(' '.join(str(v-n-1) for v in live))
  (target/'candidate.json').write_text(json.dumps(dict(cut=cut,bias=bias,start=A,compareL=l,compareR=rr,pairs=pairs,root=root,tree=tree,candidate=r),indent=2))
  def limits():resource.setrlimit(resource.RLIMIT_FSIZE,(3<<20,3<<20))
  try:
   nconf=int(o.conflicts or os.environ.get('AFFINITY_ENGINE_CONFLICTS','0') or '0')
  except ValueError:
   raise SystemExit('AFFINITY_ENGINE_CONFLICTS must be an integer')
  if nconf<0:
   raise SystemExit('--conflicts must be nonnegative')
  budget=['-c',str(nconf)] if nconf>0 else ['-t',str(o.seconds)]
  wall=max(o.seconds,CONFLICT_HANG_SECONDS) if nconf>0 else o.seconds+60
  with (target/'solver.log').open('w') as log:
   tail=[*budget,str(target/'mismatch.cnf')] if nocert.enabled() else ['--lrat','--no-binary',*budget,str(target/'mismatch.cnf'),str(target/'proof.lrat')]
   try:
    rc=subprocess.run([str(o.solver.resolve()),*tail],stdout=log,stderr=subprocess.STDOUT,preexec_fn=limits,timeout=wall).returncode
   except subprocess.TimeoutExpired:
    rc='timeout'
  print('CUT',cut,'local_nodes',len(live),'solver_exit',rc,'candidate-only until checked',flush=True)

if __name__=='__main__':main()
