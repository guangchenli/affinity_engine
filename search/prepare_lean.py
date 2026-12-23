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

# ---- interface v3 entry (design docs/M5-design-binding.md §1, §3) -----------
# The delivered entry theorem's kernel type is exactly `AEAudit.Claim R`; the
# proof reuses the weighted chain for `retained` and bridges `normalized` onto
# the auditor-owned `AEAudit.result`.  Only the unsigned operand layout is
# bridged here.
def _lean_operand_word(op):
    if operand_is_contiguous(op):
        return f'inputNat i {op.bits[0].index} {op.width}'
    return 'wordOf i [' + ', '.join(str(op.pu_literal(k)) for k in range(op.width)) + ']'
def _range_peel(width):
    return '[' + ', '.join(['List.range_succ'] * (width - 1) + ['List.range_one']) + ']'
def _audit_operand_bridge(op, field, ulemma, vlemma, req):
    word = _lean_operand_word(op)
    if operand_is_contiguous(op):
        body = (
            f'  simp only [R, {req}, AEAudit.u, AEAudit.boolToNat, AffinityEngine.FreshWord.inputNat]\n'
            f'  conv_lhs => rw {_range_peel(op.width)}\n'
            '  simp only [List.foldl, List.foldl_append, List.foldl_cons, List.foldl_nil,\n'
            '    List.getElem?_cons_zero, List.getElem?_cons_succ, Option.map_some, Option.getD_some]\n'
            '  simp only [AEAudit.bitValue]\n'
            '  simp only [AEAudit.boolToNat, AffinityEngine.FreeCutTruth.bitN]\n'
            '  rw [' + ', '.join(['Finset.sum_range_succ'] * op.width + ['Finset.sum_range_zero']) + ']\n'
            '  try norm_num\n  try ring_nf\n')
    else:
        pi = [f'AffinityEngine.FreshWord.pi i {op.pu_literal(k)} (by decide) (by decide) (by decide)'
              for k in range(op.width) if op.bits[k].kind == 'pi']
        rw = ('  rw [' + ', '.join(pi) + ']\n') if pi else ''
        body = (
            f'  simp only [R, {req}, AEAudit.u, AEAudit.boolToNat]\n'
            f'  rw {_range_peel(op.width)}\n'
            '  simp only [List.foldl, List.foldl_append, List.foldl_cons, List.foldl_nil,\n'
            '    List.getElem?_cons_zero, List.getElem?_cons_succ, Option.map_some, Option.getD_some,\n'
            '    AEAudit.bitValue, AffinityEngine.FreeCutTruth.bitN, AffinityEngine.FreshWord.wordOf,\n'
            '    Aig.denote_zero, Aig.denote_one]\n' + rw + '  ring_nf\n')
    return (f'theorem {ulemma} (i : Nat → Bool) : AEAudit.u i R.{field} = {word} := by\n' + body +
            f'theorem {vlemma} (i : Nat → Bool) : AEAudit.v i R.{field} = ({word} : Int) := by\n'
            f'  unfold AEAudit.v\n  rw [{ulemma} i]\n  simp only [R, {req}]\n  simp\n')
def _audit_entry_unsigned(spec, bit, order, req, P):
    e2e = mp.namespace('End2End', P)
    W = spec.result_width
    total = ('AffinityEngine.WeightedTraceGeneric.total AffinityEngine.FreshRawInput.F i '
             'AffinityEngine.FreshRawInput.frontier')
    nc = spec.c
    model = 'AffinityEngine.InputSpec.result' if nc else 'AffinityEngine.InputSpec.product'
    wa, wb = _lean_operand_word(spec.a), _lean_operand_word(spec.b)
    factor = f'{wa} * {wb}'
    nat_expr = f'{factor} + {_lean_operand_word(nc)}' if nc else factor
    int_expr = (f'({wa} : Int) * ({wb} : Int) + ({_lean_operand_word(nc)} : Int)' if nc
                else f'({wa} : Int) * ({wb} : Int)')
    top_name = 'mac' if nc else 'mult'
    s = (f'import {mp.module_name("WeightedChain", P)}\n'
         f'import {mp.module_name("InputSpec", P)}\n'
         'import AEAudit.Request\nimport AEAudit.Finish\n'
         'open PacSat AffinityEngine.FreshWord\n'
         f'namespace {e2e}\nset_option maxRecDepth 100000\n\n'
         f'abbrev R := {req}\n\n'
         'def aigEqBool (a b : Aig) : Bool :=\n'
         '  (a.ninputs == b.ninputs) && (a.ands == b.ands) && (a.outputs == b.outputs) &&\n'
         '  (a.aBits == b.aBits) && (a.bBits == b.bBits)\n\n'
         'theorem aigEqBool_sound {a b : Aig} (h : aigEqBool a b = true) : a = b := by\n'
         '  simp only [aigEqBool, Bool.and_eq_true] at h\n'
         '  obtain ⟨⟨⟨⟨h1, h2⟩, h3⟩, h4⟩, h5⟩ := h\n'
         '  cases a; cases b; simp_all [beq_iff_eq]\n\n'
         f'theorem graphEq : R.graph = {mp.namespace("WeightedChain", P)}.source := by\n'
         '  apply aigEqBool_sound; native_decide\n\n')
    s += _audit_operand_bridge(spec.a, 'a', 'uA_eq', 'vA_eq', req)
    s += _audit_operand_bridge(spec.b, 'b', 'uB_eq', 'vB_eq', req)
    if nc: s += _audit_operand_bridge(nc, 'c', 'uC_eq', 'vC_eq', req)
    s += (f'theorem resultRes (i : Nat → Bool) : AEAudit.result R i = {model} i % 2^{W} := by\n'
          f'  unfold AEAudit.result {model}\n'
          f'  rw [vA_eq i, vB_eq i' + (', vC_eq i' if nc else '') + ']\n'
          f'  simp only [R, {req}, AEAudit.addendValue, Int.add_zero]\n'
          f'  rw [show {int_expr} = (({nat_expr} : Nat) : Int) by push_cast; ring]\n'
          f'  have hmod : (({nat_expr} : Nat) : Int) % ((2:Int)^{W}) =\n'
          f'      (({nat_expr} % 2^{W} : Nat) : Int) :=\n'
          '    Int.natCast_emod _ _\n'
          '  rw [hmod, Int.toNat_natCast]\n\n'
          'theorem resultBridge (i : Nat → Bool) : AEAudit.result R i % AffinityEngine.InputSpec.M =\n'
          f'    {model} i % AffinityEngine.InputSpec.M := by\n'
          '  rw [resultRes i]\n'
          f'  rw [show AffinityEngine.InputSpec.M = 2^{bit + 1} by simp [AffinityEngine.InputSpec.M]]\n'
          f'  exact Nat.mod_mod_of_dvd ({nat_expr}) (by norm_num : 2^{bit + 1} ∣ 2^{W})\n\n'
          'theorem retained (i : Nat → Bool) :\n'
          f'    AEAudit.po R i = some (AEAudit.bit ({total}) R.resultBit) := by\n'
          '  unfold AEAudit.po\n  rw [graphEq]\n  simp only [R, ' + req + ']\n'
          f'  rw [{mp.namespace("WeightedChain", P)}.retained i]\n'
          '  apply congrArg some\n  rw [AEAudit.bit, Nat.testBit_eq_decide_div_mod_eq]\n\n'
          'theorem normalized (i : Nat → Bool) :\n'
          f'    {total} % 2 ^ (R.resultBit + 1) = AEAudit.result R i % 2 ^ (R.resultBit + 1) := by\n'
          f'  rw [show 2 ^ (R.resultBit + 1) = AffinityEngine.InputSpec.M by simp [R, {req}, AffinityEngine.InputSpec.M]]\n'
          '  rw [resultBridge i]\n  exact AffinityEngine.InputSpec.normalized i\n\n'
          f'theorem {top_name} : AEAudit.Claim {req} :=\n'
          f'  AEAudit.finish (T := fun i => {total}) R retained normalized\n\n'
          f'end {e2e}\n')
    return s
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
    # M5 design §2: BoothMathSign / PartialProductModels / SignedArithmetic are
    # owned by the trusted installation; the generator no longer copies them
    # into the proof bundle.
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
    raw_sha=sha
    spec_sha=hashlib.sha256(spec.canonical_json().encode()).hexdigest()
    req='AEAudit.Request.r_'+raw_sha+'_'+spec_sha
    if not signed:
        # interface v3 entry: `theorem mult|mac : AEAudit.Claim R`.
        top.write_text(_audit_entry_unsigned(spec,bit,order,req,P))
    else:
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
    desc=dict(source_sha256=sha,raw_sha256=raw_sha,spec_sha256=spec_sha,input_widths=[na,nb],
              product_bit=bit,output_index=order,
              **({'c_width':nc} if nc else {}),
              spec_version=spec.spec_version,
              **({'spec':spec.obj()} if signed else {}),
              entry=str(top),roots=[str(out),str(ro)],
              audit_theorem=f'{mp.namespace("End2End",P)}.{top_name}',
              root_lrat_wrappers=len(checked),proof_interface_version=3,
              status='sources_generated_not_audited')
    (datadir/'build-manifest.json').write_text(json.dumps(desc,indent=2)+'\n')
    print(json.dumps(desc,indent=2))
if __name__=='__main__':main()
