#!/usr/bin/env python3
"""Generate the end-to-end Lean source from a successful fresh unsigned multiplier search run.

This wrapper only prepares source and proof inputs. An independent
lean_build_graph.py invocation must compile and audit the result.
"""
import argparse,hashlib,json,subprocess,sys
from pathlib import Path
from shutil import copyfile
from emit_screened_lrat import check_artifact, leaf_name
from emit_edge_bound import generate
from receipt_route import read_route
from aigio import Builder, read
from booth_splice import make_rows
from run_raw_frontier import affine_rule_files
from input_spec import spec_identity, legacy_unsigned, mac_unsigned, InputSpec, operand_is_contiguous
import module_prefix as mp

HERE=Path(__file__).resolve().parent
def load(path):return json.loads(path.read_text())
def invoke(name,*arguments):
    subprocess.run([sys.executable,str(HERE/name),*(str(x)for x in arguments)],check=True)
def reconstruct_rows(rows,references):
    """Rebuild the *complete* row list indexed by the real row ID.

    The alias search only records the rows that contribute below the selected
    bit; a signed correction row's shift is *not* monotone (a ``corr_recoder``
    at shift ``na`` can be skipped while a later ``corr_data`` at shift ``nd`` is
    kept, and a Booth ``corr_data`` may precede a skipped data row), so the
    recorded set is not necessarily a contiguous prefix of ``references``. Fill
    the rows that vanish modulo 2^(bit+1) from the reference (their reference
    words stay for the full product identity) and keep the recorded aliases.
    """
    by_id={row['row']:row for row in rows}
    if len(rows)!=len(by_id):
        raise ValueError('row-aliases.json has duplicate row ids')
    if any(j<0 or j>=len(references) for j in by_id):
        raise ValueError('row-aliases.json names a row outside the reference geometry')
    return [by_id.get(j) or dict(row=j,sign=sign,reference_bits=bits,aliases=[])
            for j,(sign,bits) in enumerate(references)]
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('aig',type=Path);p.add_argument('evidence',type=Path)
    p.add_argument('out',type=Path);p.add_argument('--solver',type=Path,required=True)
    mp.add_argument(p)
    a=p.parse_args();P=mp.validated(p,a.module_prefix)
    E=a.evidence.resolve();out=a.out.resolve();src=a.aig.resolve()
    # A shared Lean root may already exist when several prefixed runs coexist.
    out.mkdir(exist_ok=bool(P),parents=True)
    datadir=mp.prefixed_dir(out,P)
    floor=load(E/'frontier/summary.json')
    if 'spec' in floor:
        spec=InputSpec.from_obj(floor['spec'])
        na,nb=spec.a.width,spec.b.width
        nc=spec.c.width if spec.c else 0
        bit,order=spec.result_bit,spec.output_index
    else:
        na,nb=floor['input_widths'];nc=floor.get('c_width',0)
        bit,order=floor['product_bit'],floor['output_index']
        spec=(mac_unsigned(na,nb,nc,bit,order) if nc else legacy_unsigned(na,nb,bit,order))
    result_width=spec.result_width
    if na<=0 or nb<=0 or not 0<=bit<result_width:
        p.error('invalid operand widths or result bit in the frontier summary')
    raw_n,_,raw_outputs=read(src)
    try:
        spec=spec.validate(pi_count=raw_n)
    except ValueError as exc:
        p.error(str(exc))
    if not 0<=order<len(raw_outputs):
        p.error('output selection disagrees with the raw AIG')
    sha=hashlib.sha256(src.read_bytes()).hexdigest()
    if floor['original_sha256']!=sha: p.error('the supplied raw AIG is not the one in the witness')
    W=E/'frontier/weighted-frontiers.json'
    want=spec_identity(floor)
    def require(record,label):
        if spec_identity(record)!=want:
            p.error(f'{label} was produced for a different proof specification')
    terminal,route=read_route(E)
    require(terminal,'the terminal receipt')
    require(load(E/'edges/index.json'),'the edge index')
    require(load(E/'tail/index.json'),'the tail index')
    endpoint_index=E/'endpoint/index.json'
    if endpoint_index.exists():
        require(load(endpoint_index),'the endpoint index')
    leaf=E/'terminal'/terminal['path']
    if terminal['output_index']!=order or terminal['candidate']['cut']+terminal['window_width']!=bit+1:
        p.error('terminal receipt does not match the selected bit and output')
    paths=[step.folder for step in route if not step.bridge]
    bridges=[step.folder for step in route if step.bridge]
    L=datadir/'direct-paths.json';L.write_text(json.dumps([str(x) for x in paths],indent=2))
    raw=datadir/'original-source.hex';raw.write_text(src.read_bytes().hex())
    proof_leaves=paths+bridges+[leaf]
    checked=[]
    for f in proof_leaves:
        for q in sorted(f.rglob('receipt.json')):
            r=load(q)
            if r.get('status')=='rup_checked':
                require(r,f'the receipt {q}')
                checked.append(check_artifact(q.parent,out,raw,P))
    ar=E/'frontier/augmented.aig'
    ro=out/'rows'
    rowdir=mp.prefixed_dir(ro,P)
    ir=datadir/'arithmetic-rows.json'
    rows=load(E/'frontier/row-aliases.json')
    n,gates,_=read(ar)
    try:
        spec.validate(pi_count=n)
    except ValueError as exc:
        p.error(str(exc))
    builder=Builder(n)
    builder.gates=gates[:]
    builder.canon={gate:2*(n+i+1) for i,gate in enumerate(gates)}
    swapped=floor.get('swap_operands',False)
    math_rows=floor.get('math_sign_rows',[])
    model=floor.get('model','radix8')
    references=make_rows(builder,spec,swapped,math_rows,model)
    if builder.gates!=gates:
        raise ValueError('Booth reference gates are missing from the augmented AIG')
    # The alias search only records the rows that contribute below the selected
    # bit; a signed correction row's shift is *not* monotone, so the recorded
    # set is not necessarily a contiguous prefix of ``references``. Rebuild the
    # complete list indexed by the real row ID.
    rows=reconstruct_rows(rows,references)
    ir.write_text(json.dumps(rows))
    fi,wide=affine_rule_files(E/'frontier')
    prefix_args=['--module-prefix',P] if P else []
    invoke('emit_frontier_bound.py',src,E/'frontier',mp.dest(out,'FreshRawInput',P),*prefix_args)
    invoke('emit_direct_chain.py',L,W,out,fi,wide,*prefix_args)
    for bridge in bridges:
        invoke('emit_guard_selectors.py',bridge,out,wide,fi,*prefix_args)
        for p1 in sorted(bridge.rglob('receipt.json')):
            h1=p1.parent;x=load(p1)
            if x.get('status')=='rup_checked' and 'comparison' in x:
                nm=leaf_name(h1)
                generate(h1,[wide,fi],nm,
                         mp.dest(out,'Bound_'+nm.removeprefix('Run_'),P),prefix=P)
        name='GuardBridge_'+bridge.name.replace('-','_')
        invoke('emit_guard_bridge.py',E,mp.dest(out,name,P),'--endpoint-path',bridge.name,*prefix_args)
    invoke('emit_terminal_bound.py',leaf,W,leaf_name(leaf),
        mp.dest(out,'RawTerminal',P),*prefix_args)
    invoke('emit_weighted_chain.py',E,mp.dest(out,'WeightedChain',P),*prefix_args)
    invoke('emit_row_aliases.py',ir,ar,ro,a.solver.resolve(),
        '--base-module','FreshRawInput','--base-field','F',*prefix_args)
    swap_args=['--swap-operands'] if swapped else []
    # BoothMathSign / PartialProductModels are model support modules shared by
    # every prefix; keeping a single copy at the rows root avoids duplicate
    # AffinityEngine namespaces when several prefixed runs coexist.
    signed=spec.any_signed()
    if math_rows or model!='radix8' or signed:
        copyfile(HERE/'BoothMathSign.lean',ro/'BoothMathSign.lean')
    if model!='radix8':
        copyfile(HERE/'PartialProductModels.lean',ro/'PartialProductModels.lean')
    if signed:
        copyfile(HERE/'SignedArithmetic.lean',ro/'SignedArithmetic.lean')
    specfile=rowdir/'input-spec.json'
    specfile.write_text(spec.canonical_json()+'\n')
    spec_args=['--input-spec',str(specfile)]
    invoke('emit_booth_math.py',ar,ir,rowdir,*spec_args,
        '--base-module','FreshRawInput','--base-field','F',
        *swap_args,'--model',model,'--math-sign-rows',*math_rows,*prefix_args)
    invoke('emit_math_join.py',mp.dest(ro,'InputSpec',P),
        '--fresh-input-module','FreshRawInput',
        *spec_args,'--product-bit',bit,'--model',model,*swap_args,*prefix_args)
    top_ref='resultNat' if signed else ('result' if nc else 'product')
    # Name the theorem by the arithmetic, not by "exact"/"nextState": the plain
    # multiplier is `mult`, and the addend case is `mac` (R = A*B + C). The mac
    # case is a one-step combinational relation (acc_current = C), never a
    # multi-cycle/temporal property.
    top_name='mac' if nc else 'mult'
    top_comment=('/-- One-step combinational next-state relation: '
                 'next_acc = A * B + acc_current (the addend C is acc_current). -/\n'
                 if nc else '')
    wcm,icm,e2e=mp.module_name('WeightedChain',P),mp.module_name('InputSpec',P),mp.namespace('End2End',P)
    top=mp.dest(out,'End2End',P)
    top.write_text(f'''import {wcm}
import {icm}
import ModularWeights
open PacSat AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric AffinityEngine.ModularWeights
namespace {e2e}
set_option maxRecDepth 60000

abbrev inputAig := {mp.namespace('WeightedChain',P)}.source

private theorem bitOfModulo (x y : Nat) (h : x % {1<<(bit+1)} = y % {1<<(bit+1)}) :
    x / {1<<bit} % 2 = y / {1<<bit} % 2 := by omega

{top_comment}theorem {top_name} (i : Nat → Bool) :
    (inputAig.outputs[{order}]?).map (inputAig.denote i) =
      some (decide (({mp.namespace('InputSpec',P)}.{top_ref} i / {1<<bit}) % 2 = 1)) := by
  have H := {mp.namespace('WeightedChain',P)}.retained i
  have N := bitOfModulo _ _ ({mp.namespace('InputSpec',P)}.normalized i)
  exact H.trans (congrArg (fun v : Nat => some (decide (v=1))) N)

#print axioms {top_name}
end {e2e}
''')
    desc=dict(source_sha256=sha,input_widths=[na,nb],product_bit=bit,output_index=order,
              **({'c_width':nc} if nc else {}),
              **{k:floor[k] for k in ('raw_sha256','spec_sha256','spec_version') if k in floor},
              **({'spec':spec.obj()} if signed else {}),
              entry=str(top),roots=[str(out),str(ro)],
              audit_theorem=f'{mp.namespace("End2End",P)}.{top_name}',
              root_lrat_wrappers=len(checked),proof_interface_version=3,
              status='sources_generated_not_audited')
    (datadir/'build-manifest.json').write_text(json.dumps(desc,indent=2)+'\n')
    print(json.dumps(desc,indent=2))
if __name__=='__main__':main()
