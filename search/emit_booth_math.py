#!/usr/bin/env python3
"""Generate certificates for partial product rows from local logic and word arithmetic."""
import argparse
import json
from pathlib import Path
from aigio import Builder,read
from booth_candidates import control_pins
from booth_splice import make_rows
from partial_product_model import MODELS, STRIDE, row_count, row_width, row_kinds, cross_term_row
from input_spec import (lean_input_word, operand_roles, legacy_unsigned,
                        operand_is_contiguous, load_input_spec)
import module_prefix as mp

def array(xs):
    return '#['+', '.join(map(str,xs))+']'
def liste(xs):
    return '['+', '.join(map(str,xs))+']'
def gates_builder(n,g):
    b=Builder(n)
    b.gates=g[:];b.canon={v:2*(n+i+1) for i,v in enumerate(g)}
    return b
# A boolean ``Expr`` is a *tree*; expanding a shared AIG DAG unfolds it into a
# (potentially) exponentially sized expression. The cap keeps that failure inside
# a bounded budget, but an over-cap cone is not rejected outright: when the
# *projected* tree length exceeds it we switch to a shared ``let`` encoding (a
# DAG whose distinct gate nodes are bound once and referenced by name), so a
# necessary small certificate (a small AIG whose cone reconverges heavily) still
# emits a linear-size term instead of a giant one. The tree path is byte-identical
# to the legacy output for every cone that stays under the cap. Budgeted callers
# (their own node budget) never take the shared path.
AST_CHAR_CAP=250000

def _ast_gate(N,G,l,pins):
    """The two gate operands of ``l`` (validating the local cut)."""
    a,b=G[l//2-N-1] if l//2>N else (None,None)
    if a is None:
        raise ValueError(f'Incomplete local cut at {l} and pins {pins}')
    return a,b

def _ast_len(N,G,pins,l,memo,denot):
    """Projected character length of the (unshared) expansion at ``l``.

    Computed on the DAG (memoized per literal), so it is exact and cheap even
    when the tree it describes is huge (Python big integers).
    """
    v=memo.get(l)
    if v is not None: return v
    if l==0: v=len('false') if denot else len('.ff')
    elif l==1: v=len('true') if denot else len('(.neg .ff)')
    elif l in pins:
        v=len(f'(F.denote i {l})') if denot else len(f'(.arg {pins.index(l)})')
    elif l^1 in pins:
        j=pins.index(l^1)
        v=len(f'(!F.denote i {l^1})') if denot else len(f'(.invArg {j})')
    elif l&1:
        v=len('(!')+_ast_len(N,G,pins,l^1,memo,denot)+1 if denot else \
          len('(.neg ')+_ast_len(N,G,pins,l^1,memo,denot)+1
    else:
        a,b=_ast_gate(N,G,l,pins)
        kid=_ast_len(N,G,pins,a,memo,denot)+_ast_len(N,G,pins,b,memo,denot)
        # ``(f && h)`` / ``(.and x y)``
        v=(kid+len('( && )') if denot else kid+len('(.and  )'))
    memo[l]=v
    return v

def _shared_ast(N,G,pins,l,denot):
    """A ``let``-shared encoding of the ``Expr``/denotation cone at ``l``.

    Every even gate literal gets one ``let`` binding (children first) that names
    its node; terminal literals inline their direct ``Expr``/denotation. The
    resulting term is linear in the number of distinct gate nodes, so a heavily
    reconvergent (but small) cone no longer unfolds into an exponential tree.
    """
    bindings=[]; memo={}
    ty='Bool' if denot else 'Expr'
    def ref(x):
        if x in memo: return memo[x]
        if x==0: memo[x]='false' if denot else '.ff'; return memo[x]
        if x==1: memo[x]='true' if denot else '(.neg .ff)'; return memo[x]
        if x in pins:
            memo[x]=f'(F.denote i {x})' if denot else f'(.arg {pins.index(x)})'
            return memo[x]
        if x^1 in pins:
            memo[x]=f'(!F.denote i {x^1})' if denot else f'(.invArg {pins.index(x^1)})'
            return memo[x]
        if x&1:
            memo[x]=f'(!{ref(x^1)})' if denot else f'(.neg {ref(x^1)})'
            return memo[x]
        a,b=_ast_gate(N,G,x,pins)
        ca,cb=ref(a),ref(b)
        name=('b%d' if denot else 'e%d')%x
        bindings.append((name,ca,cb))
        memo[x]=name
        return name
    root=ref(l)
    if not bindings: return root
    if denot:
        body=''.join(f'let {n} : {ty} := ({a} && {b}); ' for n,a,b in bindings)
    else:
        body=''.join(f'let {n} : {ty} := (.and {a} {b}); ' for n,a,b in bindings)
    return f'({body}{root})'

def ast(N,G,pins,l,budget=None,_memo=None):
    # Memoize the *unbudgeted* case (identical results, same emitted text) so a
    # shared DAG is not recomputed, while keeping the budget decrement semantics
    # of the budgeted callers (their byte-exact output is unchanged). A cone whose
    # *projected* tree exceeds ``AST_CHAR_CAP`` is emitted with a shared ``let``
    # DAG (linear term) instead of an exponential tree.
    if budget is None and _memo is None:
        _memo={}
        if _ast_len(N,G,pins,l,{},False)>AST_CHAR_CAP:
            return _shared_ast(N,G,pins,l,False),_shared_ast(N,G,pins,l,True)
    if budget is not None:
        budget[0]-=1
        if budget[0]<0:
            raise ValueError('Local expression exceeds the expansion budget')
    if l==0:return '.ff','false'
    if l==1:return '(.neg .ff)','true'
    if l in pins:return f'(.arg {pins.index(l)})',f'(F.denote i {l})'
    if l^1 in pins:
        j=pins.index(l^1)
        return f'(.invArg {j})',f'(!F.denote i {l^1})'
    if l&1:
        e,b=ast(N,G,pins,l^1,budget,_memo)
        return f'(.neg {e})',f'(!{b})'
    if _memo is not None and l in _memo:
        return _memo[l]
    a,b=G[l//2-N-1] if l//2>N else (None,None)
    if a is None:
        raise ValueError(f'Incomplete local cut at {l} and pins {pins}')
    x,f=ast(N,G,pins,a,budget,_memo)
    y,h=ast(N,G,pins,b,budget,_memo)
    r=(f'(.and {x} {y})',f'({f} && {h})')
    if len(r[0])>AST_CHAR_CAP:
        raise ValueError(f'Local expression at {l} exceeds the {AST_CHAR_CAP}-char size cap')
    if _memo is not None:
        _memo[l]=r
    return r
def mkAnd(p,q):return f'(.and {p} {q})'
def mkNot(p):return f'(.neg {p})'
def mkOr(p,q):return mkNot(mkAnd(mkNot(p),mkNot(q)))
def mkXor(x,y):return mkOr(mkAnd(x,mkNot(y)),mkAnd(mkNot(x),y))
def chip(l):return f'(F.denote i {l})'

def _wordS_aInput(recoder_op, na, recoder):
    """The ``FreshWord.wordS_aInput`` geometry lemma for a signed recoder.

    The Booth/``simple`` recoder word at the full row width ``N`` (``N ≥ na``)
    reduces to the ``na``-bit signed operand ``S_na``: the shared
    ``BoothArithmetic.wordS_extend`` strips the MSB extension, then the word
    folds back to ``wordOf`` over the logical ``recoderLits``. Two proof paths
    share one statement: a contiguous recoder needs the concrete ``pi`` primary
    inputs, a fixed/sparse one reads ``recoderLits`` directly.
    """
    lits=[recoder_op.pu_literal(k) for k in range(na)]
    if operand_is_contiguous(recoder_op):
        lits_lit=[l for l in lits if l>1]
        hlines='\n'.join(f'    have h{k} := pi i {l} (by decide) (by decide) (by decide)'
                         for k,l in enumerate(lits) if l>1)
        hnames=','.join(f'h{k}' for k,l in enumerate(lits) if l>1)
        signlit=lits[-1]
        return f'''
theorem wordS_aInput (i : Nat → Bool) (N : Nat) (hN : {na} ≤ N) :
    wordS (aInput i) N =
      (wordOf i recoderLits : Int) - (2:Int)^{na} *
        bi (F.denote i (recoderLits.getD ({na}-1) 0)) := by
  have hword : word (aInput i) {na} = Int.ofNat (inputNat i {recoder} {na}) := by
    unfold word
    change (∑ k ∈ Finset.range {na}, bval (aInput i) k * (2:Int)^k) =
      ((∑ k ∈ Finset.range {na}, bitN (i (2*({recoder}+k+1))) * 2^k : Nat) : Int)
    push_cast
    apply Finset.sum_congr rfl
    intro k hk
    have h : k < {na} := Finset.mem_range.mp hk
    simp only [bval,aInput,if_pos h,bitN,zero_add]
    cases i (2*({recoder}+k+1)) <;> simp
  have hrec : wh F i recoderLits = Int.ofNat (inputNat i {recoder} {na}) := by
{hlines}
    simp only [wh,recoderLits,List.map_cons,List.map_nil,val,Aig.denote_zero,{hnames}]
    simp only [inputNat,Finset.sum_range_succ,Finset.sum_range_zero,Int.natCast_add,Int.natCast_mul,Int.natCast_pow]
    norm_num [show bi false = 0 by decide] <;> ring
  have hsign : bval (aInput i) ({na}-1) = bi (F.denote i (recoderLits.getD ({na}-1) 0)) := by
    have hS : F.denote i {signlit} = i {signlit} := pi i {signlit} (by decide) (by decide) (by decide)
    have ha : aInput i ({na}-1) = i {signlit} := by norm_num [aInput]
    have hd : recoderLits.getD ({na}-1) 0 = {signlit} := by decide
    simp only [bval, hd, hS, ha, bi]
    cases i {signlit} <;> rfl
  rw [wordS_extend (aInput i) {na} N (by decide) hN (by
    intro k hk
    simp only [aInput]
    rw [if_neg (by omega), if_pos (by norm_num)])]
  unfold wordS
  rw [hword, hsign]
  have hw : (wordOf i recoderLits : Int) = Int.ofNat (inputNat i {recoder} {na}) := by
    have h := wordOf_wh i recoderLits
    simp only [Int.ofNat_eq_natCast] at h
    rw [hrec] at h
    exact h
  rw [hw]
'''
    return f'''
theorem wordS_aInput (i : Nat → Bool) (N : Nat) (hN : {na} ≤ N) :
    wordS (aInput i) N =
      (wordOf i recoderLits : Int) - (2:Int)^{na} *
        bi (F.denote i (recoderLits.getD ({na}-1) 0)) := by
  rw [wordS_extend (aInput i) {na} N (by decide) hN (by
    intro k hk
    simp only [aInput, if_neg (Nat.not_lt.mpr hk), if_pos (by omega)]
    norm_num)]
  have hword : word (aInput i) {na} =
      word (fun k => F.denote i (recoderLits.getD k 0)) {na} := by
    unfold word
    apply Finset.sum_congr rfl
    intro k hk
    have hk' : k < {na} := Finset.mem_range.mp hk
    simp only [bval, aInput, if_pos hk']
  have hsign : bval (aInput i) ({na}-1) =
      bi (F.denote i (recoderLits.getD ({na}-1) 0)) := by
    have hlt : {na}-1 < {na} := by omega
    simp only [bval, aInput, if_pos hlt, bi, bitN]
    cases h : F.denote i (recoderLits.getD ({na}-1) 0) <;> rfl
  unfold wordS
  rw [hword, hsign]
  rw [show {na} = recoderLits.length by decide, wordFun_wordOf]
  simp only [Int.ofNat_eq_natCast]
'''


def _word_aInput(recoder_op, na, recoder):
    """The ``FreshWord.word_aInput`` geometry lemma for an *unsigned* recoder.

    The unsigned counterpart of ``wordS_aInput``: the padded Booth/``simple``
    recoder word (width ``N ≥ na``) folds back to ``wh F i recoderLits`` via the
    shared ``BoothArithmetic.word_extend``. Needed only when a signed result has
    an unsigned recoder operand (for example a signed addend C over unsigned A/B).
    """
    lits=[recoder_op.pu_literal(k) for k in range(na)]
    if operand_is_contiguous(recoder_op):
        hlines='\n'.join(f'    have h{k} := pi i {l} (by decide) (by decide) (by decide)'
                         for k,l in enumerate(lits) if l>1)
        hnames=','.join(f'h{k}' for k,l in enumerate(lits) if l>1)
        return f'''
theorem word_aInput (i : Nat → Bool) (N : Nat) (hN : {na} ≤ N) :
    word (aInput i) N = wh F i recoderLits := by
  rw [word_extend (aInput i) {na} N hN (by
    intro k hk
    simp only [aInput, if_neg (Nat.not_lt.mpr hk)])]
  have hword : word (aInput i) {na} = Int.ofNat (inputNat i {recoder} {na}) := by
    unfold word
    change (∑ k ∈ Finset.range {na}, bval (aInput i) k * (2:Int)^k) =
      ((∑ k ∈ Finset.range {na}, bitN (i (2*({recoder}+k+1))) * 2^k : Nat) : Int)
    push_cast
    apply Finset.sum_congr rfl
    intro k hk
    have h : k < {na} := Finset.mem_range.mp hk
    simp only [bval,aInput,if_pos h,bitN,zero_add]
    cases i (2*({recoder}+k+1)) <;> simp
  have hrec : wh F i recoderLits = Int.ofNat (inputNat i {recoder} {na}) := by
{hlines}
    simp only [wh,recoderLits,List.map_cons,List.map_nil,val,Aig.denote_zero,{hnames}]
    simp only [inputNat,Finset.sum_range_succ,Finset.sum_range_zero,Int.natCast_add,Int.natCast_mul,Int.natCast_pow]
    norm_num [show bi false = 0 by decide] <;> ring
  rw [hword, ← hrec]
'''
    return f'''
theorem word_aInput (i : Nat → Bool) (N : Nat) (hN : {na} ≤ N) :
    word (aInput i) N = wh F i recoderLits := by
  rw [word_extend (aInput i) {na} N hN (by
    intro k hk
    have hd : recoderLits.getD k 0 = 0 := by
      rw [List.getD_eq_getElem?_getD, List.getElem?_eq_none (by
        rw [show recoderLits.length = {na} by decide]; exact hk)]
      rfl
    simp only [aInput, hd, Aig.denote_zero])]
  change word (fun k => F.denote i (recoderLits.getD k 0)) {na} = wh F i recoderLits
  rw [show {na} = recoderLits.length by decide, wordFun_wordOf]
  exact wordOf_wh i recoderLits
'''

PRE='''open scoped BigOperators
open PacSat AffinityEngine.FreeCutTruth AffinityEngine.Original AffinityEngine.WeightedTraceGeneric
open AffinityEngine.CarryArithmetic AffinityEngine.BoothArithmetic
open AffinityEngine.FreshBoothBase
set_option maxHeartbeats 0
set_option maxRecDepth 40000
set_option linter.unusedSimpArgs false
'''

def emit_words(n,G,b,recoder_op,data_op,folder,base_module,base_field,model,prefix='',signed_spec=False):
    na,nb=recoder_op.width,data_op.width
    bm=mp.module_name(base_module,prefix)
    fw=mp.namespace('FreshWord',prefix)
    recoder=recoder_op.bits[0].index;data=data_op.bits[0].index
    signed_any=recoder_op.signed or data_op.signed
    W=row_width(model,nb)
    w1=[data_op.pu_literal(k) if k<nb else 0 for k in range(W)]
    w2=[0]+w1[:-1]
    w4=[0,0]+w1[:-2] if model=='radix8' else [0]*W
    w3=[];actual=[(k,l) for ws in [w1,w2] for k,l in enumerate(ws) if l]
    S=actual[:]
    carry=0;rows=[]
    for k,(x,y) in enumerate(zip(w1,w2) if model=='radix8' else ()):
        s,c=b.full_adder(x,y,carry)
        pins=[x,y,carry]
        for z in pins:
            if z:actual.remove((k,z))
        actual[0:0]=[(k,s),(k+1,c)]
        rows.append(f'⟨{array(pins)}, {s}, {c}, {ast(n,G,pins,s)[0]}, {ast(n,G,pins,c)[0]}⟩')
        w3.append(s);carry=c
    assert carry==0 and len(b.gates)==len(G)
    words=list(zip(w1,w2,w3 if model=='radix8' else [0]*W,w4))
    s=f'''import {bm}
import FreshBoothBase
import FiniteMux
import LinearBinding
'''+('import SignedArithmetic\n' if signed_any else '')+PRE+'''
open AffinityEngine.LinearBinding
open AffinityEngine.LinearTrace AffinityEngine.FiniteMux
namespace '''+fw+'''
abbrev F := AffinityEngine.'''+bm+'.'+base_field+'''
theorem inputCount : F.ninputs = '''+str(n)+''' := by native_decide

theorem pi (i : Nat → Bool) (l : Nat) (even : l%2=0) (nn : l≠0) (b : l≤'''+str(2*n)+''') :
  F.denote i l = i l := Aig.denote_input F i even nn (inputCount.symm ▸ b)

def inputNat (i : Nat → Bool) (off width : Nat) : Nat :=
  ∑ k ∈ Finset.range width, bitN (i (2*(off+k+1))) * 2^k

def wordOf (i : Nat → Bool) : List Nat → Nat
  | [] => 0
  | l :: ls => bitN (F.denote i l) + 2 * wordOf i ls

theorem wordOf_wh (i : Nat → Bool) (ls : List Nat) :
    Int.ofNat (wordOf i ls) = wh F i ls := by
  induction ls with
  | nil => simp [wordOf,wh,val]
  | cons l ls ih =>
    have ih' : (↑(wordOf i ls) : Int) = val (List.map (F.denote i) ls) := by
      rw [← Int.ofNat_eq_natCast]; exact ih
    simp only [wordOf,wh,List.map_cons,val,bi]
    simp only [Int.ofNat_eq_natCast, Nat.cast_add, Nat.cast_mul, Nat.cast_ofNat]
    rw [ih']

theorem wordFun_wordOf (i : Nat → Bool) (ls : List Nat) :
    word (fun k => F.denote i (ls.getD k 0)) ls.length = Int.ofNat (wordOf i ls) := by
  induction ls with
  | nil => simp [word,wordOf]
  | cons l ls ih =>
    unfold word
    rw [List.length_cons, Finset.sum_range_succ']
    have htail : (∑ k ∈ Finset.range ls.length,
        bval (fun k => F.denote i ((l::ls).getD k 0)) (k+1) * (2:Int)^(k+1))
      = 2 * Int.ofNat (wordOf i ls) := by
      have hcongr : (∑ k ∈ Finset.range ls.length,
            bval (fun k => F.denote i ((l::ls).getD k 0)) (k+1) * (2:Int)^(k+1))
          = (∑ k ∈ Finset.range ls.length,
            (bval (fun k => F.denote i (ls.getD k 0)) k * (2:Int)^k) * 2) := by
        apply Finset.sum_congr rfl
        intro k hk
        simp only [bval, List.getD_cons_succ]
        rw [pow_succ]
        ring
      rw [hcongr, ← Finset.sum_mul]
      rw [show (∑ k ∈ Finset.range ls.length, bval (fun k => F.denote i (ls.getD k 0)) k * (2:Int)^k)
            = word (fun k => F.denote i (ls.getD k 0)) ls.length by rfl]
      rw [ih]
      ring
    rw [htail]
    have e0 : bval (fun k => F.denote i ((l::ls).getD k 0)) 0 * (2:Int)^0 = bi (F.denote i l) := by
      simp only [List.getD_cons_zero, pow_zero, mul_one, bval, bi]
      cases F.denote i l <;> rfl
    rw [e0]
    rw [show Int.ofNat (wordOf i (l::ls)) = Int.ofNat (bitN (F.denote i l) + 2 * wordOf i ls) by rfl]
    simp only [Int.ofNat_eq_natCast, Nat.cast_add, Nat.cast_mul, Nat.cast_ofNat]
    cases F.denote i l <;> simp [bitN,bi] <;> ring
'''
    for j,w in enumerate((w1,w2,w3,w4),1): s+=f'def w{j} : List Nat := {w}\n'
    if model=='radix8':
        s+=f'def rows : List Row := [\n  '+',\n  '.join(rows)+f'\n]\ndef moves : List WeightedTraceGeneric.Move := {[(k,k) for k in range(W)]}\n'
        s+=f'def initial : List Term := {S}\ndef final : List Term := {actual}\n'
        s+='''
private theorem rowsCheck : rows.all (Row.check F) = true := by native_decide
private theorem replayCheck : replay rows moves initial = some final := by native_decide
private theorem triple (i : Nat → Bool) : total F i initial = total F i final :=
  replaySound F rows (fun r hr => List.all_eq_true.mp rowsCheck r hr) i moves initial final replayCheck
'''

    if operand_is_contiguous(recoder_op):
        if recoder_op.signed or signed_spec:
            # A signed result always exposes the same logical ``recoderLits`` list
            # as a fixed/sparse one (the always-emitted public interface consumed
            # by ``wordS_aInput``/``word_aInput`` and line B); a contiguous recoder
            # ``aInput`` keeps the primary-input read.
            s+=f'''
def recoderLits : List Nat := {[recoder_op.pu_literal(k) for k in range(na)]}
'''
        if recoder_op.signed:
            s+=f'''
def aInput (i : Nat → Bool) (k : Nat) : Bool :=
    if k < {na} then i (2*({recoder}+k+1)) else i (2*({recoder}+{na}))
'''
        else:
            s+=f'''
def aInput (i : Nat → Bool) (k : Nat) : Bool :=
    if k < {na} then i (2*({recoder}+k+1)) else false
'''
    else:
        # The explicit recoder bit list keeps exactly ``na`` entries (the logical
        # operand). The Booth ``aInput`` reads false above the operand through
        # ``getD``, and the emitter pads the *word* when relating it to the Booth
        # row width rather than equating ``stride*n`` with a raw list length.
        s+=f'''
def recoderLits : List Nat := {[recoder_op.pu_literal(k) for k in range(na)]}
'''
        if recoder_op.signed:
            s+=f'''def aInput (i : Nat → Bool) (k : Nat) : Bool :=
    if k < {na} then F.denote i (recoderLits.getD k 0) else F.denote i (recoderLits.getD {na-1} 0)
'''
        else:
            s+=f'''def aInput (i : Nat → Bool) (k : Nat) : Bool := F.denote i (recoderLits.getD k 0)
'''
    if recoder_op.signed:
        s+=_wordS_aInput(recoder_op,na,recoder)
    elif signed_spec:
        s+=_word_aInput(recoder_op,na,recoder)
    if operand_is_contiguous(data_op):
        s+=f'''
theorem ySpec (i : Nat → Bool) : wh F i w1 = Int.ofNat ({lean_input_word(data,nb)}) := by
'''
        s+='\n'.join(f'  have h{k} := pi i {l} (by decide) (by decide) (by decide)' for k,l in enumerate(w1) if l)
        # Use local numeral expansions to prevent recursor reduction of AIG data.
        s+='\n  simp only [wh,w1,List.map_cons,List.map_nil,val,Aig.denote_zero,'+','.join(f'h{k}' for k,l in enumerate(w1) if l)+']\n'
        s+='  simp only [inputNat,Finset.sum_range_succ,Finset.sum_range_zero,Int.natCast_add,Int.natCast_mul,Int.natCast_pow]\n'
        s+='  norm_num [show bi false = 0 by decide] <;> ring\n'
    else:
        s+=f'''
theorem ySpec (i : Nat → Bool) : wh F i w1 = Int.ofNat (wordOf i w1) := (wordOf_wh i w1).symm
'''
    for j,k in {'radix8':[(2,1),(4,2)],'radix4':[(2,1)],'radix2':[(2,1)],'simple':[]}[model]:
        s+=f'''
theorem m{j} (i : Nat → Bool) : wh F i w{j} = {1<<k} * wh F i w1 := by
  have e := sameTotal F i (cols w{j} 0) (cols w1 {k}) (by native_decide)
  have c := congrArg Int.ofNat e
  rw [valTotal, valTotal] at c
  norm_num [wh] at c ⊢
  exact c
'''
    if model=='radix8':
        s+='''
theorem m3 (i : Nat → Bool) : wh F i w3 = 3 * wh F i w1 := by
  have u := sameTotal F i (cols w1 0 ++ cols w2 0) initial (by native_decide)
  have v := sameTotal F i final (cols w3 0) (by native_decide)
  have c := congrArg Int.ofNat (u.trans ((triple i).trans v))
  rw [totalAppend] at c
  change Int.ofNat (total F i (cols w1 0)) + Int.ofNat (total F i (cols w2 0)) =
    Int.ofNat (total F i (cols w3 0)) at c
  rw [valTotal,valTotal,valTotal] at c
  simp only [pow_zero,one_mul] at c
  change wh F i w1 + wh F i w2 = wh F i w3 at c
  rw [m2 i] at c
  omega
'''
    s+='def dataLits : List QuadLit := ['+', '.join('⟨'+', '.join(map(str,w))+'⟩'for w in words)+']'+chr(10)
    s+='def data (i : Nat → Bool) : List Quad := dataLits.map (QuadLit.read F i)'+chr(10)
    for j in range({'radix8':4,'radix4':2,'radix2':2,'simple':1}[model]):
        s+=f'''
theorem data{j+1} (i : Nat → Bool) : vw (data i) Quad.p{j} = wh F i w{j+1} := by
  simp only [vw,data,dataLits,QuadLit.read,wh,w{j+1},List.map_cons,List.map_nil]
'''
    if signed_any or signed_spec:
        rec_lits=[recoder_op.pu_literal(k) for k in range(na)]
        rec_quads='['+', '.join(f'⟨{l}, 0, 0, 0⟩' for l in rec_lits)+']'
        s+=f'''def wRec : List Nat := {rec_lits}
def dataRecLits : List QuadLit := {rec_quads}
def dataRec (i : Nat → Bool) : List Quad := dataRecLits.map (QuadLit.read F i)
theorem dataRec1 (i : Nat → Bool) : vw (dataRec i) Quad.p0 = wh F i wRec := by
  simp only [vw,dataRec,dataRecLits,QuadLit.read,wh,wRec,List.map_cons,List.map_nil]
'''
    s+=f'end {fw}\n'
    (folder/'FreshWord.lean').write_text(s)
    return words

def emit_row(j,n,G,recoder_op,words,out,row,math_sign,model,prefix=''):
    J=f'FreshRow{j}'
    W=len(words)
    if model=='simple':
        pins0=[recoder_op.pu_literal(j),0,0,0]
    else:
        p=control_pins(recoder_op,j,STRIDE[model])
        pins0=[p[0],p[1],0,p[1]] if model=='radix2' else p
    neg=row['sign']
    ref_sign=row.get('reference_sign',neg)
    extra_import=('import PartialProductModels\n' if model!='radix8' else
                  'import BoothMathSign\n' if math_sign else '')
    model_open='open AffinityEngine.PartialProductModels\n' if model!='radix8' else ''
    s=f'''import {mp.module_name('FreshWord',prefix)}
import {mp.module_name(f'FreshAlias{j}',prefix)}
import FiniteMux
import ListAlias
{extra_import}{PRE}
open {mp.namespace('FreshWord',prefix)} AffinityEngine.FiniteMux
{model_open}
namespace {mp.namespace(J,prefix)}
def ctlLit : QuadLit := ⟨{', '.join(map(str,pins0))}⟩
def control (i : Nat → Bool) : Quad := ctlLit.read F i
'''
    c=[x for x in pins0 if x>1]
    def local_receipt(d,r):
        keys=list(dict.fromkeys(l for l in [*pins0,*d] if l>1))
        e,_=ast(n,G,keys,r)
        def q(ls):
            return "⟨"+", ".join(ast(n,G,keys,l)[0] for l in ls)+"⟩"
        return f"⟨{array(keys)}, {r}, {e}, {q(pins0)}, {q(d)}⟩"
    receipts=[local_receipt(d,r) for d,r in zip(words,row['reference_bits'])]
    nl=chr(10)
    s+=nl+"private def localChecks : List Local := ["+nl+"  "+(","+nl+"  ").join(receipts)+nl+"]"+nl
    orig=row['reference_bits']
    aliases=dict(row['aliases'])
    rep=[aliases.get(l,l) for l in orig]
    s+=f'def allBits : List Nat := {orig}\ndef aliases : List Nat := {rep}\ndef sign : Nat := {neg}\n'
    nd=mp.namespace(f'FreshAlias{j}',prefix)
    phase='true' if math_sign else 'false'
    if model=='radix8':
        check='BoothMathSign.checkMathRow' if math_sign else 'checkRow'
        sound='BoothMathSign.mathRowSound' if math_sign else 'checkRowSound'
        mux_fn='BoothMathSign.muxMath' if math_sign else 'mux'
        pick='BoothMathSign.pickWordMath' if math_sign else 'pickWord'
        code, digit='code', 'digit'
    elif model=='radix4':
        mux_fn=f'(mux4 {phase})'
        check=f'BoothMathSign.checkRowWith {mux_fn}'
        sound=f'BoothMathSign.rowSoundWith {mux_fn}'
        pick=f'pickWord4 {phase}'
        code,digit='code4','digit4'
    elif model=='radix2':
        mux_fn=f'(mux4 {phase})'
        check=f'BoothMathSign.checkRowWith {mux_fn}'
        sound=f'BoothMathSign.rowSoundWith {mux_fn}'
        pick=f'pickWord4 {phase}'
        code,digit='code4','digit2'
    else:
        mux_fn='muxSimple'
        check=f'BoothMathSign.checkRowWith {mux_fn}'
        sound=f'BoothMathSign.rowSoundWith {mux_fn}'
        pick='pickWordSimple'
        code,digit='codeSimple','bval'
    s+=f'''
private theorem aliasChecks : AffinityEngine.ListAlias.checkList {nd}.pairs allBits aliases = true := by native_decide

theorem aliasVal (i : Nat → Bool) : wh F i aliases = wh F i allBits := by
  have h := AffinityEngine.ListAlias.equals F i {nd}.pairs allBits aliases ({nd}.exact i) aliasChecks
  exact congrArg val h.symm

private theorem localOK : {check} F ctlLit dataLits allBits localChecks = true := by native_decide

theorem bitsVal (i : Nat → Bool) : wh F i allBits = vw (data i) ({mux_fn} (control i)) :=
  congrArg val ({sound} F i ctlLit dataLits allBits localChecks localOK)
'''
    if model=='simple':
        assert neg==ref_sign==0
    elif math_sign:
        sign_cert=local_receipt([0,0,0,0],ref_sign)
        neg_fn='BoothMathSign.sign' if model=='radix8' else '(negative4 true)'
        sign_sound=('BoothMathSign.signSound' if model=='radix8' else
                    'BoothMathSign.signSoundWith (mux4 true) (negative4 true) (zero4 true)')
        s+=f'''
private def signCheck : Local := {sign_cert}

theorem signEq (i : Nat → Bool) : {neg_fn} (control i) = F.denote i sign := by
  have H := {sign_sound} F i ctlLit {ref_sign} signCheck (by native_decide)
  exact H.trans (AffinityEngine.ListAlias.slotEq F i {nd}.pairs {ref_sign} sign
    ({nd}.exact i) (by native_decide))
'''
    else:
        assert neg==ref_sign==pins0[-1]
        s+='\ntheorem signEq (i : Nat → Bool) : (control i).p3 = F.denote i sign := rfl\n'
    if model=='simple':
        s+=f'''
theorem valSigned (i : Nat → Bool) :
  wh F i aliases + bi (F.denote i sign) - {1<<W} * bi (F.denote i sign) =
  {code} (control i) * wh F i w1 := by
  simp only [sign,Aig.denote_zero,show bi false = 0 by decide,add_zero,mul_zero,sub_zero]
  rw [aliasVal i,bitsVal i,pickWordSimple,data1 i]
'''
    else:
        tail_args=' ((data3 i).trans (m3 i)) ((data4 i).trans (m4 i))' if model=='radix8' else ''
        neg_def='' if math_sign or model=='radix8' else '  change _ + bi (control i).p3 - _ = _ at H\n'
        s+=f'''
theorem valSigned (i : Nat → Bool) :
  wh F i aliases + bi (F.denote i sign) - {1<<W} * bi (F.denote i sign) =
  {code} (control i) * wh F i w1 := by
  have H := {pick} (control i) (data i) (wh F i w1)
    ((data1 i).trans rfl) ((data2 i).trans (m2 i)){tail_args}
  have L : (data i).length = {W} := by unfold data; rw [List.length_map]; decide
{neg_def}  rw [L,signEq i] at H
  change vw (data i) ({mux_fn} (control i)) + bi (F.denote i sign) -
    {1<<W} * bi (F.denote i sign) = _ at H
  have K := (aliasVal i).trans (bitsVal i)
  exact (congrArg (fun x => x + bi (F.denote i sign) - {1<<W} * bi (F.denote i sign)) K).trans H

'''
    s+=f'\ntheorem digitEq (i : Nat → Bool) : {code} (control i) = {digit} (aInput i) {j} := by\n'
    for l in c:
        s+=f'  have b{l} := pi i {l} (by decide) (by decide) (by decide)\n'
    names=['control','ctlLit','QuadLit.read',code,digit,'aInput','bval','bitN','Aig.denote_zero','Aig.denote_one']+[f'b{l}'for l in c]
    if not operand_is_contiguous(recoder_op):
        names.append('recoderLits')
    if model=='radix4':
        names.append('overlap4')
    elif model=='radix2':
        names += ['overlap2','block2']
    elif model=='radix8':
        names.append('overlap')
    s+=f'  norm_num [{",".join(names)}]\n'
    s+=f'end {mp.namespace(J,prefix)}\n'
    (out/f'{J}.lean').write_text(s)

def emit_corr_row(j,n,G,out,prefix,mag_quads,mag_lits,mag_data,mag_word,mag_lemma,mag_len,row,digit_target=None,recoder_contiguous=True):
    """FreshRow module for a signed ``simple`` sign-correction row.

    The row bit is ``σ ∧ ¬m_k``: a ``muxNeg`` gate over the operand sign ``σ``
    and the magnitude word, proven by the shared ``checkRowWith``/``rowSoundWith``
    machine and the ``SignedArithmetic.pickWordNeg`` algebra. When the recoder is
    a non-contiguous (fixed/sparse) layout the ``digitEq`` proof unfolds the
    explicit ``recoderLits`` list instead of relying on a contiguous slice.
    """
    J=f'FreshRow{j}'
    ns=mp.namespace(J,prefix)
    fw=mp.namespace('FreshWord',prefix)
    nd=mp.namespace(f'FreshAlias{j}',prefix)
    sigma=row['sign']
    pins0=[sigma,0,0,0]
    def local_receipt(d,r):
        keys=list(dict.fromkeys(l for l in [*pins0,*d] if l>1))
        e,_=ast(n,G,keys,r)
        def q(ls):
            return "⟨"+", ".join(ast(n,G,keys,l)[0] for l in ls)+"⟩"
        return f"⟨{array(keys)}, {r}, {e}, {q(pins0)}, {q(d)}⟩"
    receipts=[local_receipt(d,r) for d,r in zip(mag_quads,row['reference_bits'])]
    nl=chr(10)
    orig=row['reference_bits']
    aliases=dict(row['aliases'])
    rep=[aliases.get(l,l) for l in orig]
    digit_block=''
    if digit_target is not None:
        # The recoder sign literal may be a constant (fixed layout), so the
        # ``pi`` lemma is only emitted for a real primary input; constants reduce
        # through Aig.denote_zero/one.
        biblemma=(f'  have b{sigma} := pi i {sigma} (by decide) (by decide) (by decide)\n' if sigma>1 else '')
        bnames=(f',b{sigma}' if sigma>1 else '')
        if not recoder_contiguous:
            bnames+=',recoderLits'
        digit_block=f'''
theorem digitEq (i : Nat → Bool) : SignedArithmetic.codeNeg (control i) = {digit_target} := by
{biblemma}  norm_num [control,ctlLit,QuadLit.read,SignedArithmetic.codeNeg,bi,bval,aInput,bitN,Aig.denote_zero,Aig.denote_one{bnames}]
'''
    s=f'''import {mp.module_name('FreshWord',prefix)}
import {mp.module_name(f'FreshAlias{j}',prefix)}
import FiniteMux
import ListAlias
import BoothMathSign
import SignedArithmetic
{PRE}
open {fw} AffinityEngine.FiniteMux AffinityEngine.SignedArithmetic
namespace {ns}
def ctlLit : QuadLit := ⟨{', '.join(map(str,pins0))}⟩
def control (i : Nat → Bool) : Quad := ctlLit.read F i
private def localChecks : List Local := [{nl}  {(","+nl+"  ").join(receipts)}{nl}]
def allBits : List Nat := {orig}
def aliases : List Nat := {rep}
def sign : Nat := {sigma}

private theorem aliasChecks : AffinityEngine.ListAlias.checkList {nd}.pairs allBits aliases = true := by native_decide

theorem aliasVal (i : Nat → Bool) : wh F i aliases = wh F i allBits := by
  have h := AffinityEngine.ListAlias.equals F i {nd}.pairs allBits aliases ({nd}.exact i) aliasChecks
  exact congrArg val h.symm

private theorem localOK : BoothMathSign.checkRowWith SignedArithmetic.muxNeg F ctlLit {mag_lits} allBits localChecks = true := by native_decide

theorem bitsVal (i : Nat → Bool) : wh F i allBits = vw ({mag_data} i) (SignedArithmetic.muxNeg (control i)) :=
  congrArg val (BoothMathSign.rowSoundWith SignedArithmetic.muxNeg F i ctlLit {mag_lits} allBits localChecks localOK)

theorem valSigned (i : Nat → Bool) :
  wh F i aliases + bi (F.denote i sign) - {1<<mag_len} * bi (F.denote i sign) =
  SignedArithmetic.codeNeg (control i) * wh F i {mag_word} := by
  rw [aliasVal i, bitsVal i]
  have H := SignedArithmetic.pickWordNeg (control i) ({mag_data} i)
  have L : ({mag_data} i).length = {mag_len} := by unfold {mag_data}; rw [List.length_map]; decide
  rw [L, {mag_data}1 i] at H
  simp only [sign, control, ctlLit, QuadLit.read] at H ⊢
  exact H
{digit_block}end {ns}
'''
    (out/f'{J}.lean').write_text(s)

def emit_cross_row(j,n,G,out,prefix,spec,swap_operands,row,na,nb):
    """FreshRow module for the positive single-bit cross row ``q = s_a ∧ s_b``.

    The AND semantics of the cross gate is bound by a row-local truth check
    (``rowSoundWith``/``muxCross``), never by a Python boolean, so
    ``emit_math_join`` may rewrite the row value to the canonical
    ``2^(na+nb) * bi s_a * bi s_b``.
    """
    J=f'FreshRow{j}'
    ns=mp.namespace(J,prefix)
    fw=mp.namespace('FreshWord',prefix)
    nd=mp.namespace(f'FreshAlias{j}',prefix)
    recoder,data=operand_roles(spec,swap_operands)
    sa=recoder.pu_literal(recoder.width-1)
    sb=data.pu_literal(data.width-1)
    pins0=[sa,sb,0,0]
    qth=row['reference_bits'][0]
    def local_receipt(d,r):
        keys=list(dict.fromkeys(l for l in [*pins0,*d] if l>1))
        e,_=ast(n,G,keys,r)
        def q(ls):
            return "⟨"+", ".join(ast(n,G,keys,l)[0] for l in ls)+"⟩"
        return f"⟨{array(keys)}, {r}, {e}, {q(pins0)}, {q(d)}⟩"
    cert=local_receipt([0,0,0,0],qth)
    aliases=dict(row['aliases'])
    orig=row['reference_bits']
    rep=[aliases.get(l,l) for l in orig]
    nl=chr(10)
    s=f'''import {mp.module_name('FreshWord',prefix)}
import {mp.module_name(f'FreshAlias{j}',prefix)}
import FiniteMux
import ListAlias
import BoothMathSign
import SignedArithmetic
{PRE}
open {fw} AffinityEngine.FiniteMux AffinityEngine.SignedArithmetic
namespace {ns}
def ctlLit : QuadLit := ⟨{sa}, {sb}, 0, 0⟩
def control (i : Nat → Bool) : Quad := ctlLit.read F i
def zeroBits : List QuadLit := [⟨0, 0, 0, 0⟩]
def allBits : List Nat := {orig}
def aliases : List Nat := {rep}
def sign : Nat := 0

private def localChecks : List Local := [{nl}  {cert}{nl}]

private theorem aliasChecks : AffinityEngine.ListAlias.checkList {nd}.pairs allBits aliases = true := by native_decide

theorem aliasVal (i : Nat → Bool) : wh F i aliases = wh F i allBits := by
  have h := AffinityEngine.ListAlias.equals F i {nd}.pairs allBits aliases ({nd}.exact i) aliasChecks
  exact congrArg val h.symm

private theorem crossLocalOK : BoothMathSign.checkRowWith SignedArithmetic.muxCross F ctlLit zeroBits allBits localChecks = true := by native_decide

theorem bitsAnd (i : Nat → Bool) : wh F i allBits = vw (zeroBits.map (QuadLit.read F i)) (SignedArithmetic.muxCross (control i)) :=
  congrArg val (BoothMathSign.rowSoundWith SignedArithmetic.muxCross F i ctlLit zeroBits allBits localChecks crossLocalOK)

theorem valSigned (i : Nat → Bool) :
  wh F i aliases = bi (F.denote i {sa}) * bi (F.denote i {sb}) := by
  rw [aliasVal i, bitsAnd i]
  simp only [zeroBits, List.map_cons, List.map_nil, vw, val, control, ctlLit, QuadLit.read,
    SignedArithmetic.muxCross, mul_zero, add_zero]
  rw [SignedArithmetic.andBi]
end {ns}
'''
    (out/f'{J}.lean').write_text(s)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('prefix',type=Path);p.add_argument('rows',type=Path);p.add_argument('out',type=Path)
    p.add_argument('--input-spec',type=Path)
    p.add_argument('--a-width',type=int);p.add_argument('--b-width',type=int)
    p.add_argument('--c-width',type=int,default=0,help='addend width for R = A*B + C (default: 0)')
    p.add_argument('--base-module',default='CarryCut9Final')
    p.add_argument('--base-field',default='frontier')
    p.add_argument('--swap-operands',action='store_true')
    p.add_argument('--math-sign-rows',nargs='*',type=int,default=[])
    p.add_argument('--model',choices=MODELS,default='radix8')
    mp.add_argument(p)
    a=p.parse_args();P=mp.validated(p,a.module_prefix)
    n,G,_=read(a.prefix)
    if a.input_spec:
        spec=load_input_spec(a.input_spec).validate(pi_count=n)
    else:
        assert n==a.a_width+a.b_width+a.c_width
        spec=legacy_unsigned(a.a_width,a.b_width,0,0)
    b=gates_builder(n,G)
    recoder_op,data_op=operand_roles(spec,a.swap_operands)
    words=emit_words(n,G,b,recoder_op,data_op,a.out,a.base_module,a.base_field,a.model,P,
                     signed_spec=spec.any_signed())
    source=json.loads(a.rows.read_text())
    assert make_rows(b,spec,a.swap_operands,a.math_sign_rows,a.model)==[
        (x.get('reference_sign',x['sign']),x['reference_bits']) for x in source]
    assert len(b.gates)==len(G)
    kinds=row_kinds(a.model,spec,a.swap_operands)
    assert len(kinds)==len(source)
    rec_quads=[(recoder_op.pu_literal(k),0,0,0) for k in range(recoder_op.width)]
    for j,row in enumerate(source):
        kind=kinds[j]
        if kind=='corr_recoder':
            # simple recoder sign: flips the data word at shift na.
            emit_corr_row(j,n,G,a.out,P,words,'dataLits','data','w1','data1',data_op.width,row,
                          digit_target=f'- (bval (aInput i) {recoder_op.width-1})',
                          recoder_contiguous=operand_is_contiguous(recoder_op))
        elif kind=='corr_data':
            # signed data sign: flips the (zero-extended) recoder word at shift nb.
            emit_corr_row(j,n,G,a.out,P,rec_quads,'dataRecLits','dataRec','wRec','dataRec1',recoder_op.width,row)
        elif kind=='cross':
            emit_cross_row(j,n,G,a.out,P,spec,a.swap_operands,row,
                           recoder_op.width,data_op.width)
        else:
            emit_row(j,n,G,recoder_op,words,a.out,row,j in a.math_sign_rows,a.model,P)

if __name__=='__main__':
    main()
