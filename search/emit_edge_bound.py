#!/usr/bin/env python3
"""Emit a typed affine and comparator replay for a direct carry edge bound."""
import argparse,json
from pathlib import Path
from aigio import Builder,read
from carry_edges import linear
from emit_booth_math import array,ast,chip,_ast_gate
from emit_pack_replay import pack_replay
from peel_miter import table
import module_prefix as mp

def finite_threshold_body(n,g,pins,root,coefficients,offset,threshold,side):
    """Use a truth-table certificate only when pins can be treated independently."""
    # A cut with few leaves can still unfold a large shared AIG.
    try:
        body,_=ast(n,g,pins,root,budget=[512])
        actual=table(n,g,pins,root)
    except (AssertionError, ValueError):
        return None
    for assignment in range(1<<len(pins)):
        value=offset+sum(c*((assignment>>i)&1) for i,c in coefficients)
        expected=value<threshold if side=='lower' else value>=threshold
        if bool((actual>>assignment)&1)!=expected:
            return None
    return body

def fmt(t):
    return str([(0 if l==-1 else l,c) for l,c in t])
def term(l):
    return 'true' if l==1 else 'false' if l==0 else chip(l)
def val_term(l):
    return '1' if l in (-1,0) else f'bi {chip(l)}'
def prod_line(p):
    return ' + '.join(f'({c}:Int) * {val_term(l)}'for l,c in p) or '0'
def to_expr(n,G,ls,l):
    return ast(n,G,ls,l)

_AL='AffinityEngine.AffineCertificate.'
def _dag_render(r):
    tag=r[0]
    if tag in ('ff','tt'): return _AL+'DagRef.'+tag
    return f'{_AL}DagRef.{tag} {r[1]}'
def dag_cone(n,G,pins,l):
    """A topological ``Dag`` certificate for the cone at ``l`` over ``pins``.

    Mirrors the ``let``-shared traversal of ``emit_booth_math._shared_ast`` but
    emits an explicit node list plus a root reference, so the affine checker can
    evaluate every distinct gate once (memoized) instead of once per occurrence
    in the unfolded tree. Node ``k`` references only earlier nodes; ``_ast_gate``
    validates the local cut exactly as the tree path does.
    """
    nodes=[];memo={}
    def ref(x):
        r=memo.get(x)
        if r is not None: return r
        if x==0: r=('ff',)
        elif x==1: r=('tt',)
        elif x in pins: r=('pin',pins.index(x))
        elif x^1 in pins: r=('npin',pins.index(x^1))
        elif x&1:
            y=ref(x^1)
            r={'node':('neg',y[1]),'pin':('npin',y[1]),'npin':('pin',y[1]),
               'ff':('tt',),'tt':('ff',)}[y[0]]
        else:
            a,b=_ast_gate(n,G,x,pins)
            la,lb=ref(a),ref(b)
            r=('node',len(nodes))
            nodes.append((x,la,lb))
        memo[x]=r
        return r
    root=ref(l)
    return [(lt,_dag_render(lr),_dag_render(rr)) for lt,lr,rr in nodes],_dag_render(root)

def resolve_rule_table(rule_files, initial, reduced, rewrites, scale=1):
    """Resolve positional rule IDs by a complete integer trace replay.

    Prefix search and legacy tail search enumerated the same two source
    banks in opposite orders. Accept a table only if it reproduces the
    entire claimed normal form; Lean checks the chosen rules independently.
    """
    banks=[[json.loads(x) for x in p.read_text().splitlines() if x.strip()] for p in rule_files]
    expected=linear((lit, scale * coeff) for lit, coeff in reduced)
    for order in (banks, list(reversed(banks))):
        table=[row for bank in order for row in bank]
        state=linear((lit, scale * coeff) for lit, coeff in initial)
        for j,coefficient in rewrites:
            if not 0<=j<len(table):
                break
            for l,c in linear(table[j]['row']).items():
                value=state.get(l,0)+coefficient*c
                if value: state[l]=value
                else: state.pop(l,None)
        else:
            if state==expected:
                return table
    raise ValueError('No rule-bank order reproduces the receipt’s reduced linear row')

def generate(folder,rule_files,cnfmod,out,bind_only=False,base_aig=None,prefix=''):
    r=json.loads((folder/'receipt.json').read_text())
    r['rewrites']=r.get('rewrites',r.get('rewrite',[]))
    scale=r.get('rewrite_scale',1)
    if type(scale) is not int or scale<=0:
        raise ValueError('Expected a positive integer rewrite scale')
    rule_table=resolve_rule_table(rule_files,r['initial'],r['reduced'],r['rewrites'],scale)
    reflected=(r.get('status')=='arithmetic_screen_checked')
    if reflected:
        X={};Z={};T=0;root=0;queryRoot=0
        side=r['side'];target=r['threshold'];assumption=1
        graph_field='F'
        if base_aig is None:
            raise ValueError('arithmetic-only bound requires the rebuilt AIG')
        n,G,po=read(base_aig)
    else:
        X=r.get('query',r.get('comparison')); Z=X['pack']; root=X['root']; T=X['threshold']
        side=X['side'];target=T+X['offset']; assumption=r.get('assumption',1); queryRoot=r.get('root',root)
        if r.get('unit_substitution'):raise ValueError('reflect guarded unit substitutions before typing')
        Gfile=folder/'graph.hex'
        g=folder/'edge-rebuild.aig'
        g.write_bytes(bytes.fromhex(Gfile.read_text()))
        n,G,po=read(g); assert bind_only or po==[queryRoot]
        graph_field='graph'
    header=f'(i : Nat → Bool) (guard : F.denote i {assumption} = true)' if assumption!=1 else '(i : Nat → Bool)'
    name=out.stem
    ns=mp.namespace(name,prefix)
    cm=mp.module_name(cnfmod,prefix)
    b=Builder(n);b.gates=G[:];b.canon={p:2*(n+i+1) for i,p in enumerate(G)}
    s=f'''import {cm}
import SearchArithmetic
import FreshBoothBase
import LinearBinding
import FiniteThreshold
import AffineCertificate
import PairCheck
open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric
open AffinityEngine.LinearTrace AffinityEngine.LinearBinding
open AffinityEngine.FreshBoothBase AffinityEngine.SearchArithmetic
namespace {ns}
set_option maxHeartbeats 0
set_option maxRecDepth 50000
set_option linter.unusedSimpArgs false
abbrev F := AffinityEngine.{cm}.{graph_field}
private theorem vConst (i : Nat → Bool) : valuation F i 0 = 1 := rfl
private theorem vLit (i : Nat → Bool) (l : Nat) (h : l≠0) : valuation F i l = bi (F.denote i l) := if_neg h
private theorem addCast (x y : Nat) : Int.ofNat (x+y) = Int.ofNat x + Int.ofNat y := rfl
private theorem mulCast (x y : Nat) : Int.ofNat (x*y) = Int.ofNat x * Int.ofNat y := rfl

def initial : Linear := {fmt(r['initial'])}
def reduced : Linear := {fmt(r['reduced'])}
'''
    pending=[]
    def cert(pins,e,l):
        k=len(pending)
        pending.append(f"⟨{array(pins)}, {e}, {l}⟩")
        return f"(verifyAt {k} (by decide))"
    def write_source():
        decls=""
        if pending:
            nl=chr(10)
            decls=('private def verifyBank : List (Array Nat × Expr × Nat) := ['+nl+"  "+(","+nl+"  ").join(pending)+nl+"]"+nl
                +"private theorem verifyBankOK : verifyBank.all (fun t => verify F t.1 t.2.2 t.2.1) = true := by native_decide"+nl
                +"private theorem verifyAt (k : Nat) (h : k < verifyBank.length) :"+
                    nl+"  verify F verifyBank[k].1 verifyBank[k].2.2 verifyBank[k].2.1 = true :="+
                    nl+"  List.all_eq_true.mp verifyBankOK _ (List.getElem_mem h)"+nl)
        a=s.index('def initial : Linear')
        out.write_text(s[:a]+decls+s[a:])
    if bind_only or reflected:
        closure=""
    elif assumption==1:
        assert root==queryRoot
        closure=f"private theorem deny {header} : F.denote i {root} = false := AffinityEngine.{cm}.rootFalse i"
    else:
        assert b.land(assumption,root)==queryRoot and len(G)==len(b.gates)
        if root==0:
            closure=f"private theorem deny {header} : F.denote i 0 = false := Aig.denote_zero F i"
        elif root==queryRoot:
            closure=f"private theorem deny {header} : F.denote i {root} = false := AffinityEngine.{cm}.rootFalse i"
        else:
            closure=f"""
private theorem deny {header} : F.denote i {root} = false := by
  have A := AffinityEngine.PairCheck.andValue F {queryRoot} {assumption} {root} (by native_decide) i
  rw [AffinityEngine.{cm}.rootFalse i,guard] at A
  simpa using A.symm
"""
    s+=closure+chr(10)
    cargs='i guard' if assumption!=1 else 'i'
    row_ids=list(dict.fromkeys(j for j,_ in r['rewrites']))
    row_defs={}
    use_dag=False
    for row_id in row_ids:
        row=rule_table[row_id]
        pins=sorted({l&~1 for l in row['leaves'] if l>=2})
        ks=sorted(linear(row['row']).items())
        entries=[]
        for lit,c in ks:
            if lit==-1:
                entries.append((0,c,'.ff'))
            else:
                e=ast(n,G,pins,lit)[0]
                if e.startswith('(let '): use_dag=True
                entries.append((lit,c,e))
        row_defs[row_id]=(pins,entries)
    for row_id in row_ids:
        pins,entries=row_defs[row_id]
        if use_dag:
            terms=[]
            for lit,c,e in entries:
                if lit==0:
                    terms.append(f'⟨0, {c}, [], {_AL}DagRef.ff⟩')
                else:
                    dnodes,droot=dag_cone(n,G,pins,lit)
                    ntxt='['+', '.join(f'⟨{nl}, {lr}, {rr}⟩' for nl,lr,rr in dnodes)+']'
                    terms.append(f'⟨{lit}, {c}, {ntxt}, {droot}⟩')
            s+=f"def row{row_id} : {_AL}DagRel := ⟨{array(pins)}, ["+', '.join(terms)+"]⟩"+chr(10)
        else:
            terms=[f'⟨{lit}, {c}, {e}⟩' for lit,c,e in entries]
            s+=f"def row{row_id} : {_AL}Rel := ⟨{array(pins)}, ["+', '.join(terms)+"]⟩"+chr(10)
    moves='['+', '.join(f'({c},row{j})'for j,c in r['rewrites'])+']'
    rel=('DagRel','dagTraceSound') if use_dag else ('Rel','traceSound')
    s+=f"\ndef moves : List (Int × {_AL}{rel[0]}) := {moves}\n"
    s+="theorem reduce (i : Nat → Bool) : eval (valuation F i) initial = eval (valuation F i) reduced :=\n"
    if scale==1:
        s+=f"  {_AL}{rel[1]} F i initial reduced moves (by native_decide) (by native_decide)\n"
    else:
        s+=f"""  by
    have h := {_AL}{rel[1]} F i (scale {scale} initial)
      (scale {scale} reduced) moves (by native_decide) (by native_decide)
    simp only [evalScale] at h
    omega
"""
    if reflected:
        cmp=f"({target}:Int) ≤ eval (valuation F i) initial" if side=='lower' else f"eval (valuation F i) initial < ({target}:Int)"
        s+=f"""
theorem bound (i : Nat → Bool) : {cmp} := by
  rw [reduce i]
  have H := bounds F i reduced
  {"have P : ("+str(target)+":Int) ≤ low reduced := by native_decide" if side=="lower" else
    "have P : high reduced < ("+str(target)+":Int) := by native_decide"}
  omega
#print axioms bound
end {ns}
"""
        write_source()
        return
    ps=[l for l,c in r['reduced'] if l!=-1]
    if len(ps)<=10 and not bind_only:
        coef=[(ps.index(l),c)for l,c in r['reduced']if l!=-1]
        bias=dict(r['reduced']).get(-1,0)
        body=finite_threshold_body(n,G,ps,root,coef,bias,target,side)
        if body is not None:
            be='true' if side=='lower'else 'false'
            s+=f"""
def finite : AffinityEngine.FiniteThreshold.Cert :=
  ⟨{array(ps)}, {root}, {body}, {bias}, {coef}, {target}, {be}⟩

private theorem checker : AffinityEngine.FiniteThreshold.check F finite = true := by native_decide

theorem bound {header} :
    {f"({target}:Int) ≤ eval (valuation F i) initial" if side=='lower' else f"eval (valuation F i) initial < ({target}:Int)"} := by
  have S := AffinityEngine.FiniteThreshold.sound F i finite checker
  have H := equalAffine F i (AffinityEngine.FiniteThreshold.symbolic finite) reduced (by native_decide)
  rw [H] at S
  have Z := deny {cargs}
  change F.denote i {root} = AffinityEngine.FiniteThreshold.expectation {be} {target} (eval (valuation F i) reduced) at S
  rw [Z] at S
  rw [reduce i]
  have FF := of_decide_eq_false S.symm
  exact {"le_of_not_gt" if side=="lower" else "lt_of_not_ge"} FF
#print axioms bound
end {ns}
"""
            write_source()
            return
    s+=f'''
def packIn : List Term := {list(map(tuple,Z['initial']))}
def wordTerms : List Term := {list(enumerate(Z['bits']))}
'''
    s+=pack_replay(n,G,Z['seq'],'packIn','wordTerms','F','packReplay')
    s+=f'''
private theorem reducedVal (i : Nat → Bool) :
    eval (valuation F i) reduced = Int.ofNat (total F i wordTerms) + ({X['offset']} : Int) := by
  rw [← packReplay i, ← wpPack F i packIn {X['offset']} reduced]
  rfl
  native_decide
'''
    # Avoid rewriting a dependent proof argument with rw; directly apply checked reflector.
    s=s.replace('  rw [← packReplay i, ← wpPack F i packIn '+str(X['offset'])+' reduced]\n  rfl\n  native_decide',
                '  rw [← packReplay i]\n  exact wpPack F i packIn '+f'({X["offset"]}) reduced (by native_decide)')
    packed=linear([(l,1<<i) for i,l in enumerate(Z['bits'])])
    wpins=sorted(l for l in packed if l!=-1)
    if len(wpins)<=15:
        wcoeff=[(wpins.index(l),packed[l]) for l in wpins]
        wbias=packed.get(-1,0)
        wbody=finite_threshold_body(n,G,wpins,root,wcoeff,wbias,T,side)
        if wbody is not None:
            be='true' if side=='lower' else 'false'
            cmp=f"number < ({T}:Int)" if side=='lower' else f"({T}:Int) ≤ number"
            s+=f"""
def wordCertificate : AffinityEngine.FiniteThreshold.Cert :=
   ⟨{array(wpins)}, {root}, {wbody}, {wbias}, {wcoeff}, {T}, {be}⟩
private theorem wordCertificateOK : AffinityEngine.FiniteThreshold.check F wordCertificate = true := by native_decide

private theorem certValue (i : Nat → Bool) :
    eval (valuation F i) (AffinityEngine.FiniteThreshold.symbolic wordCertificate)
      = Int.ofNat (total F i wordTerms) := by
  rw [← wpSound]
  exact equalAffine F i _ _ (by native_decide)

"""
            expected=f"eval (valuation F i) initial < ({target}:Int)" if side=='lower' else f"({target}:Int) ≤ eval (valuation F i) initial"
            if bind_only:
                lhs=f"number < ({T}:Int)" if side=='lower' else f"({T}:Int) ≤ number"
                rhs=f"number + ({X['offset']}:Int) < ({target}:Int)" if side=='lower' else f"({target}:Int) ≤ number + ({X['offset']}:Int)"
                s+=f"""
theorem interpreted (i : Nat → Bool) : F.denote i {root} = decide ({expected}) := by
  rw [reduce i,reducedVal i]
  have H := AffinityEngine.FiniteThreshold.sound F i wordCertificate wordCertificateOK
  rw [certValue i] at H
  generalize valueEq : Int.ofNat (total F i wordTerms) = number at H ⊢
  change F.denote i {root} = decide ({lhs}) at H
  rw [H]
  change decide ({lhs}) = decide ({rhs})
  exact {"shiftedLess" if side=="lower" else "shiftedLe"} number ({T}:Int) ({X["offset"]}:Int)
#print axioms interpreted
end {ns}
"""
                write_source()
                return
            s+=f"""
theorem bound {header} :
    {f"({target}:Int) ≤ eval (valuation F i) initial" if side=='lower' else f"eval (valuation F i) initial < ({target}:Int)"} := by
  rw [reduce i,reducedVal i]
  have H := AffinityEngine.FiniteThreshold.sound F i wordCertificate wordCertificateOK
  rw [certValue i] at H
  generalize valueEq : Int.ofNat (total F i wordTerms) = number at H ⊢
  change F.denote i {root} = decide ({cmp}) at H
  rw [deny {cargs}] at H
  have HD := H.symm
  change decide ({cmp}) = false at HD
  have HN := of_decide_eq_false HD
  exact {"lowerShift" if side=="lower" else "upperShift"} number ({T}:Int) ({X["offset"]}:Int) HN
#print axioms bound
end {ns}
"""
            write_source()
            return
    if not 0<T<1<<len(Z['bits']):
        raise ValueError('Degenerate threshold; use direct coefficient interval binder')
    less=0;eq=1
    s+='def w0 (_ : Nat → Bool) : Nat := 0\n'
    s+='private theorem less0 (i : Nat → Bool) : F.denote i 0 = decide (w0 i < 0) := Aig.denote_zero F i\n'
    s+='private theorem eq0 (i : Nat → Bool) : F.denote i 1 = decide (w0 i = 0) := Aig.denote_one F i\n'
    s+='''private theorem ltDouble (a : Nat) (x : Bool) (b : Nat) :
    decide (a < b) = decide (prefixWord a x < 2 * b) := by
  unfold prefixWord
  cases x <;> simp only [bitN] <;>
    by_cases h : a < b <;> simp [h] <;> omega
'''
    zero_prefix = True
    for j,x in enumerate(reversed(Z['bits']),1):
        k=len(Z['bits'])-j;t=(T>>k)&1
        lv=b.lor(less,b.land(eq,x^1)) if t else less
        ev=b.land(eq,x^(t^1))
        ps=list(dict.fromkeys(l for l in [less,eq,x] if l>1))
        args=' '.join(map(chip,ps))
        binder='∀ ('+' '.join('v'+str(l) for l in ps)+' : Bool), ' if ps else ''
        def bit(l):
            return 'true' if l==1 else 'false' if l==0 else 'v'+str(l)
        def convert(q):
            for l in ps:q=q.replace(chip(l),bit(l)).replace(f'F.denote i {l})',bit(l)+')')
            return q
        Eexp,Eval=to_expr(n,G,ps,ev)
        Lexp,Lval=to_expr(n,G,ps,lv)
        s+=f'\ndef w{j} (i : Nat → Bool) : Nat := prefixWord (w{j-1} i) {chip(x)}\n'
        if zero_prefix and x > 1:
            # At the first data bit, check the comparison on an abstract
            # Boolean. Rewriting a concrete AIG value here can unfold its cone.
            previous_words = ','.join(f'w{index}' for index in range(j))
            s+=f'''
private theorem zeroPrefix{j} (i : Nat → Bool) : w{j-1} i = 0 := by
  simp only [{previous_words}, prefixWord, Aig.denote_zero, bitN, Nat.mul_zero, Nat.zero_add] <;> decide
'''
            for label, op, output, expression, value in (
                    ('less', '<', lv, Lexp, Lval), ('eq', '=', ev, Eexp, Eval)):
                helper=f'initial{label}{j}'
                s+=f'''
private theorem {helper} : ∀ (v{x} : Bool), {convert(value)} =
    decide (prefixWord 0 v{x} {op} {T>>k}) := by decide
private theorem {label}{j} (i : Nat → Bool) : F.denote i {output} = decide (w{j} i {op} {T>>k}) := by
'''
                step = f'{helper} {chip(x)}'
                if output != x:
                    s+=f'''  have h := verifySound F {array(ps)} i {expression} {output} {cert(ps,expression,output)}
  change {value} = F.denote i {output} at h
'''
                    step = f'h.symm.trans ({step})'
                s+=f'''  exact ({step}).trans
    (congrArg (fun a => decide (prefixWord a {chip(x)} {op} {T>>k})) (zeroPrefix{j} i).symm)
'''
            less, eq = lv, ev
            zero_prefix = False
            continue
        zero_prefix = zero_prefix and x == 0
        tB='true' if t else 'false'
        if t:
            less_block=f'''private theorem less{j} (i : Nat → Bool) : F.denote i {lv} = decide (w{j} i < {T>>k}) := by
  have h := verifySound F {array(ps)} i {Lexp} {lv} {cert(ps,Lexp,lv)}
  change {Lval} = F.denote i {lv} at h
  have e := appendLT (w{j-1} i) {T>>(k+1)} {chip(x)} {tB}
  rw [← less{j-1} i, ← eq{j-1} i] at e
  change decide (w{j} i < {T>>k}) = _ at e
  exact h.symm.trans ((gateLT{j} {args}).trans (by
    simpa only [Aig.denote_zero,Aig.denote_one] using e.symm))
'''
        else:
            less_block=f'''private theorem less{j} (i : Nat → Bool) : F.denote i {lv} = decide (w{j} i < {T>>k}) := by
  exact (less{j-1} i).trans (ltDouble (w{j-1} i) {chip(x)} {T>>(k+1)})
'''
        s+=f'''
private theorem gateLT{j} : {binder}{convert(Lval)} = ({bit(less)} || ({bit(eq)} && (!{bit(x)} && {tB}))) := by decide
private theorem gateEQ{j} : {binder}{convert(Eval)} = ({bit(eq)} && ({bit(x)} == {tB})) := by decide
{less_block}private theorem eq{j} (i : Nat → Bool) : F.denote i {ev} = decide (w{j} i = {T>>k}) := by
  have h := verifySound F {array(ps)} i {Eexp} {ev} {cert(ps,Eexp,ev)}
  change {Eval} = F.denote i {ev} at h
  have e := appendEQ (w{j-1} i) {T>>(k+1)} {chip(x)} {tB}
  rw [← eq{j-1} i] at e
  change decide (w{j} i = {T>>k}) = _ at e
  exact h.symm.trans ((gateEQ{j} {args}).trans (by
    simpa only [Aig.denote_zero,Aig.denote_one] using e.symm))
'''
        less=lv;eq=ev
    assert len(b.gates)==len(G)
    assert root==(less if side=='lower' else less^1)
    k=len(Z['bits'])
    s+=f'''
private theorem wVal (i : Nat → Bool) : w{k} i = total F i wordTerms := by
  simp only [{','.join('w'+str(i)for i in range(k+1))},prefixWord,wordTerms,total,weightAt]
  ring

private theorem lessRoot (i : Nat → Bool) : F.denote i {less} = decide (total F i wordTerms < {T}) := by
  rw [← wVal i]
  exact less{k} i

'''
    if bind_only:
        expected=f"eval (valuation F i) initial < ({target}:Int)" if side=='lower' else f"({target}:Int) ≤ eval (valuation F i) initial"
        rhs=f"Int.ofNat (total F i wordTerms) + ({X['offset']}:Int) < ({target}:Int)" if side=='lower' else f"({target}:Int) ≤ Int.ofNat (total F i wordTerms) + ({X['offset']}:Int)"
        s+=f"""
theorem interpreted (i : Nat → Bool) : F.denote i {root} = decide ({expected}) := by
  rw [reduce i,reducedVal i]
"""
        if side=='lower':
            s+=f'  rw [lessRoot i]\n'
        else:
            s+=f"""
  have N := AffinityEngine.OrTree.negVal F i {less}
  change F.denote i {root} = !F.denote i {less} at N
  rw [N,lessRoot i]
"""
        s+=f"""
  exact {"shiftedNatLess" if side=="lower" else "shiftedNatGreater"} (total F i wordTerms) {T} ({X["offset"]}:Int)
#print axioms interpreted
end {ns}
"""
        write_source()
        return
    s+=f'''
theorem bound {header} :
    {f"({target}:Int) ≤ eval (valuation F i) initial" if side=='lower' else f"eval (valuation F i) initial < ({target}:Int)"} := by
  rw [reduce i, reducedVal i]
  have P := deny {cargs}
'''
    if side=='lower':
        s+=f'  rw [lessRoot i] at P\n  have H := of_decide_eq_false P\n  have HC := Int.ofNat_le.mpr (Nat.le_of_not_gt H)\n  change ({T}:Int) ≤ Int.ofNat (total F i wordTerms) at HC\n  exact Int.add_le_add_right HC ({X["offset"]}:Int)\n'
    else:
        s+=f'''  have C := AffinityEngine.OrTree.negVal F i {less}
  change F.denote i {root} = !F.denote i {less} at C
  have P3 : F.denote i {less} = true := by
    simpa using congrArg Bool.not (C.symm.trans P)
  have H : total F i wordTerms < {T} := of_decide_eq_true ((lessRoot i).symm.trans P3)
  have HC := Int.ofNat_lt.mpr H
  change Int.ofNat (total F i wordTerms) < ({T}:Int) at HC
  exact upperShiftLt (Int.ofNat (total F i wordTerms)) ({T}:Int) ({X["offset"]}:Int) HC
'''
    s+=f'#print axioms bound\nend {ns}\n'
    write_source()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path);p.add_argument('cnf_module')
    p.add_argument('out',type=Path);p.add_argument('rules',type=Path,nargs='+');p.add_argument('--bind-only',action='store_true');p.add_argument('--base-aig',type=Path)
    mp.add_argument(p)
    a=p.parse_args();P=mp.validated(p,a.module_prefix)
    generate(a.folder.resolve(),a.rules,a.cnf_module,a.out,a.bind_only,a.base_aig,P)

if __name__=='__main__':
    main()
