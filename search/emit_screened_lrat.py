#!/usr/bin/env python3
"""Emit Lean checks for raw-generated edge certificates, preserving graph/CNF binding."""
import argparse,json,re,subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile

from aigio import read
from emit_booth_math import array, ast
import module_prefix as mp

def leaf_name(folder):
    """Use the same receipt namespace regardless of the output directory."""
    parts = folder.resolve().relative_to('/tmp').parts
    return 'Run_'+'_'.join(re.sub('[^a-zA-Z0-9_]','_',part) for part in parts)

def check_artifact(folder,out,raw,prefix=''):
    r=json.loads((folder/'receipt.json').read_text())
    if r['status']!='rup_checked':return None
    if 'cofactor_split' in r:
        return emit_cofactor_cover(folder, out, raw, r, prefix)
    name=leaf_name(folder)
    ns=mp.namespace(name,prefix)
    L=folder/'proof.lrat'
    if not L.exists():
        with L.open('wb') as f:
            subprocess.run(['zstd','-dc',str(folder/'proof.lrat.zst')],check=True,stdout=f)
    root=r.get('root',r.get('query',{}).get('root'))
    if root is None: raise ValueError(f'Missing root: {folder}')
    src=mp.dest(out,name,prefix)
    src.write_text(f'''import TseitinLast
import FreeCutTruth
open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.Tseitin AffinityEngine.CertifiedLRAT
namespace {ns}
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
end {ns}
''')
    return src

def emit_cofactor_cover(folder, out, raw, receipt, prefix=''):
    """Recover the usual rootFalse interface from three bound LRAT leaves."""
    name = leaf_name(folder)
    ns = mp.namespace(name, prefix)
    root = receipt['query']['root']
    roots = receipt['cofactor_split']['roots']
    modules = {}
    for label in ('zero', 'one', 'cover'):
        leaf = folder / 'cofactors' / label
        branch = json.loads((leaf / 'receipt.json').read_text())
        if branch['root'] != roots[label] or branch['status'] != 'rup_checked':
            raise ValueError(f'Missing checked {label} cofactor premise in {folder}')
        modules[label] = check_artifact(leaf, out, raw, prefix).stem
    source = folder / 'cofactors' / 'cover' / 'graph.hex'
    with NamedTemporaryFile() as f:
        f.write(bytes.fromhex(source.read_text()))
        f.flush()
        n, gates, _ = read(Path(f.name))
    pins = sorted({lit for lit in (root, roots['zero'], roots['one']) if lit > 1})
    cover_expr, _ = ast(n, gates, pins, roots['cover'], budget=[64])
    imports = '\n'.join('import '+mp.module_name(module,prefix) for module in modules.values())
    src = mp.dest(out, name, prefix)
    src.write_text(f'''{imports}
open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth
namespace {ns}
set_option maxHeartbeats 0
set_option maxRecDepth 100000
opaque original : Aig := fromFile (include_str "{raw}") #[] #[]
opaque graph : Aig := fromFile (include_str "{folder}/graph.hex") #[] #[]
abbrev G := AffinityEngine.{mp.module_name(modules['cover'],prefix)}.graph
private def pins : Array Nat := {array(pins)}
private def body : Expr := {cover_expr}
theorem extendsRaw : prefixCheck original graph = true := by native_decide
theorem rootFalse (i : Nat → Bool) : graph.denote i {root} = false := by
  rw [prefixDenote (show prefixCheck graph G = true by native_decide) i {root} (by native_decide)]
  have zeroFalse : G.denote i {roots['zero']} = false :=
    (prefixDenote (show prefixCheck AffinityEngine.{mp.module_name(modules['zero'],prefix)}.graph G = true by native_decide)
      i {roots['zero']} (by native_decide)).symm.trans (AffinityEngine.{mp.module_name(modules['zero'],prefix)}.rootFalse i)
  have oneFalse : G.denote i {roots['one']} = false :=
    (prefixDenote (show prefixCheck AffinityEngine.{mp.module_name(modules['one'],prefix)}.graph G = true by native_decide)
      i {roots['one']} (by native_decide)).symm.trans (AffinityEngine.{mp.module_name(modules['one'],prefix)}.rootFalse i)
  have h := verifySound G pins i body {roots['cover']} (by native_decide)
  rw [AffinityEngine.{mp.module_name(modules['cover'],prefix)}.rootFalse i] at h
  cases p : G.denote i {root} <;>
    simp_all [body, pins, Expr.eval, Aig.denote_zero, Aig.denote_one]
#print axioms rootFalse
end {ns}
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
