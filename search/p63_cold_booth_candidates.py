"""No-hint radix-8 feature search: sampling proposes, exact SAT and LRAT check decide."""
import argparse
from collections import defaultdict
import hashlib,json,random,subprocess
from pathlib import Path
from aigio import Builder,read

VALUES=tuple(range(-4,5))
def lp(i):return 2*(i+1) if i>=0 else 0
def fanin(g,n,lit):
    todo=[lit//2]; gates=set(); pi=set()
    while todo:
        i=todo.pop()
        if i==0:continue
        if i<=n:pi.add(i);continue
        if i in gates:continue
        gates.add(i)
        todo.extend(p//2 for p in g[i-n-1])
    return gates,pi
def signed_eval(n,g,words,mask):
    v=[0]+words
    def val(l):return v[l//2]^(mask if l&1 else 0)
    for x,y in g:v.append(val(x)&val(y))
    return v
def bits(ec,vec,k=1):
    return sum(((int(x)>>k)&1)<<j for j,x in enumerate(vec))
def samples(na,nb,size,seed):
    rng=random.Random(seed)
    return [(rng.getrandbits(na),rng.getrandbits(nb)) for _ in range(size)]
def digits(x,j):
    z=3*j
    def b(k):return 0 if k<0 else (x>>k)&1
    return b(z-1)+b(z)+2*b(z+1)-4*b(z+2)
def control_pins(width,row,offset=0):
    return [lp(offset+3*row+j) if 0<=3*row+j<width else 0 for j in (-1,0,1,2)]

def selectors(b,na,row,offset=0):
    w=control_pins(na,row,offset)
    s=dict.fromkeys(VALUES,0)
    for d in range(16):
        a=[(d>>j)&1 for j in range(4)]
        cell=1
        for l,k in zip(w,a):cell=b.land(cell,l^(1-k))
        value=a[0]+a[1]+2*a[2]-4*a[3]
        s[value]=b.lor(s[value],cell)
    return s,w[3]
def mkref(b,na,nb,F):
    W=nb+3
    A=[lp(na+i) if i<nb else 0 for i in range(W)]
    B2=[0]+A[:-1];B4=[0,0]+A[:-2]
    B3=b.ripple(zip(A,B2))
    if F[0]=='triple':return B3[F[1]]
    _,j,kind,k=F
    s,sign=selectors(b,na,j)
    if kind=='select': return s[k]
    if kind=='unsigned_mag':
        return s[k] if k==0 else b.lor(s[k],s[-k])
    if kind=='sign_control': return sign
    negative=0
    for d in VALUES:
        if d<0:negative=b.lor(negative,s[d])
    if kind=='sign_math':return negative
    mag=[0]*W
    for d,vec in zip(range(1,5),(A,B2,B3,B4)):
        p=b.lor(s[d],s[-d])
        mag=[b.lor(y,b.land(p,x)) for x,y in zip(vec,mag)]
    if kind=='bit_magnitude':return mag[k]
    sign=sign if kind=='bit_inverted_control' else negative
    adjusted=[b.lxor(x,sign) for x in mag]
    if kind=='bit_twos':
        adjusted=b.ripple(zip(adjusted,[sign]+[0]*(W-1)))
    return adjusted[k]

def signatures(P,na,nb):
    W=nb+3
    A,B=zip(*P)
    mag3=[3*b for b in B]
    for k in range(W): yield ('triple',k),bits(None,mag3,k)
    for j in range((na+3)//3):
        d=[digits(a,j) for a in A]
        ctrl=[(a>>(3*j+2))&1 for a in A]
        neg=[int(x<0)for x in d]
        for k in VALUES:
            yield ('row',j,'select',k),bits(None,[x==k for x in d],0)
        for k in range(5):
            yield ('row',j,'unsigned_mag',k),bits(None,[abs(x)==k for x in d],0)
        yield ('row',j,'sign_control',0),bits(None,ctrl,0)
        yield ('row',j,'sign_math',0),bits(None,neg,0)
        mag=[abs(x)*b for x,b in zip(d,B)]
        twos=[x*b for x,b in zip(d,B)]
        invM=[x^(-y) for x,y in zip(mag,neg)]
        invC=[x^(-y) for x,y in zip(mag,ctrl)]
        for k in range(W):
            for kind,word in [('bit_magnitude',mag),('bit_inverted_math',invM),('bit_inverted_control',invC),('bit_twos',twos)]:
                yield ('row',j,kind,k),bits(None,word,k)

def cnf(n,g,r,path):
    live,_=fanin(g,n,r)
    def enc(l):return (-1 if l&1 else 1)*(1+l//2)
    with path.open('w') as f:
        f.write(f'p cnf {n+len(g)+1} {2+3*len(live)}\n-1 0\n{enc(r)} 0\n')
        for v in sorted(live):
            x,y=map(enc,g[v-n-1]);z=v+1
            f.write(f'{-z} {x} 0\n{-z} {y} 0\n{z} {-x} {-y} 0\n')

def main():
    p=argparse.ArgumentParser()
    p.add_argument('aig',type=Path);p.add_argument('--a-width',type=int,required=True);p.add_argument('--b-width',type=int,required=True)
    p.add_argument('--samples',type=int,default=384);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--sat-budget',type=int,default=0);p.add_argument('--solver',type=Path)
    p.add_argument('--rup-checker',type=Path)
    args=p.parse_args()
    n,G,O=read(args.aig);na,nb=args.a_width,args.b_width
    assert na+nb==n and na>0 and nb>0 and args.samples>0
    P=samples(na,nb,args.samples,0x239031)+samples(na,nb,args.samples,0xFE49827)
    mask=(1<<len(P))-1
    words=[bits(None,[q[t] for q in P],i) for t,w in enumerate((na,nb)) for i in range(w)]
    v=signed_eval(n,G,words,mask)
    lookup=defaultdict(list)
    for i in range(n+1,len(v)):
        if v[i] in (0,mask):continue
        lookup[v[i]].append(2*i)
        lookup[v[i]^mask].append(2*i+1)
    def find_matches(assignments,recoder_width,data_width):
        matches=[]
        for feature,sig in signatures(assignments,recoder_width,data_width):
            if sig not in lookup:
                continue
            hits=[]
            for lit in lookup[sig][:6]:
                gates,pi=fanin(G,n,lit)
                hits.append((len(gates),len(pi),lit))
            gcount,support,lit=min(hits)
            matches.append(dict(feature=list(feature),literal=lit,cone_gates=gcount,support=support,
                                matches=len(lookup[sig]),status='sample_match'))
        return matches

    candidates=find_matches(P,na,nb)
    swapped=find_matches([(y,x) for x,y in P],nb,na)
    b=Builder(n);b.gates=G[:]
    b.canon={a:2*(n+j+1) for j,a in enumerate(G)}
    args.out.mkdir(exist_ok=True,parents=True)
    if args.sat_budget:
        assert args.solver and args.rup_checker
        used=set(); count=0
        for k,row in enumerate(sorted(candidates,key=lambda c:(c['support'],c['cone_gates'],c['literal']))):
            l=row['literal']
            if l in used:continue
            used.add(l);count+=1
            if count>args.sat_budget:break
            r=mkref(b,na,nb,row['feature'])
            row['reference_literal']=r
            bad=b.lxor(l,r)
            a=args.out/'obligations'/str(count);a.mkdir(exist_ok=True,parents=True)
            P=a/'mismatch.cnf';L=a/'proof.lrat'
            cnf(n,b.gates,bad,P)
            (a/'combined.aig').write_bytes(b.encode([l,r,bad]))
            with (a/'solve.log').open('w') as log:
                try:
                    res=subprocess.run([str(args.solver),'--lrat','--no-binary',str(P),str(L)],timeout=20,stdout=log,stderr=subprocess.STDOUT)
                    if res.returncode==20:
                        out=subprocess.run([str(args.rup_checker),str(P)],stdin=L.open('rb'),stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=25)
                        (a/'check.log').write_text(out.stdout)
                        row['status']= 'exact_RUP' if out.returncode==0 else 'certificate_rejected'
                    else:row['status']='SAT' if res.returncode==10 else 'solver_failed'
                except subprocess.TimeoutExpired:row['status']='timeout'
            row['obligation']=str(a.relative_to(args.out))
    book= {'original_sha256':hashlib.sha256(args.aig.read_bytes()).hexdigest(),'inputs':n,'outputs':O,
           'sampling_assignments':len(P) if isinstance(P,list) else 2*args.samples,
           'candidates':candidates,'swapped_candidates':swapped}
    (args.out/'results.json').write_text(json.dumps(book,indent=2)+'\n')
    from collections import Counter
    print('feature families',Counter(c['feature'][2] if c['feature'][0]=='row' else 'triple' for c in candidates))
    print('status',Counter(c['status'] for c in candidates))

if __name__=='__main__':main()
