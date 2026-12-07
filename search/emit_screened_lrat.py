#!/usr/bin/env python3
"""Emit Lean checks for raw-generated edge certificates, preserving graph/CNF binding."""
import argparse,json,re,subprocess
from pathlib import Path

def leaf_name(folder):
    """Use the same receipt namespace regardless of the output directory."""
    parts = folder.resolve().relative_to('/tmp').parts
    return 'ColdRun_'+'_'.join(re.sub('[^a-zA-Z0-9_]','_',part) for part in parts)

def check_artifact(folder,out,raw):
    r=json.loads((folder/'receipt.json').read_text())
    if r['status']!='rup_checked':return None
    name=leaf_name(folder)
    L=folder/'proof.lrat'
    if not L.exists():
        with L.open('wb') as f:
            subprocess.run(['zstd','-dc',str(folder/'proof.lrat.zst')],check=True,stdout=f)
    root=r.get('root',r.get('query',{}).get('root'))
    if root is None: raise ValueError(f'Missing root: {folder}')
    src=out/f'{name}.lean'
    src.write_text(f'''import P63TseitinLast
import P63FreeCutTruth
open PacSat PowerSCA.Original PowerSCA.FreeCutTruth PowerSCA.Tseitin PowerSCA.CertifiedLRAT
namespace PowerSCA.{name}
set_option maxHeartbeats 0
set_option maxRecDepth 100000
opaque original : Aig := fromFile (include_str "{raw}") #[] #[]
opaque graph : Aig := fromFile (include_str "{folder}/graph.hex") #[] #[]
private def C := include_str "{folder}/mismatch.cnf"
private def P := include_str "{L}"
private def ns := readNodes (include_str "{folder}/nodes")
theorem extendsRaw : prefixCheck original graph = true := by native_decide
theorem rootFalse (i : Nat → Bool) : graph.denote i {root} = false :=
  parsedUnsat_root_false_last graph (by native_decide) {root} (by native_decide) ns
    (by
      have H : ns.all (fun k => decide (k < graph.ands.size)) = true := by native_decide
      simpa [List.all_eq_true] using H)
    C (by native_decide) (exactCheck_sound _ P.toUTF8 (by native_decide)) i
#print axioms rootFalse
end PowerSCA.{name}
''')
    return src

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('raw',type=Path);p.add_argument('edges',type=Path);p.add_argument('out',type=Path)
    a=p.parse_args()
    out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    raw=out/'raw.hex';raw.write_text(a.raw.read_bytes().hex())
    S=json.loads((a.edges/'index.json').read_text());r=max(S['verified_up_to_screen_only'],key=lambda x:(x['cut'],-x['width']))
    indexed={e['path']:e for e in S['attempts']}
    chosen=[]
    while r['path']:
        here=a.edges.resolve()/r['path']
        chosen.append(here)
        q=indexed[r['path']]['base']
        r=next(y for y in S['verified_up_to_screen_only'] if all(y[k]==q[k]for k in q))
    chosen.reverse()
    checked=[check_artifact(h/tag,out,raw) for h in chosen for tag in ('lower','upper')]
    for x in checked:
        if x: print(x)
    (out/'path.json').write_text(json.dumps([str(x) for x in chosen],indent=2)+'\n')
if __name__=='__main__':
    main()
