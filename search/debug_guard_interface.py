#!/usr/bin/env python3
"""Check the generated nested quotient calculus with explicit local proof premises.

This emits a conditional theorem. It is a developer-facing diagnostic and
does not accept the fresh AIG or pretend its local premises are proved.
"""
import argparse,json,re
from pathlib import Path

def load(x):return json.loads(x.read_text())
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path);p.add_argument('evidence',type=Path);p.add_argument('out',type=Path)
    a=p.parse_args()
    s=a.source.read_text();g=a.evidence.resolve()
    mapping={}
    for f in g.rglob('receipt.json'):
        x=f.parent.resolve()
        key='_'.join(re.sub('[^0-9A-Za-z_]','_',k)for k in x.relative_to('/tmp').parts)
        mapping[key]=f
    subs=[]
    stubs=[];imports=[];fields=[]
    for n,l in enumerate(s.splitlines()):
        if not l.startswith(('import Bound_','import Select_')):
            if l.startswith('import'):imports.append(l)
            continue
        module=l.split()[1]
        prefix,z=module.split('_',1)
        path=mapping[z]
        h=load(path)
        G='Run_'+z
        imports.append('import '+G)
        if prefix=='Select' and path.parent.name!='implies_guard':
            ep=path.parent.parent.parent/'endpoint.json'
            h=load(ep)
        row=[(0 if s==-1 else s,c) for s,c in h['initial']]
        stubs.append(f'''
namespace AffinityEngine.{module}
abbrev F := AffinityEngine.{G}.graph
def initial : Linear := {row}
end AffinityEngine.{module}
''')
        if prefix=='Bound':
            cmp=h['comparison']
            v=cmp['offset']+cmp['threshold']
            form=f'({v}:Int) ≤ eval (valuation AffinityEngine.{module}.F i) AffinityEngine.{module}.initial' if cmp['side']=='lower' else f'eval (valuation AffinityEngine.{module}.F i) AffinityEngine.{module}.initial < ({v}:Int)'
            if h['assumption']!=1:form=f'AffinityEngine.{module}.F.denote i {h["assumption"]} = true → '+form
            fields.append(f'  f{n} : ∀ (i : Nat → Bool), '+form)
            subs.append((f'AffinityEngine.{module}.bound',f'evidence.f{n}'))
        else:
            v=h['lower']['offset']+h['lower']['threshold']
            form=f'eval (valuation AffinityEngine.{module}.F i) AffinityEngine.{module}.initial = ({v}:Int) → '
            if path.parent.name=='implies_guard':
                goal=h['guard_lit']
            else:
                parent=load(ep.parent/'coarse/receipt.json')['assumption']
                form+=f'AffinityEngine.{module}.F.denote i {parent} = true → '
                goal=h['combined_condition']
            form+=f'AffinityEngine.{module}.F.denote i {goal} = true'
            fields.append(f'  f{n} : ∀ (i : Nat → Bool), '+form)
            subs.append((f'AffinityEngine.{module}.explains',f'evidence.f{n}'))
    body=re.sub(r'^import .+\n','',s,flags=re.M)
    key='namespace AffinityEngine.'+a.source.stem
    body=body.replace('end AffinityEngine.'+a.source.stem,'end AffinityEngine.'+a.out.stem)
    body=body.replace(key,''.join(stubs)+f'namespace AffinityEngine.{a.out.stem}\nstructure LocalPremises where\n'+'\n'.join(fields)+'\nvariable (evidence : LocalPremises)\n')
    for old,new in subs:body=body.replace(old,new)
    # Explicitly thread proof parameters through each recursive call.
    body=re.sub(r'(have (?:V|result) := need[LU]\d+) i',r'\1 evidence i',body)
    body=re.sub(r"^(private theorem need[LU][0-9]+|theorem compose)",r"include evidence in\n\1",body,flags=re.M)
    a.out.write_text('\n'.join(dict.fromkeys(imports))+'\n'+body)
if __name__=='__main__':main()
