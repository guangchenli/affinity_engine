"""Use exact local compressor candidates to reduce the anchored weighted PPG frontier."""
import argparse, json, hashlib
from collections import Counter,defaultdict
from pathlib import Path
from booth_splice import operand_layout, apply_repairs
from input_spec import legacy_unsigned, mac_unsigned, InputSpec
from aigio import Builder, read
from partial_product_model import STRIDE, row_count, row_width, row_geometry

def orient(row):
    t=dict(row['row']); const=t.pop(-1,0)
    cs=[v for v,c in t.items() if abs(c)==2]
    if len(cs) not in (1,2) or any(v<=0 or v&1 for v in t) or any(abs(c) not in [1,2] for c in t.values()):return
    for sm,c in t.items():
        if abs(c)!=1:continue
        ins=sorted(set(t)-set(cs)-{sm})
        if len(ins) not in ((2,3) if len(cs)==1 else (4,)) or min([sm,*cs])<=max(ins):continue
        for phase in [-1,1]:
            il=[l^(phase*t[l]>0) for l in ins]
            out=[sm^(phase*t[sm]<0),*[c^(phase*t[c]<0)for c in cs]]
            cst=(out[0]&1)+2*sum(c&1 for c in out[1:])-sum(l&1 for l in il)
            if phase*const!=cst:continue
            yield tuple(il),tuple(out)

def run():
    p=argparse.ArgumentParser()
    p.add_argument('aig',type=Path); p.add_argument('splice_summary',type=Path);p.add_argument('affine',type=Path)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--rule-budget',type=int,default=7000)
    p.add_argument('--extra-affine',type=Path,nargs='*',default=[])
    p.add_argument('--repairs',type=Path,help='certified row repairs to expose to the peel')
    p.add_argument('--rank',choices=['column','reverse','topology','high-output','reuse','half-first'],default='column')
    a=p.parse_args()
    S=json.loads(a.splice_summary.read_text())
    if 'spec' in S:
        spec=InputSpec.from_obj(S['spec'])
    else:
        na_w,nb_w=S['input_widths'];nc_w=S.get('c_width',0)
        spec=mac_unsigned(na_w,nb_w,nc_w,0,0) if nc_w else legacy_unsigned(na_w,nb_w,0,0)
    recoder,data=operand_layout(spec,S.get('swap_operands',False))
    na,nb=recoder.width,data.width
    model=S.get('model','radix8')
    stride=STRIDE[model]
    W=row_width(model,nb)
    assert S['original_sha256']==hashlib.sha256(a.aig.read_bytes()).hexdigest()
    n=na+nb; bound=S['product_bit']+1
    raw=[json.loads(x)for x in a.affine.read_text().splitlines() if x.strip()]
    for extra in a.extra_affine:
        raw.extend(json.loads(x)for x in extra.read_text().splitlines()if x.strip())
    rules={}
    for j,r in enumerate(raw):
        for k in orient(r):
            rules.setdefault(k,j)
    tokens=Counter()
    selected={}
    for e in S['group_records']:
        if e['status']=='exact_RUP':
            for j,k,lit,_ in e['group']:
                assert (j,k) not in selected or selected[j,k]==lit
                selected[j,k]=lit
    if a.repairs:
        R=json.loads(a.repairs.read_text())
        nraw,graw,_=read(a.aig)
        rb=Builder(nraw); rb.gates=graw[:]
        rb.canon={g:2*(nraw+i+1) for i,g in enumerate(graw)}
        for (j,k),lit in apply_repairs(rb,R).items():
            selected.setdefault((j,k),lit)
    opaque=0
    geometry=row_geometry(model,spec,S.get('swap_operands',False))
    for j,(shift,W) in enumerate(geometry):
        kSign=shift+stride-1
        if shift>=bound:continue
        sign=S['signs'][j] if 'signs' in S else (recoder.pu_literal(kSign) if 0<=kSign<na else 0)
        if sign:tokens[shift,sign]+=1
        for k in range(bound-shift):
            if k<W:
                lit=selected.get((j,k))
                if lit is None:
                    opaque+=1; continue
            else:
                if not sign:continue
                lit=sign
            tokens[shift+k,lit]+=1
    begin=sum(tokens.values());steps=[]
    for _ in range(a.rule_budget):
        pos=defaultdict(set)
        for (col,l),x in tokens.items():
            if x>0:pos[l].add(col)
        candidates=[]
        for (ins,(s,*ks)),j in rules.items():
            # A matching column must carry every signed operand at least once.
            columns=set.intersection(*(pos[l] for l in ins))
            if not columns:continue
            for col in columns:
                if any(tokens[col,l]<m for l,m in Counter(ins).items()):continue
                ranks={
                    'column':(-len(ins),col,max(ins),max(s,*ks)),
                    'reverse':(-len(ins),-col,max(ins),max(s,*ks)),
                    'topology':(-len(ins),max(s,*ks),col,max(ins)),
                    'high-output':(-len(ins),-max(s,*ks),col,max(ins)),
                    'reuse':(-len(ins), -(len(pos[s])+sum(len(pos[k])for k in ks)),col,max(s,*ks)),
                    'half-first':(len(ins),col,max(ins),max(s,*ks)),
                }
                candidates.append((ranks[a.rank]+(j,), (ins,s,tuple(ks),j,col)))
        if not candidates:break
        ins,s,ks,j,col=min(candidates)[1]
        for l in ins:tokens[col,l]-=1
        tokens[col,s]+=1
        if col+1<bound:
            for k in ks:tokens[col+1,k]+=1
        steps.append(dict(source_rule=j,column=col,consumed=ins,sum=s,carry=ks[0],carry_terms=ks,drop_carry=(col+1>=bound)))
    end=sum(tokens.values())
    A=dict(rank=a.rank,booth_group_count=len(selected),anchored_terms_initial=begin,anchored_terms_after=end,
           unnamed_reference_terms=opaque,exact_local_candidates=len(raw),oriented_rules=len(rules),
           applications=len(steps),steps=steps,
           frontier=[[c,l,v]for (c,l),v in sorted(tokens.items())if v])
    a.out.write_text(json.dumps(A,indent=2)+'\n')
    print({k:v for k,v in A.items() if k not in ('steps','frontier')})

if __name__=='__main__':run()
