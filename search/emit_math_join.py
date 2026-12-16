#!/usr/bin/env python3
"""Join certified Booth rows with a checked original-frontier theorem."""
import argparse
from pathlib import Path
from partial_product_model import MODELS, STRIDE, row_count, row_width
from booth_splice import operand_layout
from input_spec import (legacy_unsigned, lean_input_word, lean_operand_word,
                        operand_is_contiguous, load_input_spec)
import module_prefix as mp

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
        off=a.a_width+a.b_width
        cw=lean_input_word(off,nc)
        cnat='['+', '.join(str(2*(off+k+1)) for k in range(nc))+']'
        hlines='\n'.join(f'  have h{k} := pi i {2*(off+k+1)} (by decide) (by decide) (by decide)'
                         for k in range(nc))
        hnames=','.join(f'h{k}' for k in range(nc))
        s+=f'''
def cNat : List Nat := {cnat}
def cLinear : Linear := wpLinear (cols cNat 0)
def full : Linear := grouped ++ cLinear
abbrev addend (i : Nat → Bool) := {cw}
abbrev result (i : Nat → Bool) := product i + addend i

private theorem cWh (i : Nat → Bool) : wh F i cNat = Int.ofNat ({cw}) := by
{hlines}
  simp only [wh,cNat,List.map_cons,List.map_nil,val,Aig.denote_zero,{hnames}]
  simp only [inputNat,Finset.sum_range_succ,Finset.sum_range_zero,Int.natCast_add,Int.natCast_mul,Int.natCast_pow]
  norm_num [show bi false = 0 by decide] <;> ring

private theorem cEval (i : Nat → Bool) : eval (valuation F i) cLinear = Int.ofNat ({cw}) := by
  rw [cLinear,wpSound,valTotal]
  simp only [pow_zero,one_mul,wh]
  exact cWh i
'''
    s+=f'''
private theorem prefixF : prefixCheck F {tail}.F = true := by native_decide

'''
    if overlap:
        s+=f'''private theorem padded (i : Nat → Bool) : {overlap} (aInput i) {n} = 0 := by
  norm_num [{overlap},aInput,bval]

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
        s+=f'''
  unfold aInput
  rw [show ({stride*n}:Nat) = recoderLits.length by decide]
  exact wordFun_wordOf i recoderLits
'''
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
