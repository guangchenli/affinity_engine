#!/usr/bin/env python3
"""Emit the Lean scenario-B transfer and the conditional top theorem.

``cofactorTransfer`` mirrors the ``emit_terminal_bound`` pattern: the original
and the cofactor share the original prefix, so ``prefixDenote`` carries the
original output literal into the cofactor graph, and ``pairSound`` turns the
unsatisfiable transfer root ``good ∧ (origPO ⊕ cofPO)`` into
``good i -> origPO i = cofPO i``.

``multAssuming``/``macAssuming`` compose that with the cofactor's unconditional
``End2End.mult``/``End2End.mac`` and rewrite the cofactor operand words back to
the *original* operand words under ``good``, so the right-hand side reads
literally as the original ``bit_k(A(i)*B(i) [+ C(i)])``.

The operand bridge is per ``BitSource``: a primary input replaced by an assumed
constant is equated to that constant from the ``good`` cube; an already-fixed
constant is reduced directly; a retained primary input is carried over
unchanged.  Contradictory picks on a shared primary input are rejected when the
assumption is parsed (``assumed_spec.forced_pi_values``), never here.

The condition is handled exactly here: the ``good`` cube is a plain hypothesis,
never threaded into any row alias, carry edge or terminal.
"""
import argparse
import json
from pathlib import Path

from input_spec import (lean_operand_word, operand_literals, operand_is_contiguous,
                        operand_roles)
from prepare_lean import _audit_operand_bridge, _lean_operand_literal
import module_prefix as mp


def _good_cube(namespace, good, good_lits, good_chain):
    lits_lean = '[' + ', '.join(str(l) for l in good_lits) + ']'
    rws = '\n'.join(f'  rw [andValue graph {n} {l} {r} (by native_decide) i]'
                    for n, l, r in good_chain)
    return f'''def goodLits : List Nat := {lits_lean}
def goodLit : Nat := {good}
def good (i : Nat → Bool) : Bool := goodLits.all (fun l => graph.denote i l)
private theorem goodCube (i : Nat → Bool) : graph.denote i goodLit = good i := by
  unfold good goodLit goodLits
{rws}
  simp only [List.all_cons, List.all_nil, Bool.and_true]
'''


def emit_transfer(out, receipt, core_name, core_ns, namespace, prefix=''):
    """The ``good -> origPO = cofPO`` transfer module (imports the LRAT core)."""
    good = receipt['good']
    good_chain = [tuple(int(x) for x in c) for c in receipt.get('good_chain', [])]
    cube = _good_cube(namespace, good, receipt['good_lits'], good_chain)
    src = mp.dest(out, 'CofactorTransfer', prefix)
    src.write_text(f'''import {mp.module_name(core_name, prefix)}
import PairCheck
import OriginalAIG
open PacSat AffinityEngine.Original AffinityEngine.PairCheck
namespace {namespace}
set_option maxHeartbeats 0
set_option maxRecDepth 100000
abbrev source : Aig := {core_ns}.original
abbrev graph : Aig := {core_ns}.graph
{cube}theorem cofactorTransfer (i : Nat → Bool) (h : good i = true) :
    source.denote i {receipt['orig_po']} = graph.denote i {receipt['cof_po']} := by
  have hg : graph.denote i goodLit = true := by rw [goodCube]; exact h
  have hx : graph.denote i {receipt['xor']} = false := by
    have had := andValue graph {receipt['root']} goodLit {receipt['xor']} (by native_decide) i
    rw [hg] at had
    simp only [Bool.true_and] at had
    have hr := {core_ns}.rootFalse i
    rw [had] at hr
    exact hr
  have px := prefixDenote {core_ns}.extendsRaw i {receipt['orig_po']} (by native_decide)
  rw [px]
  exact pairSound graph ⟨{receipt['orig_po']}, {receipt['cof_po']}, {receipt['xor']},
    {receipt['p']}, {receipt['q']}⟩ (by native_decide) i hx
#print axioms cofactorTransfer
end {namespace}
''')
    return src


def _denote_fact(name, lit):
    """A ``F.denote i lit = ...`` fact for a primary input or 0/1 constant."""
    if lit in (0, 1):
        return f'  have {name} : F.denote i {lit} = {"true" if lit else "false"} := ' \
               f'Aig.denote_{"one" if lit else "zero"} F i'
    return (f'  have {name} : F.denote i {lit} = i {lit} := '
            f'Aig.denote_input F i (by norm_num) (by norm_num) (by native_decide)')


def _word_bridge(name, base, cof):
    """A ``good -> cofactorWord = originalWord`` lemma (empty if identical)."""
    if lean_operand_word(cof) == lean_operand_word(base):
        return '', ''
    cof_lits = operand_literals(cof)
    base_lits = operand_literals(base)
    # Case (a): the original operand is a contiguous primary-input slice, so the
    # right-hand side is ``inputNat``; only ``wordOf``'s literals need facts.
    facts, enames, hvnames = [], [], []
    for k, lit in enumerate(cof_lits):
        facts.append(_denote_fact(f'e{k}', lit))
        enames.append(f'e{k}')
    if not operand_is_contiguous(base):
        for k, lit in enumerate(base_lits):
            facts.append(_denote_fact(f'd{k}', lit))
            enames.append(f'd{k}')
    for k in range(base.width):
        cb = cof.bits[k]
        bb = base.bits[k]
        if cb.kind == 'const' and bb.kind == 'pi':
            pos = bb.index + 1
            if cb.value:
                facts.append(
                    f'  have hv{k} : i {2 * pos} = true := by\n'
                    f'    have hm := hmem {2 * pos} (by decide)\n'
                    f'    rwa [Aig.denote_input graph i (by norm_num) (by norm_num) '
                    f'(by native_decide)] at hm')
            else:
                facts.append(
                    f'  have hv{k} : i {2 * pos} = false := by\n'
                    f'    have hm := hmem {2 * pos + 1} (by decide)\n'
                    f'    rw [Aig.denote_odd graph i (by norm_num), '
                    f'show {2 * pos + 1} - 1 = {2 * pos} by rfl,\n'
                    f'        Aig.denote_input graph i (by norm_num) (by norm_num) '
                    f'(by native_decide)] at hm\n'
                    f'    cases hb : i {2 * pos}\n'
                    f'    · rfl\n'
                    f'    · simp [hb] at hm')
            hvnames.append(f'hv{k}')
        elif cb.kind == 'const' and bb.kind == 'const' and cb.value != bb.value:
            raise ValueError(f'operand {name}: assumption contradicts an already-fixed bit {k}')
    lhs = lean_operand_word(cof)  # a wordOf (the assumption made it non-contiguous)
    rhs = lean_operand_word(base)
    e_list = ', '.join(enames)
    hv_list = (', ' + ', '.join(hvnames)) if hvnames else ''
    thm = (f'''private theorem bridge_{name} (i : Nat → Bool) (h : good i = true) :
    {lhs} = {rhs} := by
  have hmem : ∀ l ∈ goodLits, graph.denote i l = true := by
    have hm : goodLits.all (fun l => graph.denote i l) = true := by simpa only [good] using h
    exact List.all_eq_true.mp hm
{chr(10).join(facts)}
  simp only [wordOf, inputNat, Finset.sum_range_succ, Finset.sum_range_zero,
             {e_list}{hv_list}, bitN, Bool.false_eq_true]
  norm_num
  try (split_ifs <;> ring)
  all_goals ring
''')
    return thm, f'\n  rw [bridge_{name} i h]'


def _lits_list(lits):
    return '[' + ', '.join(str(l) for l in lits) + ']'


def _den_facts(lits, tag):
    out = []
    for k, l in enumerate(lits):
        if l in (0, 1):
            out.append(f'  have {tag}{k} : F.denote i {l} = '
                       f'{"true" if l else "false"} := '
                       f'Aig.denote_{"one" if l else "zero"} F i')
        else:
            out.append(f'  have {tag}{k} : F.denote i {l} = i {l} := '
                       f'Aig.denote_input F i (by norm_num) (by norm_num) (by native_decide)')
    return out


def _hv_facts(base_op, cof_op, literal_facts=False):
    """``i <base-pi> = value`` facts for assumed (cof const) positions under good."""
    out, names = [], []
    for k in range(base_op.width):
        cb, bb = cof_op.bits[k], base_op.bits[k]
        if cb.kind == 'const' and bb.kind == 'pi':
            pos = bb.index + 1
            if cb.value:
                out.append(
                    f'  have hv{k} : i {2 * pos} = true := by\n'
                    f'    have hm := hmem {2 * pos} (by decide)\n'
                    f'    rwa [Aig.denote_input graph i (by norm_num) (by norm_num) '
                    f'(by native_decide)] at hm')
            else:
                out.append(
                    f'  have hv{k} : i {2 * pos} = false := by\n'
                    f'    have hm := hmem {2 * pos + 1} (by decide)\n'
                    f'    rw [Aig.denote_odd graph i (by norm_num), '
                    f'show {2 * pos + 1} - 1 = {2 * pos} by rfl,\n'
                    f'        Aig.denote_input graph i (by norm_num) (by norm_num) '
                    f'(by native_decide)] at hm\n'
                    f'    cases hb : i {2 * pos}\n'
                    f'    · rfl\n'
                    f'    · simp [hb] at hm')
            names.append(f'hv{k}')
    return out, names


def _wordof_bridge(name, cof_def, cof_lits, base_lits, base_op, cof_op):
    """``good -> wordOf i <cof def> = wordOf i <base lits>`` (per BitSource)."""
    head = ['  have hmem : ∀ l ∈ goodLits, graph.denote i l = true := by',
            '    have hm : goodLits.all (fun l => graph.denote i l) = true := by '
            'simpa only [good] using h',
            '    exact List.all_eq_true.mp hm']
    ef = _den_facts(cof_lits, 'e')
    df = _den_facts(base_lits, 'd')
    hv, hvn = _hv_facts(base_op, cof_op)
    en = [f'e{k}' for k in range(len(cof_lits))]
    dn = [f'd{k}' for k in range(len(base_lits))]
    return (f'private theorem {name} (i : Nat → Bool) (h : good i = true) :\n'
            f'    wordOf i {cof_def} = wordOf i {_lits_list(base_lits)} := by\n'
            + '\n'.join(head + ef + df + hv) + '\n'
            f'  simp only [wordOf, {cof_def}, Aig.denote_zero, Aig.denote_one,\n'
            f'    {", ".join(en + dn + hvn)}, bitN, Bool.false_eq_true]\n'
            f'  try (norm_num <;> ring)\n')


def _sign_bridge(name, cof_sign, base_sign):
    """``good -> F.denote i <cof sign> = F.denote i <base sign>`` (single literal)."""
    if cof_sign is None or cof_sign == base_sign:
        return ''
    val = 'true' if cof_sign else 'false'
    hzv = 'one' if cof_sign else 'zero'
    if cof_sign:
        hv = ('  have hv : i %d = true := by\n'
              '    have hm := hmem %d (by decide)\n'
              '    rwa [Aig.denote_input graph i (by norm_num) (by norm_num) '
              '(by native_decide)] at hm' % (base_sign, base_sign))
    else:
        hv = ('  have hv : i %d = false := by\n'
              '    have hm := hmem %d (by decide)\n'
              '    rw [Aig.denote_odd graph i (by norm_num), '
              'show %d - 1 = %d by rfl,\n'
              '        Aig.denote_input graph i (by norm_num) (by norm_num) '
              '(by native_decide)] at hm\n'
              '    cases hb : i %d\n'
              '    · rfl\n'
              '    · simp [hb] at hm'
              % (base_sign, base_sign + 1, base_sign + 1, base_sign, base_sign))
    return (f'private theorem {name} (i : Nat → Bool) (h : good i = true) :\n'
            f'    F.denote i {cof_sign} = F.denote i {base_sign} := by\n'
            f'  have hmem : ∀ l ∈ goodLits, graph.denote i l = true := by\n'
            f'    have hm : goodLits.all (fun l => graph.denote i l) = true := by '
            f'simpa only [good] using h\n'
            f'    exact List.all_eq_true.mp hm\n'
            f'  have hz : F.denote i {cof_sign} = {val} := Aig.denote_{hzv} F i\n'
            f'  have hb : F.denote i {base_sign} = i {base_sign} := '
            f'Aig.denote_input F i (by norm_num) (by norm_num) (by native_decide)\n'
            f'{hv}\n'
            f'  rw [hz, hb, hv]\n')


def _addend_wordof(inp, name, cof, _prefix):
    """``InputSpec.addendS i`` rewritten to the ``wordOf`` form of ``cNat``."""
    c = cof.c
    nc = c.width
    cnat = f'{inp}.cNat'
    csign = c.pu_literal(nc - 1) if c.signed else None
    const_sign = bool(c.signed) and c.bits[nc - 1].kind == 'const'
    rhs = (f'(wordOf i {cnat} : Int) - (2:Int)^{nc} * bi (F.denote i {csign})'
           if c.signed else f'(wordOf i {cnat} : Int)')
    lines = [f'private theorem {name} (i : Nat → Bool) :',
             f'    {inp}.addendS i = {rhs} := by',
             f'  unfold {inp}.addendS {inp}.cLinear']
    if c.signed:
        lines.append('  rw [evalAppend]')
    lines.append(f'  have ht : Int.ofNat (total F i (cols {cnat} 0)) = wh F i {cnat} := by')
    lines.append('    rw [valTotal]')
    lines.append('    simp only [wh, pow_zero, one_mul]')
    lines.append('  rw [wpSound, ht]')
    lines.append(f'  rw [show wh F i {cnat} = Int.ofNat (wordOf i {cnat}) from '
                 f'(wordOf_wh i {cnat}).symm]')
    if c.signed:
        lines.append('  simp only [eval, valuation, bi, pow_zero, one_mul, Int.ofNat_eq_natCast]')
        if const_sign:
            # A constant C sign literal (0/1) is folded into ``cLinear`` (line A3);
            # reduce the constant ``bi (F.denote i {0,1})`` to 0/1 here.
            lines.append('  simp only [Aig.denote_zero, Aig.denote_one, bitN]')
        lines.append('  try (norm_num <;> ring)')
    else:
        lines.append('  try (simp only [Int.ofNat_eq_natCast])')
    return '\n'.join(lines) + '\n'


def _spec_c_bridge(inp, addend_name, word_bridge, sign_bridge):
    lines = [f'private theorem specCEq (i : Nat → Bool) (h : good i = true) :',
             f'    {inp}.specC i = origSpecC i := by',
             f'  unfold {inp}.specC',
             f'  rw [{addend_name} i]',
             f'  rw [{word_bridge} i h]']
    if sign_bridge:
        lines.append(f'  rw [{sign_bridge} i h]')
    lines.append('  try (simp only [bi, origSpecC, Int.ofNat_eq_natCast])')
    return '\n'.join(lines) + '\n'


def _spec_bridge(inp, lemma, spec_name, orig_name, signed, cof_def, base_word,
                 word_bridge, sign_bridge):
    """``InputSpec.<spec> i = <orig_name> i`` by unfolding to the ``wordOf`` form."""
    lines = [f'private theorem {lemma} (i : Nat → Bool) (h : good i = true) :',
             f'    {inp}.{spec_name} i = {orig_name} i := by',
             f'  unfold {inp}.{spec_name}',
             f'  rw [show wh F i {cof_def} = Int.ofNat (wordOf i {cof_def}) from '
             f'(wordOf_wh i {cof_def}).symm]',
             f'  rw [{word_bridge} i h]']
    if signed and sign_bridge:
        lines.append(f'  rw [{sign_bridge} i h]')
    lines.append(f'  try (simp only [bi, {orig_name}, Int.ofNat_eq_natCast])')
    return '\n'.join(lines) + '\n'


def _signed_top(out, order, bit, orig_po, cof_po, namespace, transfer_ns, prefix,
                base, cof, model, swap):
    """The signed conditional top: ``multAssuming``/``macAssuming`` with the
    *original* signed value ``S_a*S_b + S_c`` as the RHS.

    Reuses the generated cofactor ``InputSpec.resultNat_spec`` (``resultNat =
    toNat((specA*specB+specC)%2^W)``) and transports ``specA/B/C`` onto the original
    operand bit sources via per-``BitSource`` ``wordOf``/sign bridges under ``good``.
    """
    from partial_product_model import row_width, row_count
    W = base.result_width
    recoder, data = operand_roles(base, swap)
    cof_recoder, cof_data = operand_roles(cof, swap)
    nr, nd = recoder.width, data.width
    inp = mp.namespace('InputSpec', prefix)
    with_c = base.c is not None
    assuming = 'macAssuming' if with_c else 'multAssuming'
    base_rec, base_data = operand_literals(recoder), operand_literals(data)
    cof_rec = operand_literals(cof_recoder)
    cof_w1 = [cof_data.pu_literal(k) if k < nd else 0
              for k in range(nd if model == 'simple' else row_width(model, nd))]
    base_sa = recoder.pu_literal(nr - 1) if recoder.signed else None
    base_sb = data.pu_literal(nd - 1) if data.signed else None
    cof_sa = cof_recoder.pu_literal(nr - 1) if cof_recoder.signed else None
    cof_sb = cof_data.pu_literal(nd - 1) if cof_data.signed else None
    cof_wmc = (mp.namespace('FreshWord', prefix))  # FreshWord namespace

    def orig_value(signed, lits, w, sign):
        if signed:
            return (f'(wordOf i {_lits_list(lits)} : Int) - '
                    f'(2:Int)^{w} * bi (F.denote i {sign})')
        return f'(wordOf i {_lits_list(lits)} : Int)'

    origA = orig_value(recoder.signed, base_rec, nr, base_sa)
    origB = orig_value(data.signed, base_data, nd, base_sb)
    if with_c:
        origC = orig_value(base.c.signed, operand_literals(base.c), base.c.width,
                           base.c.pu_literal(base.c.width - 1) if base.c.signed else None)
    else:
        origC = '0'

    bridges, eqs = [], []
    # recoder word bridge (wRec exists for any signed spec)
    wb_rec = 'wordbridge_wRec'
    bridges.append(_wordof_bridge(wb_rec, 'wRec', cof_rec, base_rec, recoder, cof_recoder))
    sb_rec = _sign_bridge('signbridge_wRec', cof_sa, base_sa) if recoder.signed else ''
    if sb_rec:
        bridges.append(sb_rec)
    eqs.append(_spec_bridge(inp, 'specAEq', 'specA', 'origSpecA', recoder.signed, 'wRec',
                            base_rec, wb_rec, 'signbridge_wRec' if sb_rec else None))
    # data word bridge (w1)
    wb_data = 'wordbridge_w1'
    bridges.append(_wordof_bridge(wb_data, 'w1', cof_w1, base_data, data, cof_data))
    sb_data = _sign_bridge('signbridge_w1', cof_sb, base_sb) if data.signed else ''
    if sb_data:
        bridges.append(sb_data)
    eqs.append(_spec_bridge(inp, 'specBEq', 'specB', 'origSpecB', data.signed, 'w1',
                            base_data, wb_data, 'signbridge_w1' if sb_data else None))
    spec_c_eq = ''
    if with_c:
        bridges.append(_addend_wordof(inp, 'addend_to_wordof', cof, prefix))
        wb_c = 'wordbridge_cNat'
        bridges.append(_wordof_bridge(wb_c, f'{inp}.cNat', operand_literals(cof.c),
                                      operand_literals(base.c), base.c, cof.c))
        sb_c = _sign_bridge(
            'signbridge_cNat',
            cof.c.pu_literal(cof.c.width - 1) if cof.c.signed else None,
            base.c.pu_literal(base.c.width - 1) if base.c.signed else None)
        if sb_c:
            bridges.append(sb_c)
        spec_c_eq = _spec_c_bridge(inp, 'addend_to_wordof', wb_c,
                                   'signbridge_cNat' if sb_c else None)
    result_rws = '  rw [specAEq i h, specBEq i h' + (', specCEq i h' if with_c else '') + ']'
    src = mp.dest(out, 'End2EndAssuming', prefix)
    src.write_text(f'''import {mp.module_name('CofactorTransfer', prefix)}
import {mp.module_name('End2End', prefix)}
import {mp.module_name('WeightedChain', prefix)}
import {mp.module_name('InputSpec', prefix)}
import SignedArithmetic
open PacSat AffinityEngine.Original AffinityEngine.PairCheck {cof_wmc} AffinityEngine.FreeCutTruth
open AffinityEngine.SignedArithmetic AffinityEngine.FreshBoothBase AffinityEngine.LinearTrace
open AffinityEngine.WeightedTraceGeneric {inp}
open {transfer_ns}
namespace {namespace}
set_option maxHeartbeats 0
set_option maxRecDepth 100000
abbrev cofactor : Aig := {mp.namespace('WeightedChain', prefix)}.source
abbrev origSpecA (i : Nat → Bool) : Int := {origA}
abbrev origSpecB (i : Nat → Bool) : Int := {origB}
abbrev origSpecC (i : Nat → Bool) : Int := {origC}
abbrev origResultNat (i : Nat → Bool) : Nat :=
  Int.toNat ((origSpecA i * origSpecB i + origSpecC i) % (2:Int)^{W})
theorem cofPrefix : prefixCheck cofactor graph = true := by native_decide
private theorem cofactorEnd (i : Nat → Bool) :
    cofactor.denote i {cof_po} = decide (({inp}.resultNat i / {1 << bit}) % 2 = 1) := by
  have E := {mp.namespace('End2End', prefix)}.{'mac' if with_c else 'mult'} i
  rw [show cofactor.outputs[{order}]? = some {cof_po} by native_decide] at E
  simpa only [Option.map_some, Option.some.injEq] using E
{chr(10).join(bridges)}{chr(10).join(eqs)}{spec_c_eq}theorem resultBridge (i : Nat → Bool) (h : good i = true) :
    {inp}.resultNat i = origResultNat i := by
  rw [{inp}.resultNat_spec]
  unfold origResultNat
  congr 1
{result_rws}
theorem {assuming} (i : Nat → Bool) (h : good i = true) :
    (source.outputs[{order}]?).map (source.denote i) =
      some (decide (origResultNat i / {1 << bit} % 2 = 1)) := by
  rw [show source.outputs[{order}]? = some {orig_po} by native_decide]
  simp only [Option.map_some, Option.some.injEq]
  rw [cofactorTransfer i h]
  rw [← prefixDenote cofPrefix i {cof_po} (by native_decide)]
  rw [cofactorEnd i]
  rw [resultBridge i h]
#print axioms {assuming}
end {namespace}
''')
    return src


def _legacy_operand_bridge(name, base, cof, transfer_ns):
    """Frozen M3 ``good -> cofactorWord = originalWord`` bridge.

    Kept verbatim so the empty-prefix *unsigned* ``A*B`` conditional template
    stays byte-identical to the frozen legacy output (``docs/M4-plan.md`` §144).
    The newer ``_word_bridge`` generalises this per ``BitSource`` (fixed/sparse,
    signed); it is not byte-compatible and must not replace this path.
    """
    if lean_operand_word(cof) == lean_operand_word(base):
        return '', ''
    off = base.bits[0].index
    w = base.width
    lits = operand_literals(cof)
    lits_lean = '[' + ', '.join(str(l) for l in lits) + ']'
    facts, enames, hvnames = [], [], []
    for k, lit in enumerate(lits):
        pos = off + k + 1
        if lit in (0, 1):
            value = lit
            if value:
                facts.append('  have e%d : F.denote i 1 = true := Aig.denote_one F i' % k)
                facts.append(
                    '  have hv%d : i %d = true := by\n'
                    '    have hm := hmem %d (by decide)\n'
                    '    rwa [Aig.denote_input graph i (by norm_num) (by norm_num) '
                    '(by native_decide)] at hm' % (k, 2 * pos, 2 * pos))
            else:
                facts.append('  have e%d : F.denote i 0 = false := Aig.denote_zero F i' % k)
                facts.append(
                    '  have hv%d : i %d = false := by\n'
                    '    have hm := hmem %d (by decide)\n'
                    '    rw [Aig.denote_odd graph i (by norm_num), show %d - 1 = %d by rfl,\n'
                    '        Aig.denote_input graph i (by norm_num) (by norm_num) '
                    '(by native_decide)] at hm\n'
                    '    cases hb : i %d\n'
                    '    · rfl\n'
                    '    · simp [hb] at hm'
                    % (k, 2 * pos, 2 * pos + 1, 2 * pos + 1, 2 * pos, 2 * pos))
            enames.append('e%d' % k)
            hvnames.append('hv%d' % k)
        else:
            facts.append('  have e%d : F.denote i %d = i %d := '
                         'Aig.denote_input F i (by norm_num) (by norm_num) (by native_decide)'
                         % (k, lit, lit))
            enames.append('e%d' % k)
    e_list = ', '.join(enames)
    hv_list = (', ' + ', '.join(hvnames)) if hvnames else ''
    thm = (f'''private theorem bridge_{name} (i : Nat → Bool) (h : good i = true) :
    wordOf i {lits_lean} = inputNat i {off} {w} := by
  have hmem : ∀ l ∈ goodLits, graph.denote i l = true := by
    have hm : goodLits.all (fun l => graph.denote i l) = true := by simpa only [good] using h
    exact List.all_eq_true.mp hm
{chr(10).join(facts)}
  simp only [wordOf, inputNat, Finset.sum_range_succ, Finset.sum_range_zero,
             {e_list}{hv_list}, bitN, Bool.false_eq_true]
  norm_num
  split_ifs <;> ring
''')
    return thm, f'\n  rw [bridge_{name} i h]'


def _legacy_unsigned_top(out, order, bit, orig_po, cof_po, namespace, transfer_ns, prefix,
                         base_a, base_b, cof_a, cof_b):
    """Frozen M3 unsigned ``multAssuming`` template (byte-identical output).

    Only reached for the empty-prefix unsigned ``A*B`` conditional (the exact
    configuration the M3 emitter supported), so the legacy bytes survive while
    the signed/``macAssuming``/prefixed paths use the generalised emitters.
    """
    original_product = f'{lean_operand_word(base_a)} * {lean_operand_word(base_b)}'
    bridges = [_legacy_operand_bridge('a', base_a, cof_a, transfer_ns),
               _legacy_operand_bridge('b', base_b, cof_b, transfer_ns)]
    bridge_thms = '\n'.join(t for t, _ in bridges if t)
    bridge_rws = ''.join(r for _, r in bridges if r)
    src = mp.dest(out, 'End2EndAssuming', prefix)
    src.write_text(f'''import {mp.module_name('CofactorTransfer', prefix)}
import {mp.module_name('End2End', prefix)}
import {mp.module_name('WeightedChain', prefix)}
import {mp.module_name('InputSpec', prefix)}
open PacSat AffinityEngine.Original AffinityEngine.PairCheck AffinityEngine.FreshWord AffinityEngine.FreeCutTruth
open {transfer_ns}
namespace {namespace}
set_option maxHeartbeats 0
set_option maxRecDepth 100000
abbrev cofactor : Aig := AffinityEngine.WeightedChain.source
abbrev originalProduct (i : Nat → Bool) := {original_product}
theorem cofPrefix : prefixCheck cofactor graph = true := by native_decide
private theorem cofactorEnd (i : Nat → Bool) :
    cofactor.denote i {cof_po} = decide ((AffinityEngine.InputSpec.product i / {1 << bit}) % 2 = 1) := by
  have E := AffinityEngine.End2End.mult i
  rw [show cofactor.outputs[{order}]? = some {cof_po} by native_decide] at E
  simpa only [Option.map_some, Option.some.injEq] using E
{bridge_thms}theorem productBridge (i : Nat → Bool) (h : good i = true) :
    AffinityEngine.InputSpec.product i = originalProduct i := by
  simp only [AffinityEngine.InputSpec.product, originalProduct]{bridge_rws}
theorem multAssuming (i : Nat → Bool) (h : good i = true) :
    (source.outputs[{order}]?).map (source.denote i) =
      some (decide (originalProduct i / {1 << bit} % 2 = 1)) := by
  rw [show source.outputs[{order}]? = some {orig_po} by native_decide]
  simp only [Option.map_some, Option.some.injEq]
  rw [cofactorTransfer i h]
  rw [← prefixDenote cofPrefix i {cof_po} (by native_decide)]
  rw [cofactorEnd i]
  rw [productBridge i h]
#print axioms multAssuming
end {namespace}
''')
    return src


def _audit_request_operand(op):
    return ('{ signed := false, width := ' + str(op.width) + ', bits := ['
            + _lean_operand_literal(op) + '] }')


def _unsigned_v3_top(out, order, bit, orig_po, cof_po, namespace, transfer_ns, prefix,
                     base, cof):
    """Conditional interface-v3 target on the *original* trusted request.

    The cofactor entry supplies ``AEAudit.Claim`` for the fixed request.  The
    transfer proof carries its PO back to the raw graph, while the ordinary
    operand bridges identify the fixed and original arithmetic under ``good``.
    The exported proposition therefore uses ``AEAudit.po/result/bit`` directly,
    rather than the pre-v3 ``InputSpec.product``/``result`` target.
    """
    e2e = mp.namespace('End2End', prefix)
    inp = mp.namespace('InputSpec', prefix)
    with_c = base.c is not None
    assuming = 'macAssuming' if with_c else 'multAssuming'
    top_ref = 'result' if with_c else 'product'
    original_product = f'{lean_operand_word(base.a)} * {lean_operand_word(base.b)}'
    original_result = (f'{original_product} + {lean_operand_word(base.c)}' if with_c
                       else original_product)
    operands = [('a', base.a, cof.a), ('b', base.b, cof.b)]
    if with_c:
        operands.append(('c', base.c, cof.c))
    bridges = [_word_bridge(name, b, cf) for name, b, cf in operands]
    bridge_thms = '\n'.join(t for t, _ in bridges if t)
    bridge_rws = ''.join(r for _, r in bridges if r)
    unfold = [f'{inp}.{top_ref}']
    if with_c:
        unfold += [f'{inp}.product', f'{inp}.addend']
    unfold += ['originalResult', 'originalProduct']
    c_value = 'some ' + _audit_request_operand(base.c) if with_c else 'none'
    W = base.result_width
    src = f'''import {mp.module_name('CofactorTransfer', prefix)}
import {mp.module_name('End2End', prefix)}
import {mp.module_name('WeightedChain', prefix)}
import {mp.module_name('InputSpec', prefix)}
import AEAudit.Semantics
open PacSat AffinityEngine.Original AffinityEngine.PairCheck {mp.namespace('FreshWord', prefix)} AffinityEngine.FreeCutTruth
open {transfer_ns}
namespace {namespace}
set_option maxHeartbeats 0
set_option maxRecDepth 100000
abbrev cofactor : Aig := {mp.namespace('WeightedChain', prefix)}.source
abbrev originalR : AEAudit.Request :=
  {{ graph := source, resultWidth := {W}, resultBit := {bit}, outputIndex := {order},
     a := {_audit_request_operand(base.a)}, b := {_audit_request_operand(base.b)},
     c := {c_value} }}
abbrev R := originalR
abbrev originalProduct (i : Nat → Bool) := {original_product}
abbrev originalResult (i : Nat → Bool) := {original_result}
'''
    src += _audit_operand_bridge(base.a, 'a', 'uOrigA_eq', 'vOrigA_eq', 'originalR')
    src += _audit_operand_bridge(base.b, 'b', 'uOrigB_eq', 'vOrigB_eq', 'originalR')
    if with_c:
        src += ('abbrev origCOp : AEAudit.Operand := ' + _audit_request_operand(base.c) + '\n')
        src += _audit_operand_bridge(base.c, 'origCOp', 'uOrigC_eq', 'vOrigC_eq', 'originalR')
    c_rw = ''
    if with_c:
        c_rw = '''  rw [show AEAudit.addendValue i R.c = AEAudit.v i origCOp by
    unfold AEAudit.addendValue
    simp only [R, originalR]]
  rw [vOrigC_eq i]
'''
    int_expr = (f'({lean_operand_word(base.a)} : Int) * ({lean_operand_word(base.b)} : Int)'
                + (f' + ({lean_operand_word(base.c)} : Int)' if with_c else ''))
    unfold_original = 'originalResult originalProduct' if with_c else 'originalProduct'
    src += f'''theorem cofPrefix : prefixCheck cofactor graph = true := by native_decide
private theorem cofactorEnd (i : Nat → Bool) :
    cofactor.denote i {cof_po} =
      AEAudit.bit (AEAudit.result {e2e}.R i) {bit} := by
  have E := {e2e}.{'mac' if with_c else 'mult'} i
  unfold AEAudit.po at E
  rw [{e2e}.graphEq] at E
  change (cofactor.outputs[{order}]?).map (cofactor.denote i) = _ at E
  rw [show cofactor.outputs[{order}]? = some {cof_po} by native_decide] at E
  have hb : {e2e}.R.resultBit = {bit} := by native_decide
  rw [← hb]
  simpa only [Option.map_some, Option.some.injEq] using E
{bridge_thms}theorem cofactorResultBridge (i : Nat → Bool) (h : good i = true) :
    {inp}.{top_ref} i = original{'Result' if with_c else 'Product'} i := by
  simp only [{', '.join(unfold)}]{bridge_rws}
theorem originalResultRes (i : Nat → Bool) :
    AEAudit.result originalR i = original{'Result' if with_c else 'Product'} i % 2^{W} := by
  unfold AEAudit.result {unfold_original}
  rw [vOrigA_eq i, vOrigB_eq i]
{c_rw}  simp only [R, originalR{'' if with_c else ', AEAudit.addendValue'}, Int.add_zero]
  rw [show {int_expr} = (({original_result} : Nat) : Int) by push_cast; ring]
  have hmod : (({original_result} : Nat) : Int) % ((2:Int)^{W}) =
      ((({original_result}) % 2^{W} : Nat) : Int) :=
    Int.natCast_emod _ _
  rw [hmod, Int.toNat_natCast]
theorem resultBridge (i : Nat → Bool) (h : good i = true) :
    AEAudit.result {e2e}.R i = AEAudit.result originalR i := by
  rw [{e2e}.resultRes, originalResultRes, cofactorResultBridge i h]
theorem {assuming} (i : Nat → Bool) (h : good i = true) :
    AEAudit.po originalR i =
      some (AEAudit.bit (AEAudit.result originalR i) originalR.resultBit) := by
  unfold AEAudit.po
  rw [show originalR.graph.outputs[{order}]? = some {orig_po} by native_decide]
  simp only [Option.map_some, Option.some.injEq]
  rw [cofactorTransfer i h]
  rw [← prefixDenote cofPrefix i {cof_po} (by native_decide)]
  rw [cofactorEnd i, resultBridge i h]
#print axioms {assuming}
end {namespace}
'''
    path = mp.dest(out, 'End2EndAssuming', prefix)
    path.write_text(src)
    return path


def emit_top(out, order, bit, orig_po, cof_po, namespace, transfer_ns, prefix, base, cof,
             model=None, swap=False):
    """The conditional top theorem ``multAssuming``/``macAssuming``.

    ``base``/``cofactor`` are the full original and cofactor ``InputSpec``s; the
    right-hand side is the *original* semantic value ``A*B`` (or ``A*B + C``), not
    the fixed/cofactor specification and not a bare unsigned product.
    """
    if base.any_signed():
        return _signed_top(out, order, bit, orig_po, cof_po, namespace, transfer_ns,
                           prefix, base, cof, model, swap)
    return _unsigned_v3_top(out, order, bit, orig_po, cof_po, namespace,
                            transfer_ns, prefix, base, cof)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('out', type=Path)
    p.add_argument('--transfer-dir', type=Path, required=True)
    p.add_argument('--core-name'); p.add_argument('--core-ns')
    p.add_argument('--namespace', required=True)
    mp.add_argument(p)
    a = p.parse_args()
    P = mp.validated(p, a.module_prefix)
    receipt = json.loads((a.transfer_dir / 'receipt.json').read_text())
    emit_transfer(a.out, receipt, a.core_name, a.core_ns, a.namespace, P)


if __name__ == '__main__':
    main()
