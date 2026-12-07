#!/usr/bin/env python3
"""Join certified Booth rows with a checked original-frontier P63 theorem."""
import argparse
from pathlib import Path

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('--fresh-input-module')
    p.add_argument('--product-bit',type=int,choices=range(64),default=63)
    p.add_argument('--swap-operands',action='store_true')
    a=p.parse_args()
    if a.product_bit!=63 and not a.fresh_input_module:
        p.error('a fresh input module is required for non-P63 arithmetic')
    w=32;n=11
    x_offset=w if a.swap_operands else 0
    x_index=f'{x_offset}+k+1' if x_offset else 'k+1'
    arith_finish='exact Int.mul_comm _ _' if a.swap_operands else 'rfl'
    tail='PowerSCA.P63ColdFrontierOrigin'
    names=[f'PowerSCA.P63ColdFreshRow{j}' for j in range(n)]
    base= a.fresh_input_module or 'P63ColdFrontierOrigin'
    s=f'''import {base}
'''+''.join(f'import P63ColdFreshRow{j}\n' for j in range(n))+'''
open scoped BigOperators
open PacSat PowerSCA.Original PowerSCA.FreeCutTruth PowerSCA.P63WeightedTraceGeneric
open PowerSCA.P63ColdCarryArithmetic PowerSCA.P63ColdBoothArithmetic
open PowerSCA.P63ColdFreshBoothBase PowerSCA.P63ColdFreshWord
open PowerSCA.P63ColdLinearTrace PowerSCA.P63ColdModularWeights
namespace PowerSCA.{namespace}
set_option maxHeartbeats 0
set_option maxRecDepth 100000
set_option linter.unusedSimpArgs false
'''
    rterm=[]
    for j,x in enumerate(names):
        rterm.append(f'signedLinear {3*j} {x}.sign {x}.aliases')
        s+=f'''
private theorem r{j} (i : Nat → Bool) :
  eval (valuation F i) ({rterm[-1]}) =
    (digit (aInput i) {j} * (8:Int)^{j}) * wh F i w1 := by
  rw [signedValue]
  change (2:Int)^{3*j} *
    (wh F i {x}.aliases + bi (F.denote i {x}.sign) -
     34359738368 * bi (F.denote i {x}.sign)) = _
  rw [{x}.valSigned i, {x}.digitEq i]
  norm_num <;> ring
'''
    s+='def grouped : Linear := '+' ++ '.join(f'({x})'for x in rterm)+'\n'
    s+=f'''
abbrev M := ({1<<(a.product_bit+1)}:Nat)
abbrev product (i : Nat → Bool) := inputNat i 0 {w} * inputNat i {w} {w}

private theorem prefixF : prefixCheck F {tail}.F = true := by native_decide

private theorem padded (i : Nat → Bool) : overlap (aInput i) {n} = 0 := by
  norm_num [overlap,aInput,bval]

private theorem xSpec (i : Nat → Bool) : word (aInput i) {3*n} = Int.ofNat (inputNat i {x_offset} {w}) := by
  unfold word
  rw [show ({3*n}:Nat) = {w}+1 by decide,Finset.sum_range_succ]
  have X : bval (aInput i) {w} = 0 := by norm_num [bval,aInput]
  rw [X,zero_mul,add_zero]
  change (∑ j ∈ Finset.range {w}, bval (aInput i) j * (2:Int)^j) =
    ((∑ j ∈ Finset.range {w}, bitN (i (2*({x_offset}+j+1))) * 2^j : Nat):Int)
  push_cast
  apply Finset.sum_congr rfl
  intro k hk
  have h : k < {w} := Finset.mem_range.mp hk
  simp only [bval,aInput,if_pos h,bitN,zero_add]
  cases i (2*({x_index})) <;> rfl

private theorem expandRows (i : Nat → Bool) : eval (valuation F i) grouped =
    ∑ j ∈ Finset.range {n}, (digit (aInput i) j * (8:Int)^j) * wh F i w1 := by
  simp only [grouped,evalAppend,{','.join(f'r{j}'for j in range(n))},Finset.sum_range_succ,
    Finset.sum_range_zero,zero_add] <;> ring

private theorem arith (i : Nat → Bool) : eval (valuation F i) grouped =
    Int.ofNat (product i) := by
  rw [expandRows,productColumns (aInput i) (wh F i w1) {n} (padded i),xSpec i,ySpec i]
  {arith_finish}

private theorem spliceMod (i : Nat → Bool) :
    total F i {tail}.spliced % M = product i % M := by
  have R := canonicalModuloSound (valuation F i) (Int.ofNat M) (wpLinear {tail}.spliced)
    grouped (by native_decide)
  rw [wpSound,arith i] at R
  exact Int.ofNat_inj.mp R

private theorem rawBit (i : Nat → Bool) : product i / {1<<63} % 2 =
    bitN (source.denote i 13223) := by
  have h := totalPrefix F {tail}.F prefixF i {tail}.spliced (by native_decide)
  have m : (total {tail}.F i {tail}.spliced) % M = product i % M := by
    rw [← h]
    exact spliceMod i
  exact (p63mod _ _ m).symm.trans ({tail}.bitAtOrigin i)

theorem exact (i : Nat → Bool) :
    (source.outputs[0]?).map (source.denote i) =
    some (decide (product i / {1<<63} % 2 = 1)) := by
  rw [show source.outputs[0]? = some 13223 by native_decide]
  simp only [Option.map_some,Option.some.injEq,rawBit i]
  cases source.denote i 13223 <;> decide

#print axioms exact
end PowerSCA.P63ColdRestoredOriginal
'''
    s=s.replace('{namespace}',a.out.stem).replace('end PowerSCA.P63ColdRestoredOriginal','end PowerSCA.'+a.out.stem)
    if a.fresh_input_module:
        f=f'PowerSCA.{a.fresh_input_module}'
        beg=s.index('private theorem prefixF')
        end=s.index('private theorem padded',beg)
        s=s[:beg]+s[end:]
        s=s.replace(f'{tail}.spliced',f'{f}.start')
        pos=s.index('private theorem rawBit')
        s=s[:pos]+f'''
theorem normalized (i : Nat → Bool) :
    total F i {f}.frontier % M = product i % M := by
  exact ({f}.modulo i).symm.trans (spliceMod i)

#print axioms normalized
end PowerSCA.{a.out.stem}
'''
    a.out.write_text(s)
if __name__=='__main__':
    main()
