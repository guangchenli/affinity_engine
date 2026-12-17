"""Discover exact two-literal repairs for Booth slots without an existing node."""
from __future__ import annotations
import argparse
from pathlib import Path
import hashlib
import json
from collections import defaultdict
from aigio import Builder, read
from booth_candidates import samples, signed_eval
from booth_splice import make_rows, parity_vector, solve_group
from input_spec import legacy_unsigned, mac_unsigned, InputSpec
from partial_product_model import row_layout

def main():
    p=argparse.ArgumentParser()
    p.add_argument("aig",type=Path)
    p.add_argument("prior",type=Path)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--solver",type=Path,required=True)
    p.add_argument("--check",type=Path,required=True)
    p.add_argument('--conflicts',type=int,default=None,
                   help='cap CaDiCaL conflicts per query instead of time (0 = use AFFINITY_ENGINE_CONFLICTS; else time)')
    p.add_argument('--local-triples', action='store_true')
    p.add_argument('--local-and-xor', action='store_true')
    a=p.parse_args()
    cfg=json.loads(a.prior.read_text())
    assert cfg['original_sha256']==hashlib.sha256(a.aig.read_bytes()).hexdigest()
    n,g,_=read(a.aig)
    b=Builder(n)
    b.gates=g[:]
    b.canon={k:2*(n+i+1) for i,k in enumerate(g)}
    if 'spec' in cfg:
        spec=InputSpec.from_obj(cfg['spec']).validate(pi_count=n)
    else:
        wa,wb=cfg['input_widths'];nc=cfg.get('c_width',0)
        spec=mac_unsigned(wa,wb,nc,0,0) if nc else legacy_unsigned(wa,wb,0,0)
    model=cfg.get('model','radix8')
    rows=make_rows(b,spec,cfg.get('swap_operands',False),cfg.get('math_sign_rows',[]),model)
    shifts=row_layout(model,spec,cfg.get('swap_operands',False))
    P=samples(spec,640,0x9ea33577,n)+samples(spec,640,0x2373eb92,n)
    mask=(1<<len(P))-1
    v=signed_eval(n,b.gates,parity_vector(spec,P,n),mask)
    by_signature=defaultdict(list)
    for k in range(n+len(g)+1):
        lo=v[k]
        by_signature[lo].append(2*k)
        by_signature[lo^mask].append(2*k+1)
    supports=[0]+[1<<j for j in range(n)]
    for l,r in b.gates:
        supports.append(supports[l//2]|supports[r//2])
    prior={(j,k) for e in cfg['group_records'] if e['status']=='exact_RUP' for j,k,_,_ in e['group']}
    out=[]
    checked=[]; records=[]
    for j,(_,row) in enumerate(rows):
        group=[]
        info=[]
        for k,w in enumerate(row):
            if (j,k) in prior or shifts[j]+k>cfg['product_bit']:
                continue
            target=v[w//2]^(mask if w&1 else 0)
            pairs=[]
            for u in range(2,2*(n+len(g)+1),2):
                q=v[u//2]
                for z in by_signature.get(q^target,[])[:3]:
                    # Include constants; report separately where no synthesis is needed.
                    if z//2<=u//2:
                        continue
                    pairs.append((u,z))
            best={**dict(row=j,slot=k,reference=w), 'candidate_count':len(pairs)}
            if target in by_signature:
                best['choice']=('wire',by_signature[target][0])
                direct=by_signature[target][0]
                group.append((j,k,direct,w))
            elif pairs:
                u,z=min(pairs,key=lambda uv:(max(uv),sum(uv)))
                best['choice']=('xor',u,z)
                group.append((j,k,b.lxor(u,z),w))
            elif a.local_triples or a.local_and_xor:
                allowed=[2*i for i in range(1,n+len(g)+1) if supports[i]&~supports[w//2]==0]
                best['local_support_candidates']=len(allowed)
                tri=[]
                for ii,u in enumerate(allowed[:384] if a.local_triples else []):
                    for z in allowed[ii+1:384]:
                        need=v[u//2]^v[z//2]^target
                        for t in by_signature.get(need,[])[:4]:
                            if t//2>z//2 and supports[t//2]&~supports[w//2]==0:
                                tri.append((u,z,t))
                if tri:
                    u,z,t=min(tri,key=lambda us:(max(us),sum(us)))
                    best['choice']=('xor3',u,z,t)
                    group.append((j,k,b.lxor(b.lxor(u,z),t),w))
                elif a.local_and_xor:
                    signed=[u^p for u in allowed[:160] for p in (0,1)]
                    combos=[]
                    for i,u in enumerate(signed):
                        su=v[u//2]^(mask if u&1 else 0)
                        for z in signed[i+1:]:
                            if u//2==z//2:
                                continue
                            sv=v[z//2]^(mask if z&1 else 0)
                            q=su & sv
                            for t in by_signature.get(q^target,[])[:4]:
                                if t//2 not in (u//2,z//2) and supports[t//2]&~supports[w//2]==0:
                                    combos.append((u,z,t))
                    if combos:
                        u,z,t=min(combos,key=lambda us:(max(us),sum(us)))
                        best['choice']=('xor_and',u,z,t)
                        group.append((j,k,b.lxor(b.land(u,z),t),w))
            info.append(best)
        if group:
            d=a.out/f"row{j}"
            status,root,bad=solve_group(b,n,group,d,a.solver,a.check,12,a.conflicts)
            records.append(dict(row=j,status=status,group=group,root=root,path=d.name))
            checked.append({"row":j,"status":status,"covered":len(group),"bad":bad})
        out+=info
    a.out.mkdir(parents=True,exist_ok=True)
    counts=dict(missing=len(out),found=sum('choice'in x for x in out),
                exact_rup=sum(z['covered']for z in checked if z['status']=='exact_RUP'))
    (a.out/'summary.json').write_text(json.dumps(dict(counts=counts,candidates=out,checks=checked,group_records=records),indent=2)+'\n')
    (a.out/'combined.aig').write_bytes(b.encode([x['root'] for x in records]))
    print(counts)

if __name__=='__main__':
    main()
