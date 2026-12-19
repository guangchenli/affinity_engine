"""Use exact local compressor candidates to reduce the anchored weighted PPG frontier."""
import argparse, json, hashlib
from collections import Counter,defaultdict
from pathlib import Path
from booth_splice import apply_repairs, make_rows
from input_spec import legacy_unsigned, mac_unsigned, InputSpec
from aigio import Builder, read
from partial_product_model import row_layout

def frontier_tokens(b, splice, repairs, spec, model, bound):
    """The pre-compression weighted frontier, resolved by the *single* alias map.

    A fixed/sparse layout can reuse one synthesized reference literal at several
    row slots whose physical literals differ (const-folded gates).  The whole
    pipeline (this peel, ``search/run_raw_frontier.py`` and the Lean emitters)
    therefore reinterprets a row through one per-row ``dict(aliases)`` map keyed
    by the raw reference literal, so the compressor trace and the ``wpLinear``
    frontier the Lean proof checks share one reference-literal semantics.

    ``b`` must already hold the raw gates; ``repairs`` may be ``None``.  Returns
    ``(tokens, records, stats)``.  The standalone addend is *not* included (it
    joins after compression).
    """
    physical={(j,k):l for gr in splice['group_records'] if gr['status']=='exact_RUP'
              for j,k,l,_ in gr['group']}
    repaired=apply_repairs(b,repairs) if repairs else {}
    rows=make_rows(b,spec,splice.get('swap_operands',False),splice.get('math_sign_rows',()),model)
    shifts=row_layout(model,spec,splice.get('swap_operands',False))
    tokens=Counter();records=[];unnamed=0
    for j,(neg,row) in enumerate(rows):
        shift=shifts[j]
        if shift>=bound:continue
        sign=physical.get((j,-1),neg)
        if sign:tokens[shift,sign]+=1
        aliases=[]
        for k in range(len(row)):
            if (j,k) not in physical and (j,k) not in repaired:unnamed+=1
            dst=physical.get((j,k),repaired.get((j,k),row[k]))
            if row[k]!=dst:aliases.append([row[k],dst])
        amap=dict(aliases)
        for col in range(shift,bound):
            k=col-shift
            lit=sign if k>=len(row) else amap.get(row[k],row[k])
            if lit:tokens[col,lit]+=1
        records.append(dict(row=j,sign=sign,reference_sign=neg,reference_bits=row,aliases=aliases))
    stats=dict(named=len(set(physical)|set(repaired)),unnamed=unnamed,
               physical_slots=sum(k>=0 for _,k in physical),repaired_slots=len(repaired))
    return tokens,records,stats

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
    model=S.get('model','radix8')
    assert S['original_sha256']==hashlib.sha256(a.aig.read_bytes()).hexdigest()
    bound=S['product_bit']+1
    raw=[json.loads(x)for x in a.affine.read_text().splitlines() if x.strip()]
    for extra in a.extra_affine:
        raw.extend(json.loads(x)for x in extra.read_text().splitlines()if x.strip())
    rules={}
    for j,r in enumerate(raw):
        for k in orient(r):
            rules.setdefault(k,j)
    R=json.loads(a.repairs.read_text()) if a.repairs else None
    nraw,graw,_=read(a.aig)
    rb=Builder(nraw);rb.gates=graw[:]
    rb.canon={g:2*(nraw+i+1)for i,g in enumerate(graw)}
    tokens,records,stats=frontier_tokens(rb,S,R,spec,model,bound)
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
    A=dict(rank=a.rank,booth_group_count=stats['named'],anchored_terms_initial=begin,anchored_terms_after=end,
           unnamed_reference_terms=stats['unnamed'],exact_local_candidates=len(raw),oriented_rules=len(rules),
           applications=len(steps),steps=steps,
           frontier=[[c,l,v]for (c,l),v in sorted(tokens.items())if v])
    a.out.write_text(json.dumps(A,indent=2)+'\n')
    print({k:v for k,v in A.items() if k not in ('steps','frontier')})

if __name__=='__main__':run()
