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
    op_expr = f'R.{field}' if field in ('a', 'b', 'c') else field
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
    return (f'theorem {ulemma} (i : Nat → Bool) : AEAudit.u i {op_expr} = {word} := by\n' + body +
            f'theorem {vlemma} (i : Nat → Bool) : AEAudit.v i {op_expr} = ({word} : Int) := by\n'
            '  unfold AEAudit.v\n'
            f'  rw [{ulemma} i]\n'
            f'  have hsg : {op_expr}.signed = false := by native_decide\n'
            '  rw [hsg]\n'
            '  simp only [Bool.false_eq_true, if_false, Int.sub_zero]\n')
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
    if nc:
        s += ('abbrev cOp : AEAudit.Operand := { signed := false, width := '
              f'{nc.width}, bits := [' + _lean_operand_literal(nc) + '] }\n')
        s += _audit_operand_bridge(nc, 'cOp', 'uC_eq', 'vC_eq', req)
    c_rw = ''
    if nc:
        c_rw = ('  rw [show AEAudit.addendValue i R.c = AEAudit.v i cOp by\n'
                '    unfold AEAudit.addendValue\n'
                f'    simp only [R, {req}]]\n'
                '  rw [vC_eq i]\n')
    unfold_model = model
    if nc:
        unfold_model += ' AffinityEngine.InputSpec.product AffinityEngine.InputSpec.addend'
    s += (f'theorem resultRes (i : Nat → Bool) : AEAudit.result R i = {model} i % 2^{W} := by\n'
          f'  unfold AEAudit.result {unfold_model}\n'
          '  rw [vA_eq i, vB_eq i]\n' + c_rw +
          f'  simp only [R, {req}' + ('' if nc else ', AEAudit.addendValue') + ', Int.add_zero]\n'
          f'  rw [show {int_expr} = (({nat_expr} : Nat) : Int) by push_cast; ring]\n'
          f'  have hmod : (({nat_expr} : Nat) : Int) % ((2:Int)^{W}) =\n'
          f'      ((({nat_expr}) % 2^{W} : Nat) : Int) :=\n'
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
def _lean_operand_literal(op):
    bits = []
    for k in range(op.width):
        b = op.bits[k]
        bits.append('AEAudit.Bit.const ' + ('true' if b.value else 'false') if b.kind == 'const'
                    else 'AEAudit.Bit.pi ' + str(b.index))
    return ', '.join(bits)
def _audit_signed_operand_bridge(op, op_expr, wordlist, ulemma, vlemma, spec_name, req):
    pi = [f'AffinityEngine.FreshWord.pi i {op.pu_literal(k)} (by decide) (by decide) (by decide)'
          for k in range(op.width) if op.bits[k].kind == 'pi']
    rw = ('  rw [' + ', '.join(pi) + ']\n') if pi else ''
    s = (f'theorem {ulemma} (i : Nat → Bool) : AEAudit.u i {op_expr} = wordOf i {wordlist} := by\n'
         f'  simp only [R, {req}, AEAudit.u, AEAudit.boolToNat]\n'
         f'  rw {_range_peel(op.width)}\n'
         '  simp only [List.foldl, List.foldl_append, List.foldl_cons, List.foldl_nil,\n'
         '    List.getElem?_cons_zero, List.getElem?_cons_succ, Option.map_some, Option.getD_some,\n'
         '    AEAudit.bitValue, AffinityEngine.FreeCutTruth.bitN, AffinityEngine.FreshWord.wordOf,\n'
         f'    {wordlist}, Aig.denote_zero, Aig.denote_one]\n' + rw + '  ring_nf\n'
         f'theorem {vlemma} (i : Nat → Bool) : AEAudit.v i {op_expr} = {spec_name} i := by\n'
         f'  unfold AEAudit.v {spec_name}\n'
         f'  rw [{ulemma} i]\n'
         f'  simp only [R, {req}, List.getElem?_cons_zero, List.getElem?_cons_succ,\n'
         '    Option.map_some, Option.getD_some]\n'
         '  simp only [AEAudit.bitValue]\n'
         '  simp only [AEAudit.boolToNat]\n'
         f'  have hw : (wordOf i {wordlist} : Int) =\n'
         f'      AffinityEngine.FreshBoothBase.wh AffinityEngine.FreshWord.F i {wordlist} :=\n'
         f'    AffinityEngine.FreshWord.wordOf_wh i {wordlist}\n'
         '  rw [hw]\n')
    if op.signed:
        lit = op.pu_literal(op.width - 1)
        s += (f'  rw [AffinityEngine.FreshWord.pi i {lit} (by decide) (by decide) (by decide)]\n'
              '  simp only [AffinityEngine.FreeCutTruth.bitN, AffinityEngine.FreshBoothBase.bi]\n'
              f'  cases i {lit} <;> rfl\n')
    else:
        s += '  simp\n'
    return s
def _audit_signed_c_bridge(op, req):
    nc = op.width
    wh = ('(AffinityEngine.FreshBoothBase.wh AffinityEngine.FreshWord.F i '
          'AffinityEngine.InputSpec.cNat : Int)')
    explicit = (wh + f' - (2:Int)^{nc} * AffinityEngine.FreshBoothBase.bi '
                f'(AffinityEngine.FreshWord.F.denote i {op.pu_literal(op.width - 1)})'
                if op.signed else wh)
    pi = [f'AffinityEngine.FreshWord.pi i {op.pu_literal(k)} (by decide) (by decide) (by decide)'
          for k in range(op.width) if op.bits[k].kind == 'pi']
    rw = ('  rw [' + ', '.join(pi) + ']\n') if pi else ''
    s = ('theorem uC_eq (i : Nat → Bool) : AEAudit.u i cOp = '
         'wordOf i AffinityEngine.InputSpec.cNat := by\n'
         '  simp only [cOp, AEAudit.u, AEAudit.boolToNat]\n'
         f'  rw {_range_peel(nc)}\n'
         '  simp only [List.foldl, List.foldl_append, List.foldl_cons, List.foldl_nil,\n'
         '    List.getElem?_cons_zero, List.getElem?_cons_succ, Option.map_some, Option.getD_some,\n'
         '    AEAudit.bitValue, AffinityEngine.FreeCutTruth.bitN, AffinityEngine.FreshWord.wordOf,\n'
         '    AffinityEngine.InputSpec.cNat, Aig.denote_zero, Aig.denote_one]\n' + rw + '  ring_nf\n'
         f'theorem addendS_eq (i : Nat → Bool) : AffinityEngine.InputSpec.addendS i = {explicit} := by\n'
         '  unfold AffinityEngine.InputSpec.addendS AffinityEngine.InputSpec.cLinear\n')
    s += ('  rw [AffinityEngine.LinearTrace.evalAppend, AffinityEngine.LinearTrace.wpSound]\n'
          if op.signed else '  rw [AffinityEngine.LinearTrace.wpSound]\n')
    s += ('  rw [show Int.ofNat (AffinityEngine.WeightedTraceGeneric.total F i\n'
          '        (AffinityEngine.FreshBoothBase.cols AffinityEngine.InputSpec.cNat 0)) =\n'
          '      (AffinityEngine.FreshBoothBase.wh F i AffinityEngine.InputSpec.cNat : Int) by\n'
          '    rw [AffinityEngine.FreshBoothBase.valTotal]\n'
          '    simp only [pow_zero, one_mul, AffinityEngine.FreshBoothBase.wh]]\n'
          '  simp only [AffinityEngine.FreshBoothBase.cols, AffinityEngine.WeightedTraceGeneric.total,\n'
          '     AffinityEngine.WeightedTraceGeneric.weightAt, AffinityEngine.LinearTrace.eval,\n'
          '     AffinityEngine.LinearTrace.valuation]\n'
          '  norm_num\n  ring\n'
          f'theorem cOp_c (i : Nat → Bool) : AEAudit.v i cOp = {explicit} := by\n'
          '  unfold AEAudit.v\n'
          '  rw [uC_eq i]\n'
          '  simp only [cOp, List.getElem?_cons_zero, List.getElem?_cons_succ, '
          'Option.map_some, Option.getD_some]\n'
          '  simp only [AEAudit.bitValue]\n'
          '  simp only [AEAudit.boolToNat]\n'
          '  have hw : (wordOf i AffinityEngine.InputSpec.cNat : Int) =\n'
          '      AffinityEngine.FreshBoothBase.wh AffinityEngine.FreshWord.F i '
          'AffinityEngine.InputSpec.cNat :=\n'
          '    AffinityEngine.FreshWord.wordOf_wh i AffinityEngine.InputSpec.cNat\n'
          '  rw [hw]\n')
    if op.signed:
        lit = op.pu_literal(op.width - 1)
        s += (f'  rw [AffinityEngine.FreshWord.pi i {lit} (by decide) (by decide) (by decide)]\n'
              '  simp only [AffinityEngine.FreeCutTruth.bitN, AffinityEngine.FreshBoothBase.bi]\n'
              f'  cases i {lit} <;> rfl\n')
    else:
        s += '  simp\n'
    s += ('theorem cBridge (i : Nat → Bool) : AEAudit.addendValue i R.c = '
          'AffinityEngine.InputSpec.specC i := by\n'
          f'  rw [show AffinityEngine.InputSpec.specC i = {explicit} from addendS_eq i]\n'
          '  rw [show AEAudit.addendValue i R.c = AEAudit.v i cOp by\n'
          f'    unfold AEAudit.addendValue\n    simp only [R, {req}]]\n'
          '  exact cOp_c i\n')
    return s
def _audit_end2end_signed(spec, bit, order, req, swap, P):
    e2e = mp.namespace('End2End', P)
    W = spec.result_width
    nc = spec.c
    total = ('AffinityEngine.WeightedTraceGeneric.total AffinityEngine.FreshRawInput.F i '
             'AffinityEngine.FreshRawInput.frontier')
    recoder, data = (spec.b, spec.a) if swap else (spec.a, spec.b)
    rec_field, data_field = ('b', 'a') if swap else ('a', 'b')
    s = (f'import {mp.module_name("WeightedChain", P)}\n'
         f'import {mp.module_name("InputSpec", P)}\n'
         'import AEAudit.Request\nimport AEAudit.Finish\n'
         f'open PacSat AffinityEngine.FreshWord\nnamespace {e2e}\nset_option maxRecDepth 100000\n\n'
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
    s += _audit_signed_operand_bridge(recoder, f'R.{rec_field}', 'AffinityEngine.FreshWord.wRec',
                                      'uRec_eq', 'vRec_eq', 'AffinityEngine.InputSpec.specA', req)
    s += _audit_signed_operand_bridge(data, f'R.{data_field}', 'AffinityEngine.FreshWord.w1',
                                      'uData_eq', 'vData_eq', 'AffinityEngine.InputSpec.specB', req)
    c_rw = ''
    if nc:
        s += ('abbrev cOp : AEAudit.Operand := { signed := '
              + ('true' if nc.signed else 'false') + f', width := {nc.width}, bits := ['
              + _lean_operand_literal(nc) + '] }\n')
        s += _audit_signed_c_bridge(nc, req)
        c_rw = '  rw [cBridge i]\n'
    mul_comm = ('  rw [Int.mul_comm (AffinityEngine.InputSpec.specB i) '
                '(AffinityEngine.InputSpec.specA i)]\n' if swap else '')
    s += ('theorem resultRes (i : Nat → Bool) : AEAudit.result R i = '
         'AffinityEngine.InputSpec.resultNat i := by\n'
         '  rw [AffinityEngine.InputSpec.resultNat_spec i]\n'
         '  unfold AEAudit.result\n'
          '  rw [vRec_eq i, vData_eq i]\n' + c_rw +
          f'  simp only [R, {req}' + ('' if nc else
               ', AEAudit.addendValue, AffinityEngine.InputSpec.specC, Int.add_zero') + ']\n'
          + mul_comm + '\n'
         'theorem resultBridge (i : Nat → Bool) : AEAudit.result R i % 2^(R.resultBit + 1) = '
         'AffinityEngine.InputSpec.resultNat i % 2^(R.resultBit + 1) := by\n'
         '  rw [resultRes i]\n\n'
         'theorem retained (i : Nat → Bool) :\n'
         f'    AEAudit.po R i = some (AEAudit.bit ({total}) R.resultBit) := by\n'
         '  unfold AEAudit.po\n  rw [graphEq]\n  simp only [R, ' + req + ']\n'
         f'  rw [{mp.namespace("WeightedChain", P)}.retained i]\n'
         '  apply congrArg some\n  rw [AEAudit.bit, Nat.testBit_eq_decide_div_mod_eq]\n\n'
         'theorem normalized (i : Nat → Bool) :\n'
         f'    {total} % 2 ^ (R.resultBit + 1) = AEAudit.result R i % 2 ^ (R.resultBit + 1) := by\n'
         '  rw [resultRes i]\n'
         f'  have hb : R.resultBit = {bit} := rfl\n'
         '  rw [hb]\n')
    # ``InputSpec.normalized`` already states the congruence at the bit modulus
    # ``2^(bit+1)``; the previous ``W > bit+1`` rewrite produced a pattern that no
    # longer matched it (D6 audit §3.8 ``wide`` regression).  The direct proof is
    # correct for every ``W >= bit+1``.
    s += '  exact AffinityEngine.InputSpec.normalized i\n\n'
    s += (f'theorem {"mac" if nc else "mult"} : AEAudit.Claim {req} :=\n'
          f'  AEAudit.finish (T := fun i => {total}) R retained normalized\n\n'
          f'end {e2e}\n')
    return s
def _combine_edge_modules(out, datadir, P):
    """Combine the independent edge-certificate namespaces in dependency order."""
    paths = sorted(datadir.glob('Run_*.lean'), key=lambda p: p.name)
    paths = [p for p in paths if '_search_edges_' in p.name]
    paths += sorted(datadir.glob('CheckedBound_*.lean'), key=lambda p: p.name)
    paths += sorted(datadir.glob('CheckedEdge_*.lean'), key=lambda p: p.name)
    if not paths:
        return
    skip = {mp.module_name(path.stem, P) for path in paths}
    imports, bodies = [], []
    for path in paths:
        body = []
        for line in path.read_text().splitlines():
            if line.startswith('import '):
                name = line.removeprefix('import ').strip()
                if name not in skip and name not in imports:
                    imports.append(name)
            else:
                body.append(line)
        bodies.append('\n'.join(body))
    aggregate = datadir / 'CheckedEdges.lean'
    aggregate.write_text(''.join(f'import {name}\n' for name in imports)
                         + '\n'.join(bodies) + '\n')
    # Keep the original source files for prefix/naming and emitter-replay users;
    # the rewritten import graph no longer compiles them on the audited path.
    module = mp.module_name('CheckedEdges', P)
    for path in out.rglob('*.lean'):
        if path == aggregate or path in paths:
            continue
        lines = path.read_text().splitlines()
        out_lines, changed, inserted = [], False, False
        for line in lines:
            if line.startswith('import ') and line.removeprefix('import ').strip() in skip:
                if not inserted:
                    out_lines.append(f'import {module}')
                    inserted = True
                changed = True
                continue
            out_lines.append(line)
        if changed:
            path.write_text('\n'.join(out_lines) + '\n')


def _combine_row_modules(rowdir, input_spec, count, P):
    """Compile the unchanged row proofs in one Lean process/environment.

    Each FreshAlias/FreshRow namespace used to be a separate module, so a 32-row
    certificate paid for 64 Lean startups and 64 copies of the same imports.
    Concatenating the source bodies preserves every declaration and proof while
    removing that fixed per-module cost.  This matters for the frozen 180-second
    single-CPU fast regression budget.
    """
    if count <= 0:
        return
    paths = []
    for j in range(count):
        paths.extend((rowdir / f'FreshAlias{j}.lean', rowdir / f'FreshRow{j}.lean'))
    if not all(path.is_file() for path in paths):
        raise ValueError('cannot combine incomplete FreshAlias/FreshRow modules')
    skip = {mp.module_name(f'FreshAlias{j}', P) for j in range(count)}
    skip |= {mp.module_name(f'FreshRow{j}', P) for j in range(count)}
    imports, bodies = [], []
    for path in paths:
        body = []
        for line in path.read_text().splitlines():
            if line.startswith('import '):
                name = line.removeprefix('import ').strip()
                if name not in skip and name not in imports:
                    imports.append(name)
            else:
                body.append(line)
        bodies.append('\n'.join(body))
    aggregate = rowdir / 'FreshRows.lean'
    aggregate.write_text(''.join(f'import {name}\n' for name in imports)
                         + '\n'.join(bodies) + '\n')
    lines = input_spec.read_text().splitlines()
    out, inserted = [], False
    for line in lines:
        if line.startswith('import ') and line.removeprefix('import ').strip() in skip:
            if not inserted:
                out.append(f'import {mp.module_name("FreshRows", P)}')
                inserted = True
            continue
        out.append(line)
    if not inserted:
        raise ValueError('InputSpec does not import the generated row modules')
    input_spec.write_text('\n'.join(out) + '\n')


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
    _combine_row_modules(rowdir,mp.dest(ro,'InputSpec',P),len(rows),P)
    _combine_edge_modules(out,datadir,P)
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
    # interface v3 entry: `theorem mult|mac : AEAudit.Claim R`.
    if not signed:
        top.write_text(_audit_entry_unsigned(spec,bit,order,req,P))
    else:
        top.write_text(_audit_end2end_signed(spec,bit,order,req,swapped,P))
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
