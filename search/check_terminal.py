#!/usr/bin/env python3
"""Check the retained output against an already established exact carry."""
import argparse,json,hashlib
from pathlib import Path
from aigio import Builder,read
from carry_edges import run_solver
from certify_sparse_carry import dimacs
from run_raw_frontier import save

MAX_TERMINAL_WIDTH = 13

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('raw',type=Path);p.add_argument('front',type=Path);p.add_argument('screened',type=Path)
    p.add_argument('--solver',type=Path,required=True);p.add_argument('--checker',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--seconds',type=int,default=30)
    p.add_argument('--conflicts',type=int,default=5000000,help='cap CaDiCaL conflicts per query instead of time (default 5000000)')
    a=p.parse_args()
    src=json.loads((a.front/'summary.json').read_text());sha=hashlib.sha256(a.raw.read_bytes()).hexdigest()
    identity={k:src[k] for k in ('raw_sha256','spec_sha256','spec_version') if k in src}
    d=json.loads(a.screened.read_text());assert d['original_sha256']==src['original_sha256']==sha
    k=src['product_bit']
    exact=[r for r in d['verified_up_to_screen_only'] if r['cut']<=k and r['width']==0]
    candidates=sorted((r for r in exact if k-r['cut']<MAX_TERMINAL_WIDTH),
                      key=lambda r:-r['cut'])[:3]
    a.out.mkdir(exist_ok=False)
    if not candidates:
        reason='no_exact_carry_in_terminal_window' if exact else 'no_certified_exact_terminal_carry'
        save(a.out/'result.json',{'status':reason,'cut':k,'closed_by_external_screen':False,'attempts':[],
                                  **identity,
                                  'highest_exact_cut':max((r['cut'] for r in exact),default=None)})
        return 2
    n,g,o=read(a.raw);m,G,_=read(a.front/'augmented.aig')
    assert m==n and G[:len(g)]==g
    col=json.loads((a.front/'weighted-frontiers.json').read_text())['after']
    records=[]
    for j,c in enumerate(candidates):
        b=Builder(n);b.gates=G[:];b.canon={z:2*(n+i+1) for i,z in enumerate(G)}
        dist=k-c['cut']; width=dist+1; modulus=1<<width
        const=c['offset']; weights={}
        for l,coef in c['terms']:weights[l]=weights.get(l,0)+coef
        for w,l,m in col:
            if c['cut']<=w<=k:
                weights[l]=weights.get(l,0)+(m<<(w-c['cut']))
        tokens=[];heap=[[]for _ in range(width+1)]
        for l,x in sorted(weights.items()):
            x%=modulus
            if x*2>modulus:
                x-=modulus
            if x<0:
                const+=x;l^=1;x=-x
            for w in range(width):
                if x>>w&1 and l:
                    heap[w].append(l);tokens.append((w,l))
        const%=modulus
        for w in range(width):
            if const>>w&1:heap[w].append(1);tokens.append((w,1))
        carry=0;steps=[];sum_bits=[]
        for w in range(width):
            h=heap[w]
            while len(h)>2:
                x,y,z=h.pop(),h.pop(),h.pop()
                s,k0=b.full_adder(x,y,z)
                if s:h.append(s)
                if k0:heap[w+1].append(k0)
                steps.append((w,x,y,z,s,k0))
            x,y=(h+[0,0])[:2]
            s,k0=b.full_adder(x,y,carry)
            steps.append((w,x,y,carry,s,k0))
            sum_bits.append(s);carry=k0
        level=sum_bits[-1]
        start=const
        trace=steps
        base=o[src['output_index']]
        root=b.lxor(level,base)
        out=a.out/f'candidate-{j}';out.mkdir()
        cnf,live=dimacs(b.gates,n,root)
        (out/'mismatch.cnf').write_text(cnf)
        (out/'graph.hex').write_text(b.encode([root]).hex())
        (out/'nodes').write_text(' '.join(str(v-n-1)for v in live))
        status=run_solver(a.solver.resolve(),a.checker.resolve(),out,a.seconds,32,a.conflicts)
        rec=dict(status=status,source=sha,output_index=src['output_index'],orig=base,window_width=width,
                 **identity,
                 normalized_const=start,normalized_terms=tokens,pack_trace=trace,word=sum_bits,
                 root=root,candidate=c,expected=level,path=out.name,
                 qualification='external RUP checked, not Lean')
        save(out/'receipt.json',rec);records.append(rec)
        if status=='rup_checked':
            break
    ok=any(r['status']=='rup_checked'for r in records)
    save(a.out/'result.json',{'attempts':records,'closed_by_external_screen':ok,**identity})
    return 0 if ok else 2

if __name__=='__main__':
    raise SystemExit(main())
