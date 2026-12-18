"""Find partial product signals by simulation, with optional local SAT checks."""
import argparse
from collections import defaultdict
import hashlib,json,subprocess
from pathlib import Path
from aigio import Builder,read
from partial_product_model import MODELS, STRIDE, row_count, row_width
from input_spec import (pi_literal, legacy_unsigned, mac_unsigned, sample_operands,
                        pack_operand_inputs, operand_roles, load_input_spec, proof_identity)
from solver_budget import budget_args, hang_seconds
import nocert

def lp(i):return pi_literal(i) if i>=0 else 0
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
def samples(spec,size,seed,pi_count):
    return sample_operands(spec,size,seed,pi_count=pi_count)
def digits(x,j,stride=3):
    z=stride*j
    def b(k):return 0 if k<0 else (x>>k)&1
    return b(z-1)+sum((1<<k)*b(z+k) for k in range(stride-1))-(1<<(stride-1))*b(z+stride-1)
def control_pins(operand,row,stride=3):
    # Out-of-range *window* bits take the operand MSB under signedness (the Booth
    # recoder then decodes the signed value exactly, so no recoder correction row
    # is needed). The negative-index overlap of row 0 is the base case and stays 0.
    msb=operand.pu_literal(operand.width-1) if operand.signed else 0
    def pin(idx):
        if idx<0: return 0
        return operand.pu_literal(idx) if idx<operand.width else msb
    pins=[pin(stride*row+j) for j in range(-1,stride)]
    if stride==1: return pins
    return pins if stride==3 else [*pins[:2],0,pins[-1]]

def selectors(b,operand,row,stride=3):
    w=control_pins(operand,row,stride)
    if stride==2:
        w=[w[0],w[1],w[3]]
    limit=1<<(stride-1)
    s=dict.fromkeys(range(-limit,limit+1),0)
    for d in range(1<<(stride+1)):
        a=[(d>>j)&1 for j in range(stride+1)]
        cell=1
        for l,k in zip(w,a):cell=b.land(cell,l^(1-k))
        value=a[0]+sum((1<<k)*a[k+1] for k in range(stride-1))-limit*a[-1]
        s[value]=b.lor(s[value],cell)
    return s,w[-1]
def mkref(b,spec,F,model='radix8',swap_operands=False):
    recoder,data=operand_roles(spec,swap_operands)
    if F[0]=='row' and F[2]=='cross':
        # Positive single-bit cross row q = a.MSB ∧ b.MSB (logical operands, so
        # a swap is transparent). Whether it is a physical alias or a virtual
        # term, the reference AIG always carries this gate.
        return b.land(recoder.pu_literal(recoder.width-1),data.pu_literal(data.width-1))
    if model=='simple':
        _,j,_,k=F
        if j<recoder.width:
            return b.land(recoder.pu_literal(j),data.pu_literal(k))
        # Signed correction rows (decision A-1): the row bit is the magnitude
        # gated by the operand sign and flipped by it, ``σ ∧ ¬m_k``.
        if recoder.signed and j==recoder.width:
            sigma=recoder.pu_literal(recoder.width-1)
            return b.lxor(b.land(sigma,data.pu_literal(k)),sigma)
        sigma=data.pu_literal(data.width-1)
        return b.lxor(b.land(sigma,recoder.pu_literal(k)),sigma)
    stride=STRIDE[model]
    W=row_width(model,data.width)
    A=[data.pu_literal(i) if i<data.width else 0 for i in range(W)]
    B2=[0]+A[:-1];B4=[0,0]+A[:-2]
    if stride==1: words=(A,)
    elif model=='radix8': words=(A,B2,b.ripple(zip(A,B2)),B4)
    else: words=(A,B2)
    if F[0]=='triple':return words[2][F[1]]
    _,j,kind,k=F
    s,sign=selectors(b,recoder,j,stride=stride)
    if kind=='select': return s[k]
    if kind=='unsigned_mag':
        return s[k] if k==0 else b.lor(s[k],s[-k])
    if kind=='sign_control': return sign
    negative=0
    for d in s:
        if d<0:negative=b.lor(negative,s[d])
    if kind=='sign_math':return negative
    mag=[0]*W
    for d,vec in enumerate(words,1):
        p=b.lor(s[d],s[-d])
        mag=[b.lor(y,b.land(p,x)) for x,y in zip(vec,mag)]
    if kind=='bit_magnitude':return mag[k]
    sign=sign if kind=='bit_inverted_control' else negative
    adjusted=[b.lxor(x,sign) for x in mag]
    if kind=='bit_twos':
        adjusted=b.ripple(zip(adjusted,[sign]+[0]*(W-1)))
    return adjusted[k]

def signatures(P,na,nb,model='radix8',recoder_signed=False,data_signed=False,cross=None):
    W=row_width(model,nb)
    A=[p[0] for p in P]; B=[p[1] for p in P]
    if model=='simple':
        a_words=[bits(None,A,j) for j in range(na)]
        b_words=[bits(None,B,k) for k in range(nb)]
        for j,a_word in enumerate(a_words):
            for k,b_word in enumerate(b_words):
                yield ('row',j,'bit_inverted_control',k),a_word & b_word
        # Signed simple correction rows reuse the bit_inverted_control family:
        # the recoder sign flips the data word (row ``na``) and the data sign
        # flips the recoder word (row ``na + [recoder signed]``).
        if recoder_signed:
            sigma=[(x>>(na-1))&1 for x in A]
            for k in range(nb):
                b_word=[s & (1-((y>>k)&1)) for s,y in zip(sigma,B)]
                yield ('row',na,'bit_inverted_control',k),bits(None,b_word,0)
        if data_signed:
            sigma=[(x>>(nb-1))&1 for x in B]
            row=na+(1 if recoder_signed else 0)
            for k in range(na):
                a_word=[s & (1-((y>>k)&1)) for s,y in zip(sigma,A)]
                yield ('row',row,'bit_inverted_control',k),bits(None,a_word,0)
        if cross is not None:
            yield from _cross_signature(cross,A,B,na,nb)
        return
    stride=STRIDE[model]
    limit=1<<(stride-1)
    if model=='radix8':
        mag3=[3*b for b in B]
        for k in range(W): yield ('triple',k),bits(None,mag3,k)
    for j in range(row_count(model,na)):
        d=[digits(a,j,stride) for a in A]
        ctrl=[(a>>(stride*j+stride-1))&1 for a in A]
        neg=[int(x<0)for x in d]
        for k in range(-limit,limit+1):
            yield ('row',j,'select',k),bits(None,[x==k for x in d],0)
        for k in range(limit+1):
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
    if cross is not None:
        yield from _cross_signature(cross,A,B,na,nb)

def _cross_signature(cross,A,B,na,nb):
    """Signature of the positive single-bit cross term ``s_a ∧ s_b``."""
    sigma_a=[(x>>(na-1))&1 for x in A]
    sigma_b=[(y>>(nb-1))&1 for y in B]
    yield ('row',cross,'cross',0),bits(None,[sa&sb for sa,sb in zip(sigma_a,sigma_b)],0)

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
    p.add_argument('aig',type=Path);p.add_argument('--input-spec',type=Path)
    p.add_argument('--a-width',type=int);p.add_argument('--b-width',type=int)
    p.add_argument('--c-width',type=int,help='addend width for R = A*B + C (default: none)')
    p.add_argument('--samples',type=int,default=384);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--sat-budget',type=int,default=0);p.add_argument('--solver',type=Path)
    p.add_argument('--rup-checker',type=Path)
    p.add_argument('--conflicts',type=int,default=None,
                   help='cap CaDiCaL conflicts per query instead of time (0 = use AFFINITY_ENGINE_CONFLICTS; else time)')
    p.add_argument('--model',choices=('auto',*MODELS),default='radix8')
    p.add_argument('--product-bit',type=int)
    args=p.parse_args()
    n,G,O=read(args.aig)
    if args.input_spec:
        spec=load_input_spec(args.input_spec).validate(pi_count=n)
    else:
        if args.a_width is None or args.b_width is None:
            p.error('pass --input-spec or --a-width and --b-width')
        na_w,nb_w,nc_w=args.a_width,args.b_width,args.c_width or 0
        if not (na_w>0 and nb_w>0 and nc_w>=0 and na_w+nb_w+nc_w==n):
            p.error('operand widths disagree with the AIG input count')
        spec=mac_unsigned(na_w,nb_w,nc_w,args.product_bit or 0,0) if nc_w else legacy_unsigned(na_w,nb_w,args.product_bit or 0,0)
    na,nb=spec.a.width,spec.b.width;nc=spec.c.width if spec.c else 0
    args.product_bit=spec.result_bit
    if args.samples<=0:
        p.error('--samples must be positive')
    result_width=spec.result_width
    if args.product_bit is not None and not 0<=args.product_bit<result_width:
        p.error('--product-bit is outside the result width')
    P=samples(spec,args.samples,0x239031,n)+samples(spec,args.samples,0xFE49827,n)
    mask=(1<<len(P))-1
    words=pack_operand_inputs(spec,P,n)
    v=signed_eval(n,G,words,mask)
    lookup=defaultdict(list)
    for i in range(n+1,len(v)):
        if v[i] in (0,mask):continue
        lookup[v[i]].append(2*i)
        lookup[v[i]^mask].append(2*i+1)
    def find_matches(assignments,recoder_width,data_width,model,recoder_signed=False,data_signed=False,cross=None):
        matches=[]
        for feature,sig in signatures(assignments,recoder_width,data_width,model,recoder_signed,data_signed,cross):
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

    alternatives=MODELS if args.model=='auto' else (args.model,)
    swapped_points=[(p[1],p[0],*p[2:]) for p in P]
    cov_target=min(args.product_bit if args.product_bit is not None else na+nb-1, na+nb-1)
    models={}
    for model in alternatives:
        from partial_product_model import row_kinds
        kinds=row_kinds(model,spec,False)
        cross=kinds.index('cross') if 'cross' in kinds else None
        kinds_swap=row_kinds(model,spec,True)
        cross_swap=kinds_swap.index('cross') if 'cross' in kinds_swap else None
        direct=find_matches(P,na,nb,model,spec.a.signed,spec.b.signed,cross)
        # The swapped orientation searches recoder=B (width ``nb``) against
        # data=A (width ``na``), so it must carry the *exchanged* signedness and
        # its own cross-row index (a signed result's cross/correction families
        # are otherwise never generated and ``best_rows`` can never pick swap).
        # ``simple`` stays direct-only: its AND/correction/cross gates are
        # commutative-canonical (``a_j·B`` and ``b_j·A`` rebuild to the *same*
        # gate set), so a swap-built ``simple`` AIG closes with ``swap=False`` and
        # a certificate audited end-to-end; only the Booth models need the swap
        # search (and only they can physically differ).
        swapped=(find_matches(swapped_points,nb,na,model,spec.b.signed,spec.a.signed,cross_swap)
                 if model!='simple' else [])
        def coverage(matches,recoder,data):
            target=cov_target
            stride=STRIDE[model]
            slots=[(j,k) for j in range(row_count(model,recoder))
                   for k in range(row_width(model,data)) if stride*j+k<=target]
            found=defaultdict(int)
            for c in matches:
                f=c['feature']
                if f[0]=='row' and f[2] in ('bit_inverted_control','bit_inverted_math') and stride*f[1]+f[3]<=target:
                    found[f[1],f[2]]+=1
            return sum(max(found[j,'bit_inverted_control'],found[j,'bit_inverted_math'])
                       for j in range(row_count(model,recoder))) / len(slots)
        models[model]=(max(coverage(direct,na,nb),coverage(swapped,nb,na)), direct, swapped)
    model=max(models,key=lambda name:models[name][0])
    _,candidates,swapped=models[model]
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
            r=mkref(b,spec,row['feature'],model)
            row['reference_literal']=r
            bad=b.lxor(l,r)
            a=args.out/'obligations'/str(count);a.mkdir(exist_ok=True,parents=True)
            P=a/'mismatch.cnf';L=a/'proof.lrat'
            cnf(n,b.gates,bad,P)
            (a/'combined.aig').write_bytes(b.encode([l,r,bad]))
            with (a/'solve.log').open('w') as log:
                extra=budget_args(args.conflicts);wall=hang_seconds(args.conflicts,20)
                try:
                    tail=[*extra,str(P)] if nocert.enabled() else ['--lrat','--no-binary',*extra,str(P),str(L)]
                    res=subprocess.run([str(args.solver),*tail],timeout=wall,stdout=log,stderr=subprocess.STDOUT)
                    if res.returncode==20:
                        if nocert.enabled():
                            row['status']='exact_RUP'
                        else:
                            out=subprocess.run([str(args.rup_checker),str(P)],stdin=L.open('rb'),stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=25)
                            (a/'check.log').write_text(out.stdout)
                            row['status']= 'exact_RUP' if out.returncode==0 else 'certificate_rejected'
                    else:row['status']='SAT' if res.returncode==10 else 'solver_failed'
                except subprocess.TimeoutExpired:row['status']='timeout'
            row['obligation']=str(a.relative_to(args.out))
    raw_sha=hashlib.sha256(args.aig.read_bytes()).hexdigest()
    book= {'original_sha256':raw_sha,'inputs':n,'outputs':O,
           'sampling_assignments':len(P) if isinstance(P,list) else 2*args.samples,
           'candidates':candidates,'swapped_candidates':swapped,
           **({'c_width':nc} if nc else {}),
           'model':model,'model_coverage':{name:value[0] for name,value in models.items()},
           'spec':spec.obj(),**proof_identity(raw_sha,spec)}
    (args.out/'results.json').write_text(json.dumps(book,indent=2)+'\n')
    from collections import Counter
    print('feature families',Counter(c['feature'][2] if c['feature'][0]=='row' else 'triple' for c in candidates))
    print('status',Counter(c['status'] for c in candidates))

if __name__=='__main__':main()
