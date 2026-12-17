"""Build a reference with only trace-certified compressor rewrites of its word frontier."""
import argparse,json,hashlib,subprocess,itertools
from collections import Counter
from pathlib import Path
from aigio import Builder,read
from booth_splice import make_rows,parity_vector
from partial_product_model import row_layout
from booth_candidates import samples,signed_eval,cnf
from input_spec import legacy_unsigned,mac_unsigned,InputSpec

def table(n,g,stop,lit):
    mem={0:0}; L=len(stop);mask=(1<<(1<<L))-1
    for j,v in enumerate(stop): mem[v//2]=sum(((k>>j)&1)<<k for k in range(1<<L))
    def ev(l):
        i=l//2
        if i not in mem:
            assert n<i<=n+len(g), "incomplete local cut"
            a,b=g[i-n-1];mem[i]=ev(a)&ev(b)
        return mem[i]^(mask if l&1 else 0)
    return ev(lit)

def verify_step(g,n,x,j):
    leaf=j['leaves']
    assert 1<=len(leaf)<=7 and len(leaf)==len(set(leaf))
    a=x['consumed'];s=x['sum'];ks=x.get('carry_terms',[x['carry']])
    bits=[table(n,g,leaf,l)for l in [*a,s,*ks]]
    for i in range(1<<len(leaf)):
        v=[(t>>i)&1 for t in bits]
        assert sum(v[:len(a)])==v[len(a)]+2*sum(v[len(a)+1:])
    assert 0<=x['column']

def run():
    p=argparse.ArgumentParser()
    p.add_argument('aig',type=Path);p.add_argument('splice_summary',type=Path)
    p.add_argument('affine',type=Path);p.add_argument('peel',type=Path)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--solver',type=Path,required=True)
    p.add_argument('--seconds',type=int,default=45)
    q=p.parse_args()
    n,G,O=read(q.aig); book=json.loads(q.splice_summary.read_text())
    assert book['original_sha256']==hashlib.sha256(q.aig.read_bytes()).hexdigest()
    na,nb=book['input_widths'];nc=book.get('c_width',0);assert na+nb+nc==n
    if 'spec' in book:
        spec=InputSpec.from_obj(book['spec']).validate(pi_count=n)
    else:
        spec=mac_unsigned(na,nb,nc,0,0) if nc else legacy_unsigned(na,nb,0,0)
    h=json.loads(q.peel.read_text());m=[json.loads(x)for x in q.affine.read_text().splitlines()if x.strip()]
    bound=book['product_bit']+1
    b=Builder(n);b.gates=G[:];b.canon={x:2*(n+j+1) for j,x in enumerate(G)}
    model=book.get('model','radix8')
    swapped=book.get('swap_operands',False)
    rows=make_rows(b,spec,swapped,book.get('math_sign_rows',[]),model)
    shifts=row_layout(model,spec,swapped)
    fixed={}
    for group in book['group_records']:
        if group['status']=='exact_RUP':
            for j,k,l,_ in group['group']:fixed[j,k]=l
    vals=Counter();unmatched=0
    for j,(neg,ds) in enumerate(rows):
        shift=shifts[j]
        if shift>=bound:continue
        neg=fixed.get((j,-1),neg)
        if neg:vals[shift,neg]+=1
        for k in range(bound-shift):
            if k<len(ds):
                if (j,k) not in fixed:unmatched+=1
                l=fixed.get((j,k),ds[k])
            else:l=neg
            if l:vals[shift+k,l]+=1
    for step in h['steps']:
        verify_step(G,n,step,m[step['source_rule']])
        col=step['column']
        for l in step['consumed']:
            assert vals[col,l]>0
            vals[col,l]-=1
        vals[col,step['sum']]+=1
        if col+1<bound:
            for l in step.get('carry_terms',[step['carry']]):vals[col+1,l]+=1
    heap=[[]for _ in range(bound+1)]
    for (c,l),ncopy in sorted(vals.items()):
        assert ncopy>=0
        heap[c].extend(itertools.repeat(l,ncopy))
    for i in range(bound):
        pcol=heap[i]
        while len(pcol)>2:
            x,y,z=pcol.pop(),pcol.pop(),pcol.pop()
            s,c=b.full_adder(x,y,z)
            if s:pcol.append(s)
            if c:heap[i+1].append(c)
    r=b.ripple(tuple((h+[0,0])[:2]) for h in heap[:bound])[-1]
    sig=book['original_output']
    P=samples(spec,900,287386,n)
    mask=(1<<len(P))-1
    vv=signed_eval(n,b.gates,parity_vector(spec,P,n),mask)
    exp=sum((((a*b+(rest[0] if nc else 0))>>(bound-1))&1)<<i
            for i,(a,b,*rest) in enumerate(P))
    assert vv[r//2]^(mask if r&1 else 0)==exp, 'peeled reference failed an independent arithmetic cross-check'
    z=b.lxor(r,sig)
    q.out.mkdir(exist_ok=True,parents=True)
    c=q.out/'comparison.cnf'
    cnf(n,b.gates,z,c)
    (q.out/'comparison.aig').write_bytes(b.encode([sig,r,z]))
    status='not_run'
    if q.seconds:
        with (q.out/'diagnostic.log').open('w') as log:
            try:
                v=subprocess.run([str(q.solver),str(c)],timeout=q.seconds,stdout=log,stderr=subprocess.STDOUT).returncode
                status='UNSAT_unchecked' if v==20 else ('SAT' if v==10 else 'failed')
            except subprocess.TimeoutExpired:status='timeout'
    report=dict(signed_partial_products_spliced=len(fixed),
        checked_compressor_applications=len(h['steps']),opaque_feature_slots=unmatched,
        reference_secondary_simulations=len(P),ref=r,raw=sig,miter=z,diagnostic_status=status)
    (q.out/'summary.json').write_text(json.dumps(report,indent=2)+'\n')
    print(report)

if __name__=='__main__':run()
