#!/usr/bin/env python3
"""Emit typed lower/upper arithmetic modules for each direct screened edge."""
import argparse,json,re
from pathlib import Path
from emit_edge_bound import generate
from emit_edge_composition import enc
import subprocess,sys

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('direct_paths',type=Path)
    p.add_argument('frontier',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('rules',type=Path,nargs='+')
    p.add_argument('--require-compiled-lrat',action='store_true')
    a=p.parse_args()
    out=a.out.resolve();out.mkdir(exist_ok=True,parents=True)
    for raw in json.loads(a.direct_paths.read_text()):
        edge=Path(raw)
        top=json.loads((edge/'receipt.json').read_text())
        if top['status']!='cert_screen_pass':continue
        children=[]
        for side in ('lower','upper'):
            leaf=edge/side
            chk=json.loads((leaf/'receipt.json').read_text())
            if chk['status'] not in ('rup_checked','arithmetic_screen_checked'):break
            cnf='ColdRun_'+re.sub('[^a-zA-Z0-9_]','_','_'.join(leaf.relative_to('/tmp').parts))
            if chk['status']=='arithmetic_screen_checked':
                use='P63FreshRawInput'
            else:
                use=cnf
            if a.require_compiled_lrat and use==cnf and not (out/f'{cnf}.olean').exists():
                raise ValueError(f'Missing checked LRAT leaf {cnf}')
            stem='CheckedBound_'+cnf.removeprefix('ColdRun_')
            target=out/f'{stem}.lean'
            generate(leaf,a.rules,use,target,base_aig=a.frontier.parent/'augmented.aig')
            children.append(target)
        if len(children)!=2:
            print(f'SKIP {edge} (no typed arithmetic-only emitter here)',file=sys.stderr)
            continue
        name='CheckedEdge_'+children[0].stem.removeprefix('CheckedBound_').removesuffix('_lower')
        target=out/f'{name}.lean'
        subprocess.run([sys.executable,str(Path(__file__).parent/'emit_edge_composition.py'),
             str(edge),str(a.frontier),*(z.stem for z in children),str(target)],check=True)
        print('\t'.join(map(str,[*children,target])))

if __name__=='__main__':main()
