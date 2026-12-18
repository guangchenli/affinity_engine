#!/usr/bin/env python3
"""Join certified partial-product rows with a checked original-frontier theorem."""
import argparse
from pathlib import Path
from partial_product_model import MODELS, STRIDE, row_count, row_width, row_kinds, row_geometry
from booth_splice import operand_layout
from input_spec import (legacy_unsigned, lean_input_word, lean_operand_word,
                        operand_is_contiguous, load_input_spec)
import module_prefix as mp


def _cross_lits(recoder, data):
    """The two logical sign literals of the positive cross row."""
    return recoder.pu_literal(recoder.width - 1), data.pu_literal(data.width - 1)


def _addend_module(spec, W):
    """Lean defs of the addend's signed linear form and its value.

    Returns the block for ``cNat``/``cLinear``/``addendS``. Unsigned C is the
    plain bit linear form; signed C adds the negative sign coefficient
    ``-2^nc`` on the C MSB literal, so ``eval cLinear = S_c`` exactly and the
    ``canonicalModulo`` normalisation matches the start tokens built by
    ``signed_addend_terms``.

    A *constant* C sign literal (0/1, e.g. ``--assume c:nc-1=…``) must fold to the
    same structure the search frontier uses: ``signed_addend_terms`` materialises
    the sign weight as constant tokens in the literal-0 slot, so emitting the raw
    ``(csign, -2^nc)`` would put a constant in literal 1 (or, for a constant 0,
    wrongly keep a live ``-2^nc``) and ``native_decide`` rejects the two
    ``canonicalModulo`` forms as unequal. Fold a constant sign onto literal 0
    (a constant 0 becomes a dropped zero token), and leave a real primary-input
    sign literal untouched.
    """
    if spec.c is None:
        return ''
    nc = spec.c.width
    cnat = '[' + ', '.join(str(spec.c.pu_literal(k)) for k in range(nc)) + ']'
    if spec.c.signed:
        csign = spec.c.pu_literal(nc - 1)
        if csign == 0:
            # A constant-0 sign contributes nothing to S_c; keep the ``++`` shape
            # (a dropped-to-zero token) so the transfer's ``evalAppend`` step and
            # the canonical normal form both stay intact.
            clinear = 'wpLinear (cols cNat 0) ++ [(0, 0)]'
        elif csign == 1:
            clinear = f'wpLinear (cols cNat 0) ++ [(0, -(2:Int)^{nc})]'
        else:
            clinear = f'wpLinear (cols cNat 0) ++ [({csign}, -(2:Int)^{nc})]'
    else:
        clinear = 'wpLinear (cols cNat 0)'
    return f'''
def cNat : List Nat := {cnat}
def cLinear : Linear := {clinear}
def addendS (i : Nat → Bool) : Int := eval (valuation F i) cLinear
'''


def _signed_tail(a, spec, P, target, recoder, data, kinds, W, s_full, s_arith, n):
    """The shared ``resultS``/``resultNat``/``spliceMod``/``normalized`` tail."""
    f=mp.namespace(a.fresh_input_module,P)
    bridge=_result_nat_spec(spec, recoder, data, kinds, n, W, P) if spec.any_signed() else ''
    bridge_print='#print axioms resultNat_spec\n' if spec.any_signed() else ''
    return f'''
abbrev resultNat (i : Nat → Bool) : Nat := Int.toNat (resultS i % (2:Int)^{W})
{bridge}
private theorem spliceMod (i : Nat → Bool) :
    total F i {f}.start % {1<<(target+1)} = resultNat i % {1<<(target+1)} := by
  have R := canonicalModuloSound (valuation F i) ((2:Int)^({target+1})) (wpLinear {f}.start) {s_full} (by native_decide)
  rw [wpSound, {s_arith} i] at R
  exact signedModBridge (total F i {f}.start) {target+1} {W} (resultS i) (by decide) R

theorem normalized (i : Nat → Bool) :
    total F i {f}.frontier % {1<<(target+1)} = resultNat i % {1<<(target+1)} := by
  exact ({f}.modulo i).symm.trans (spliceMod i)

#print axioms normalized
{bridge_print}end AffinityEngine.{mp.module_name(a.out.stem,P)}
'''


def _result_nat_spec(spec, recoder, data, kinds, n, W, P=''):
    """The canonical ``resultNat_spec`` bridge: ``resultNat`` equals the requested
    width's truncation of the *original* input specification's signed value
    ``S_a*S_b + S_c`` (unsigned operands have sign ``0``, an absent addend is 0).

    A wide result materializes the positive cross row and the identity is exact
    (``signedMulExpand``/``signedMacExpand``); a narrow result never carries the
    cross row, so it only holds modulo ``2^W`` (``crossTermModZero`` + ``dropCross``)
    and the emitted statement must never claim an exact ``Int`` equality there.
    """
    nr,nd=recoder.width,data.width
    sa=recoder.pu_literal(nr-1) if recoder.signed else None
    sb=data.pu_literal(nd-1) if data.signed else None
    both=recoder.signed and data.signed
    cross='cross' in kinds
    narrow=both and not cross
    corr_data=kinds.index('corr_data') if 'corr_data' in kinds else None
    specA=(f'(wh F i wRec : Int) - (2:Int)^{nr} * bi (F.denote i {sa})'
           if recoder.signed else '(wh F i wRec : Int)')
    specB=(f'(wh F i w1 : Int) - (2:Int)^{nd} * bi (F.denote i {sb})'
           if data.signed else '(wh F i w1 : Int)')
    specC='addendS i' if spec.c is not None else '0'
    if recoder.signed:
        hA=f'''  have hA : wordS (aInput i) {n} = specA i := by
    rw [wordS_aInput i {n} (by decide)]
    unfold specA
    have h : (wordOf i recoderLits : Int) = wh F i wRec := by
      rw [show recoderLits = wRec by decide]
      exact (by simpa only [Int.ofNat_eq_natCast] using wordOf_wh i wRec)
    rw [h]
    have hd : recoderLits.getD ({nr}-1) 0 = {sa} := by decide
    rw [hd]
'''
    else:
        hA=f'''  have hA : word (aInput i) {n} = specA i := by
    rw [word_aInput i {n} (by decide)]
    unfold specA
    rw [show recoderLits = wRec by decide]
'''
    hc=''
    if corr_data is not None:
        # ``FreshRow`` is a *generated* module, so its namespace must carry the
        # ``--module-prefix`` (per-bit whole-word runs use ``Bit{k}``); only the
        # bundled foundation ``FiniteMux`` is referenced unprefixed.
        row=mp.namespace(f'FreshRow{corr_data}',P)
        hc=f'''  have hc : codeNeg ({row}.control i) = -bi (F.denote i {sb}) := by
    simp only [{row}.control, {row}.ctlLit,
      AffinityEngine.FiniteMux.QuadLit.read, codeNeg]
'''
    defs=['abbrev specA (i : Nat → Bool) : Int := '+specA,
          'abbrev specB (i : Nat → Bool) : Int := '+specB,
          'abbrev specC (i : Nat → Bool) : Int := '+specC]
    if narrow:
        defs.append(f'abbrev crossTerm (i : Nat → Bool) : Int := '
                    f'(2:Int)^{nr+nd} * (bi (F.denote i {sa}) * bi (F.denote i {sb}))')
    dstmt=('productS i = specA i * specB i - crossTerm i' if narrow
           else 'productS i = specA i * specB i')
    sme='rw [signedMulExpand]\n  ' if both else ''
    productSpec=f'''private theorem productSpec (i : Nat → Bool) : {dstmt} := by
{hA}{hc}  simp only [productS]
  rw [hA{', hc' if corr_data is not None else ''}]
  try (unfold specA specB)
  {sme}try ring
'''
    if narrow:
        rterm='specA i * specB i + specC i' if spec.c is not None else 'specA i * specB i'
        lterm=('specA i * specB i - crossTerm i + specC i' if spec.c is not None
               else 'specA i * specB i - crossTerm i')
        tailc='  simp only [specC, add_zero]\n' if spec.c is None else ''
        result=f'''theorem resultNat_spec (i : Nat → Bool) :
    resultNat i = Int.toNat ((specA i * specB i + specC i) % (2:Int)^{W}) := by
  unfold resultNat resultS
  rw [productSpec]
  congr 1
  have he : {lterm} = {rterm} + (-(crossTerm i)) := by ring
  rw [he]
  have ht : (-(crossTerm i)) % (2:Int)^{W} = 0 := by
    apply Int.emod_eq_zero_of_dvd
    unfold crossTerm
    obtain ⟨k,hk⟩ := Int.dvd_of_emod_eq_zero
      (crossTermModZero (bi (F.denote i {sa})) (bi (F.denote i {sb})) {nr} {nd} {W} (by decide))
    exact ⟨-k, by rw [hk]; ring⟩
  rw [dropCross ({rterm}) (-(crossTerm i)) ((2:Int)^{W}) ht]
{tailc}'''
    else:
        tailc='  simp only [specC, add_zero]\n' if spec.c is None else ''
        result=f'''theorem resultNat_spec (i : Nat → Bool) :
    resultNat i = Int.toNat ((specA i * specB i + specC i) % (2:Int)^{W}) := by
  unfold resultNat resultS
  rw [productSpec]
{tailc}'''
    return '\n'.join(defs)+'\n'+productSpec+'\n'+result



def emit_signed_booth(a,spec,P,target):
    """The signed Booth certificate.

    MSB-extended recoder rows decodes to ``S_recoder``; a signed data operand
    still contributes ``-2^nd s_data U_recoder`` as a correction row; both
    signed operands additionally need the positive single-bit cross row
    ``q = s_a ∧ s_b`` at ``shift = na+nb``, since the MSB-extended controls do
    not carry the cross term. The result width is ``spec.result_width`` and the
    canonical product is ``S_a S_b`` (``resultS = productS + S_c``).
    """
    recoder,data=operand_layout(spec,a.swap_operands)
    nr,nd=recoder.width,data.width
    W=spec.result_width
    stride=STRIDE[a.model]
    n_rows=row_count(a.model,nr)
    n=stride*n_rows
    fw=mp.namespace('FreshWord',P)
    kinds=row_kinds(a.model,spec,a.swap_operands)
    nall=len(kinds)
    rows=[mp.namespace(f'FreshRow{j}',P) for j in range(nall)]
    base=mp.module_name(a.fresh_input_module,P) if a.fresh_input_module else 'FrontierOrigin'
    digit={
        'radix8':'digit',
        'radix4':'digit4',
        'radix2':'digit2',
    }[a.model]
    overlap={
        'radix8':'overlap',
        'radix4':'overlap4',
        'radix2':'overlap2',
    }[a.model]
    pc=('productColumnsS' if a.model=='radix8' else
        'productColumnsS4' if a.model=='radix4' else 'productColumnsS2') if recoder.signed else None
    pc_u=('productColumns' if a.model=='radix8' else
          'productColumns4' if a.model=='radix4' else 'productColumns2')
    corr_data=kinds.index('corr_data') if 'corr_data' in kinds else None
    cross=kinds.index('cross') if 'cross' in kinds else None
    sa,sb=_cross_lits(recoder,data)
    extra='import PartialProductModels\n' if a.model!='radix8' else ''
    model_open='AffinityEngine.PartialProductModels ' if extra else ''
    import_lines='import '+base+'\n'+''.join('import '+mp.module_name(f'FreshRow{j}',P)+'\n' for j in range(nall))
    s=f'''{import_lines}{extra}import SignedArithmetic
open scoped BigOperators
open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric
open AffinityEngine.CarryArithmetic AffinityEngine.BoothArithmetic
open AffinityEngine.FreshBoothBase {fw} {model_open}AffinityEngine.SignedArithmetic
open AffinityEngine.LinearTrace AffinityEngine.ModularWeights
namespace AffinityEngine.{mp.module_name(a.out.stem,P)}
set_option maxHeartbeats 0
set_option maxRecDepth 100000
set_option linter.unusedSimpArgs false
'''
    rterms=[]
    for j,kind in enumerate(kinds):
        x=rows[j]
        if kind=='data':
            rterms.append(f'signedLinear {stride*j} {x}.sign {x}.aliases')
            s+=f'''
private theorem r{j} (i : Nat → Bool) :
  eval (valuation F i) ({rterms[-1]}) = ({digit} (aInput i) {j} * ({1<<stride}:Int)^{j}) * wh F i w1 := by
  rw [signedValue]
  change (2:Int)^{stride*j} * (wh F i {x}.aliases + bi (F.denote i {x}.sign) - {1<<row_width(a.model,nd)} * bi (F.denote i {x}.sign)) = _
  rw [{x}.valSigned i, {x}.digitEq i]
  norm_num <;> ring
'''
        elif kind=='corr_data':
            rterms.append(f'signedLinear {nd} {x}.sign {x}.aliases')
            s+=f'''
private theorem r{j} (i : Nat → Bool) :
  eval (valuation F i) ({rterms[-1]}) = (codeNeg ({x}.control i) * (2:Int)^{nd}) * wh F i wRec := by
  rw [signedValue]
  change (2:Int)^{nd} * (wh F i {x}.aliases + bi (F.denote i {x}.sign) - {1<<nr} * bi (F.denote i {x}.sign)) = _
  rw [{x}.valSigned i]
  ring
'''
        elif kind=='cross':
            rterms.append(f'signedLinear {nr+nd} 0 {x}.aliases')
            s+=f'''
private theorem r{j} (i : Nat → Bool) :
  eval (valuation F i) ({rterms[-1]}) = (2:Int)^{nr+nd} * (bi (F.denote i {sa}) * bi (F.denote i {sb})) := by
  rw [signedValue]
  change (2:Int)^{nr+nd} * (wh F i {x}.aliases + bi (F.denote i 0) - 2 * bi (F.denote i 0)) = _
  rw [{x}.valSigned i]
  have hz : bi (F.denote i 0) = 0 := by simp [Aig.denote_zero]
  simp only [hz, mul_zero, zero_mul, add_zero, sub_zero]
'''
        else:
            raise ValueError(kind)
    s+='\ndef grouped : Linear := '+' ++ '.join(f'({t})' for t in rterms)+'\n'
    recoder_term=f'(wordS (aInput i) {n})' if recoder.signed else f'(word (aInput i) {n})'
    data_term=(f' + (2:Int)^{nd} * codeNeg ({rows[corr_data]}.control i) * wh F i wRec') if data.signed else ''
    cross_term=(f' + (2:Int)^{nr+nd} * (bi (F.denote i {sa}) * bi (F.denote i {sb}))') if cross is not None else ''
    s+=f'''
abbrev W : Nat := {W}
abbrev productS (i : Nat → Bool) : Int := {recoder_term} * wh F i w1{data_term}{cross_term}
'''
    s+=_addend_module(spec,W)
    if spec.c is not None:
        s+='\nabbrev resultS (i : Nat → Bool) : Int := productS i + addendS i\n'
    else:
        s+='\nabbrev resultS (i : Nat → Bool) : Int := productS i\n'
    corr_rhs=''
    if data.signed:
        corr_rhs+=f' + (codeNeg ({rows[corr_data]}.control i) * (2:Int)^{nd}) * wh F i wRec'
    if cross is not None:
        corr_rhs+=f' + (2:Int)^{nr+nd} * (bi (F.denote i {sa}) * bi (F.denote i {sb}))'
    padded=''
    if not recoder.signed:
        rn=f'{overlap},aInput,bval'+('' if operand_is_contiguous(recoder) else ',recoderLits')
        padded=f'''
private theorem padded (i : Nat → Bool) : {overlap} (aInput i) {n} = 0 := by
  norm_num [{rn}]

'''
    s+=f'''{padded}private theorem expandRows (i : Nat → Bool) : eval (valuation F i) grouped =
    ∑ j ∈ Finset.range {n_rows}, ({digit} (aInput i) j * ({1<<stride}:Int)^j) * wh F i w1{corr_rhs} := by
  simp only [grouped,evalAppend,{','.join(f'r{j}' for j in range(nall))},Finset.sum_range_succ,
    Finset.sum_range_zero,zero_add] <;> ring

private theorem arith (i : Nat → Bool) : eval (valuation F i) grouped = productS i := by
  rw [expandRows,{pc if recoder.signed else pc_u} (aInput i) (wh F i w1) {n_rows} {'(by decide)' if recoder.signed else '(padded i)'}]
  all_goals simp only [productS{',wordS' if recoder.signed else ''}]
  all_goals ring
'''
    if spec.c is not None:
        s+=f'''
def full : Linear := grouped ++ cLinear

private theorem arithC (i : Nat → Bool) : eval (valuation F i) full = resultS i := by
  simp only [full, evalAppend, arith, resultS, addendS]
'''
    s+=_signed_tail(a,spec,P,target,recoder,data,kinds,W,
                    'full' if spec.c is not None else 'grouped',
                    'arithC' if spec.c is not None else 'arith', n)
    a.out.write_text(s)


def emit_signed_simple(a,spec,P,target):
    """The signed ``simple`` certificate: unsigned AND rows plus sign-correction rows.

    Both signed operands also need the positive single-bit cross row, and a
    signed addend joins through ``cLinear``. ``productS`` is canonical
    ``S_a S_b`` and ``resultS = productS + S_c`` at the spec's result width.
    """
    recoder,data=operand_layout(spec,a.swap_operands)
    nr,nd=recoder.width,data.width
    W=spec.result_width
    fw=mp.namespace('FreshWord',P)
    from partial_product_model import row_geometry
    shifts=[s for s,_ in row_geometry('simple',spec,a.swap_operands)]
    kinds=row_kinds('simple',spec,a.swap_operands)
    n=len(kinds)
    rows=[mp.namespace(f'FreshRow{j}',P) for j in range(n)]
    base=mp.module_name(a.fresh_input_module,P) if a.fresh_input_module else 'FrontierOrigin'
    sa,sb=_cross_lits(recoder,data)
    corr_rec=kinds.index('corr_recoder') if 'corr_recoder' in kinds else None
    corr_data=kinds.index('corr_data') if 'corr_data' in kinds else None
    cross=kinds.index('cross') if 'cross' in kinds else None
    import_lines='import '+base+'\n'+''.join('import '+mp.module_name(f'FreshRow{j}',P)+'\n' for j in range(n))
    s=f'''{import_lines}import PartialProductModels
import SignedArithmetic
open scoped BigOperators
open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric
open AffinityEngine.CarryArithmetic AffinityEngine.BoothArithmetic
open AffinityEngine.FreshBoothBase {fw} AffinityEngine.PartialProductModels AffinityEngine.SignedArithmetic
open AffinityEngine.LinearTrace AffinityEngine.ModularWeights
namespace AffinityEngine.{mp.module_name(a.out.stem,P)}
set_option maxHeartbeats 0
set_option maxRecDepth 100000
set_option linter.unusedSimpArgs false
'''
    rterms=[]
    for j,kind in enumerate(kinds):
        x=rows[j]
        if kind=='data':
            rterms.append(f'signedLinear {j} {x}.sign {x}.aliases')
            s+=f'''
private theorem r{j} (i : Nat → Bool) :
  eval (valuation F i) ({rterms[-1]}) = (bval (aInput i) {j} * (2:Int)^{j}) * wh F i w1 := by
  rw [signedValue]
  change (2:Int)^{j} * (wh F i {x}.aliases + bi (F.denote i {x}.sign) - {1<<nd} * bi (F.denote i {x}.sign)) = _
  rw [{x}.valSigned i, {x}.digitEq i]
  norm_num <;> ring
'''
        elif kind=='corr_recoder':
            rterms.append(f'signedLinear {nr} {x}.sign {x}.aliases')
            s+=f'''
private theorem r{j} (i : Nat → Bool) :
  eval (valuation F i) ({rterms[-1]}) = (codeNeg ({x}.control i) * (2:Int)^{nr}) * wh F i w1 := by
  rw [signedValue]
  change (2:Int)^{nr} * (wh F i {x}.aliases + bi (F.denote i {x}.sign) - {1<<nd} * bi (F.denote i {x}.sign)) = _
  rw [{x}.valSigned i]
  ring
'''
        elif kind=='corr_data':
            rterms.append(f'signedLinear {nd} {x}.sign {x}.aliases')
            s+=f'''
private theorem r{j} (i : Nat → Bool) :
  eval (valuation F i) ({rterms[-1]}) = (codeNeg ({x}.control i) * (2:Int)^{nd}) * wh F i wRec := by
  rw [signedValue]
  change (2:Int)^{nd} * (wh F i {x}.aliases + bi (F.denote i {x}.sign) - {1<<nr} * bi (F.denote i {x}.sign)) = _
  rw [{x}.valSigned i]
  ring
'''
        elif kind=='cross':
            rterms.append(f'signedLinear {nr+nd} 0 {x}.aliases')
            s+=f'''
private theorem r{j} (i : Nat → Bool) :
  eval (valuation F i) ({rterms[-1]}) = (2:Int)^{nr+nd} * (bi (F.denote i {sa}) * bi (F.denote i {sb})) := by
  rw [signedValue]
  change (2:Int)^{nr+nd} * (wh F i {x}.aliases + bi (F.denote i 0) - 2 * bi (F.denote i 0)) = _
  rw [{x}.valSigned i]
  have hz : bi (F.denote i 0) = 0 := by simp [Aig.denote_zero]
  simp only [hz, mul_zero, zero_mul, add_zero, sub_zero]
'''
        else:
            raise ValueError(kind)
    s=s.replace('<<','< <')
    s+='\ndef grouped : Linear := '+' ++ '.join(f'({t})' for t in rterms)+'\n'
    recoder_term=f'(wordS (aInput i) {nr})' if recoder.signed else f'(word (aInput i) {nr})'
    data_term=(f' + (2:Int)^{nd} * codeNeg ({rows[corr_data]}.control i) * wh F i wRec') if data.signed else ''
    cross_term=(f' + (2:Int)^{nr+nd} * (bi (F.denote i {sa}) * bi (F.denote i {sb}))') if cross is not None else ''
    s+=f'''
abbrev W : Nat := {W}
abbrev productS (i : Nat → Bool) : Int := {recoder_term} * wh F i w1{data_term}{cross_term}
'''
    s+=_addend_module(spec,W)
    if spec.c is not None:
        s+='\nabbrev resultS (i : Nat → Bool) : Int := productS i + addendS i\n'
    else:
        s+='\nabbrev resultS (i : Nat → Bool) : Int := productS i\n'
    corr_rhs=''
    if recoder.signed:
        corr_rhs+=f' + (codeNeg ({rows[corr_rec]}.control i) * (2:Int)^{nr}) * wh F i w1'
    if data.signed:
        corr_rhs+=f' + (codeNeg ({rows[corr_data]}.control i) * (2:Int)^{nd}) * wh F i wRec'
    if cross is not None:
        corr_rhs+=f' + (2:Int)^{nr+nd} * (bi (F.denote i {sa}) * bi (F.denote i {sb}))'
    s+=f'''
private theorem expandRows (i : Nat → Bool) : eval (valuation F i) grouped =
    (∑ j ∈ Finset.range {nr}, (bval (aInput i) j * (2:Int)^j) * wh F i w1){corr_rhs} := by
  simp only [grouped,evalAppend,{','.join(f'r{j}' for j in range(n))},Finset.sum_range_succ,
    Finset.sum_range_zero,zero_add] <;> ring

private theorem arith (i : Nat → Bool) : eval (valuation F i) grouped = productS i := by
  rw [expandRows,productColumnsSimple (aInput i) (wh F i w1) {nr}{', '+rows[corr_rec]+'.digitEq i' if recoder.signed else ''}]
  all_goals simp only [productS{',wordS' if recoder.signed else ''}]
  all_goals ring
'''
    if spec.c is not None:
        s+=f'''
def full : Linear := grouped ++ cLinear

private theorem arithC (i : Nat → Bool) : eval (valuation F i) full = resultS i := by
  simp only [full, evalAppend, arith, resultS, addendS]
'''
    s+=_signed_tail(a,spec,P,target,recoder,data,kinds,W,
                    'full' if spec.c is not None else 'grouped',
                    'arithC' if spec.c is not None else 'arith', nr)
    a.out.write_text(s)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('--input-spec',type=Path)
    p.add_argument('--fresh-input-module')
    p.add_argument('--a-width',type=int,default=32)
    p.add_argument('--b-width',type=int,default=32)
    p.add_argument('--c-width',type=int,default=0,help='addend width for R = A*B + C (default: 0)')
    p.add_argument('--product-bit',type=int)
    p.add_argument('--swap-operands',action='store_true')
    p.add_argument('--model',choices=MODELS,default='radix8')
    mp.add_argument(p)
    a=p.parse_args();P=mp.validated(p,a.module_prefix)
    if a.input_spec:
        spec=load_input_spec(a.input_spec)
        a.a_width,a.b_width=spec.a.width,spec.b.width
        a.c_width=spec.c.width if spec.c else 0
    else:
        if a.a_width<=0 or a.b_width<=0:
            p.error('operand widths must be positive')
        spec=legacy_unsigned(a.a_width,a.b_width,0,0)
    target=spec.result_bit if a.product_bit is None else a.product_bit
    result_width=spec.result_width
    if not 0<=target<result_width:
        p.error(f'product bit must be in 0..{result_width-1}')
    if a.model=='simple' and spec.any_signed():
        if not a.fresh_input_module:
            p.error('a fresh input module is required for this arithmetic')
        emit_signed_simple(a,spec,P,target)
        return
    if a.model!='simple' and spec.any_signed():
        if not a.fresh_input_module:
            p.error('a fresh input module is required for this arithmetic')
        emit_signed_booth(a,spec,P,target)
        return
    if ((a.a_width,a.b_width,target,a.model)!=(32,32,63,'radix8')) and not a.fresh_input_module:
        p.error('a fresh input module is required for this arithmetic')
    recoder,data=operand_layout(spec,a.swap_operands)
    recoder_width,data_width=recoder.width,data.width
    x_offset=recoder.bits[0].index
    product_words=lean_operand_word(spec.a)+' * '+lean_operand_word(spec.b)
    n=row_count(a.model,recoder_width)
    stride=STRIDE[a.model]
    digit,overlap,product_columns={
        'radix8':('digit','overlap','productColumns'),
        'radix4':('digit4','overlap4','productColumns4'),
        'radix2':('digit2','overlap2','productColumns2'),
        'simple':('bval',None,'productColumnsSimple'),
    }[a.model]
    extra='import PartialProductModels\n' if a.model!='radix8' else ''
    model_open='open AffinityEngine.PartialProductModels\n' if extra else ''
    x_index=f'{x_offset}+k+1' if x_offset else 'k+1'
    arith_finish='exact Int.mul_comm _ _' if a.swap_operands else 'rfl'
    tail='AffinityEngine.FrontierOrigin'
    fw=mp.namespace('FreshWord',P)
    names=[mp.namespace(f'FreshRow{j}',P) for j in range(n)]
    base= mp.module_name(a.fresh_input_module,P) if a.fresh_input_module else 'FrontierOrigin'
    s=f'''import {base}
{extra}'''+''.join('import '+mp.module_name(f'FreshRow{j}',P)+'\n' for j in range(n))+model_open+'''
open scoped BigOperators
open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric
open AffinityEngine.CarryArithmetic AffinityEngine.BoothArithmetic
open AffinityEngine.FreshBoothBase '''+fw+'''
open AffinityEngine.LinearTrace AffinityEngine.ModularWeights
namespace AffinityEngine.{namespace}
set_option maxHeartbeats 0
set_option maxRecDepth 100000
set_option linter.unusedSimpArgs false
'''
    rterm=[]
    for j,x in enumerate(names):
        rterm.append(f'signedLinear {stride*j} {x}.sign {x}.aliases')
        s+=f'''
private theorem r{j} (i : Nat → Bool) :
  eval (valuation F i) ({rterm[-1]}) =
    ({digit} (aInput i) {j} * ({1<<stride}:Int)^{j}) * wh F i w1 := by
  rw [signedValue]
  change (2:Int)^{stride*j} *
    (wh F i {x}.aliases + bi (F.denote i {x}.sign) -
     {1<<row_width(a.model,data_width)} * bi (F.denote i {x}.sign)) = _
  rw [{x}.valSigned i, {x}.digitEq i]
  norm_num <;> ring
'''
    s+='def grouped : Linear := '+' ++ '.join(f'({x})'for x in rterm)+'\n'
    nc=a.c_width
    s+=f'''
abbrev M := ({1<<(target+1)}:Nat)
abbrev product (i : Nat → Bool) := {product_words}
'''
    if nc:
        # Read the addend bit sources from the specification (not a hardcoded
        # contiguous ``a+b`` offset) so keep/compact/sparse layouts agree.
        c_lits=[spec.c.pu_literal(k) for k in range(nc)]
        c_contig=operand_is_contiguous(spec.c)
        cw=lean_input_word(spec.c.bits[0].index,nc) if c_contig else 'wordOf i cNat'
        cnat='['+', '.join(str(l) for l in c_lits)+']'
        real=[(k,l) for k,l in enumerate(c_lits) if l>1]
        hlines='\n'.join(f'  have h{k} := pi i {l} (by decide) (by decide) (by decide)'
                         for k,l in real)
        hnames=','.join(f'h{k}' for k,l in real)
        if c_contig:
            cwh=f'''  simp only [wh,cNat,List.map_cons,List.map_nil,val,Aig.denote_zero,{hnames}]
  simp only [inputNat,Finset.sum_range_succ,Finset.sum_range_zero,Int.natCast_add,Int.natCast_mul,Int.natCast_pow]
  norm_num [show bi false = 0 by decide] <;> ring'''
        else:
            cwh='  exact (wordOf_wh i cNat).symm'
        s+=f'''
def cNat : List Nat := {cnat}
def cLinear : Linear := wpLinear (cols cNat 0)
def full : Linear := grouped ++ cLinear
abbrev addend (i : Nat → Bool) := {cw}
abbrev result (i : Nat → Bool) := product i + addend i

private theorem cWh (i : Nat → Bool) : wh F i cNat = Int.ofNat ({cw}) := by
{hlines}
{cwh}

private theorem cEval (i : Nat → Bool) : eval (valuation F i) cLinear = Int.ofNat ({cw}) := by
  rw [cLinear,wpSound,valTotal]
  simp only [pow_zero,one_mul,wh]
  exact cWh i
'''
    s+=f'''
private theorem prefixF : prefixCheck F {tail}.F = true := by native_decide

'''
    if overlap:
        pad_names=f'{overlap},aInput,bval'+('' if operand_is_contiguous(recoder) else ',recoderLits')
        s+=f'''private theorem padded (i : Nat → Bool) : {overlap} (aInput i) {n} = 0 := by
  norm_num [{pad_names}]

'''
    xspec_contiguous=operand_is_contiguous(recoder)
    if xspec_contiguous:
        s+=f'''private theorem xSpec (i : Nat → Bool) : word (aInput i) {stride*n} = Int.ofNat ({lean_input_word(x_offset,recoder_width)}) := by
  unfold word
'''
        pad=stride*n-recoder_width
        if pad:
            s+=f'  rw [show ({stride*n}:Nat) = {recoder_width}'+ '+1'*pad+' by decide'+ ',Finset.sum_range_succ'*pad+']\n'
            for k in range(pad):
                s+=f'  have X{k} : bval (aInput i) ({recoder_width}'+ '+1'*k+') = 0 := by norm_num [bval,aInput]\n'
            s+='  simp only ['+', '.join(f'X{k}' for k in range(pad))+', zero_mul, add_zero]\n'
    else:
        s+=f'''private theorem xSpec (i : Nat → Bool) : word (aInput i) {stride*n} = Int.ofNat (wordOf i recoderLits) := by
'''
    acb=''
    if nc:
        acb='''
private theorem arithC (i : Nat → Bool) : eval (valuation F i) full = Int.ofNat (result i) := by
  rw [full,evalAppend,arith i,cEval i]
  exact (Int.natCast_add (product i) (addend i)).symm
'''
    s_rhs='result i' if nc else 'product i'
    s_full='full' if nc else 'grouped'
    s_arith='arithC' if nc else 'arith'
    if xspec_contiguous:
        s+=f'''
  change (∑ j ∈ Finset.range {recoder_width}, bval (aInput i) j * (2:Int)^j) =
    ((∑ j ∈ Finset.range {recoder_width}, bitN (i (2*({x_offset}+j+1))) * 2^j : Nat):Int)
  push_cast
  apply Finset.sum_congr rfl
  intro k hk
  have h : k < {recoder_width} := Finset.mem_range.mp hk
  simp only [bval,aInput,if_pos h,bitN,zero_add]
  cases i (2*({x_index})) <;> rfl
'''
    else:
        # Sparse recoder: the Booth word is ``stride*n`` wide but the explicit
        # recoder list is ``na`` wide and reads false above the operand, so pad
        # the word by the extra zero slots before folding back to ``word`` and
        # applying ``wordFun_wordOf`` (never equate ``stride*n`` with the raw
        # recoderLits.length).
        s+='''
  unfold word
'''
        rpad=stride*n-recoder_width
        if rpad:
            s+=f'  rw [show ({stride*n}:Nat) = {recoder_width}'+ '+1'*rpad+' by decide'+ ',Finset.sum_range_succ'*rpad+']\n'
            for k in range(rpad):
                s+=f'  have X{k} : bval (aInput i) ({recoder_width}'+ '+1'*k+') = 0 := by norm_num [bval,aInput,recoderLits]\n'
            s+='  simp only ['+', '.join(f'X{k}' for k in range(rpad))+', zero_mul, add_zero]\n'
        s+='  change word (aInput i) recoderLits.length = Int.ofNat (wordOf i recoderLits)\n'
        s+='  exact wordFun_wordOf i recoderLits\n'
    s+=f'''

private theorem expandRows (i : Nat → Bool) : eval (valuation F i) grouped =
    ∑ j ∈ Finset.range {n}, ({digit} (aInput i) j * ({1<<stride}:Int)^j) * wh F i w1 := by
  simp only [grouped,evalAppend,{','.join(f'r{j}'for j in range(n))},Finset.sum_range_succ,
    Finset.sum_range_zero,zero_add] <;> ring

private theorem arith (i : Nat → Bool) : eval (valuation F i) grouped =
    Int.ofNat (product i) := by
  rw [expandRows,{product_columns} (aInput i) (wh F i w1) {n}{' (padded i)' if overlap else ''},xSpec i,ySpec i]
  {arith_finish}
{acb}
private theorem spliceMod (i : Nat → Bool) :
    total F i {tail}.spliced % M = {s_rhs} % M := by
  have R := canonicalModuloSound (valuation F i) (Int.ofNat M) (wpLinear {tail}.spliced)
    {s_full} (by native_decide)
  rw [wpSound,{s_arith} i] at R
  exact Int.ofNat_inj.mp R

private theorem rawBit (i : Nat → Bool) : product i / {1<<63} % 2 =
    bitN (source.denote i 13223) := by
  have h := totalPrefix F {tail}.F prefixF i {tail}.spliced (by native_decide)
  have m : (total {tail}.F i {tail}.spliced) % M = product i % M := by
    rw [← h]
    exact spliceMod i
  exact (mod _ _ m).symm.trans ({tail}.bitAtOrigin i)

theorem exact (i : Nat → Bool) :
    (source.outputs[0]?).map (source.denote i) =
    some (decide (product i / {1<<63} % 2 = 1)) := by
  rw [show source.outputs[0]? = some 13223 by native_decide]
  simp only [Option.map_some,Option.some.injEq,rawBit i]
  cases source.denote i 13223 <;> decide

#print axioms exact
end AffinityEngine.RestoredOriginal
'''
    modpath=mp.module_name(a.out.stem,P)
    s=s.replace('{namespace}',modpath).replace('end AffinityEngine.RestoredOriginal','end AffinityEngine.'+modpath)
    if a.fresh_input_module:
        f=mp.namespace(a.fresh_input_module,P)
        beg=s.index('private theorem prefixF')
        end=s.index('private theorem padded' if overlap else 'private theorem xSpec',beg)
        s=s[:beg]+s[end:]
        s=s.replace(f'{tail}.spliced',f'{f}.start')
        pos=s.index('private theorem rawBit')
        s=s[:pos]+f'''
theorem normalized (i : Nat → Bool) :
    total F i {f}.frontier % M = {s_rhs} % M := by
  exact ({f}.modulo i).symm.trans (spliceMod i)

#print axioms normalized
end AffinityEngine.{modpath}
'''
    a.out.write_text(s)
if __name__=='__main__':
    main()
