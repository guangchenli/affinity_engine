#!/usr/bin/env python3
"""Emit the Lean scenario-B transfer and the conditional top theorem.

``cofactorTransfer`` mirrors the ``emit_terminal_bound`` pattern: the original
and the cofactor share the original prefix, so ``prefixDenote`` carries the
original output literal into the cofactor graph, and ``pairSound`` turns the
unsatisfiable transfer root ``good ∧ (origPO ⊕ cofPO)`` into
``good i -> origPO i = cofPO i``.

``multAssuming`` composes that with the cofactor's unconditional
``End2End.mult`` and rewrites the cofactor operand words back to the original
operand words under ``good``, so the right-hand side reads literally as the
original ``bit_k(A(i)*B(i))``.

The condition is handled exactly here: the ``good`` cube is a plain hypothesis,
never threaded into any row alias, carry edge or terminal.
"""
import argparse
import json
from pathlib import Path

from input_spec import lean_operand_word, operand_literals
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


def _operand_bridge(name, base, cof, transfer_ns):
    """A ``good -> cofactorWord = originalWord`` lemma (empty if identical)."""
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


def emit_top(out, order, bit, orig_po, cof_po, namespace, transfer_ns, prefix,
             base_a, base_b, cof_a, cof_b):
    """The conditional top theorem ``multAssuming`` with the original-product RHS."""
    original_product = f'{lean_operand_word(base_a)} * {lean_operand_word(base_b)}'
    bridges = [_operand_bridge('a', base_a, cof_a, transfer_ns),
               _operand_bridge('b', base_b, cof_b, transfer_ns)]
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
