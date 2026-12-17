#!/usr/bin/env python3
"""Emit the Lean scenario-B transfer and the conditional top theorem.

``cofactorTransfer`` mirrors the ``emit_terminal_bound`` pattern: the original
and the cofactor share the original prefix, so ``prefixDenote`` carries the
original output literal into the cofactor graph, and ``pairSound`` turns the
unsatisfiable transfer root ``good ∧ (origPO ⊕ cofPO)`` into
``good i -> origPO i = cofPO i``.  ``multAssuming`` then composes that with the
cofactor's unconditional ``End2End.mult``.

The condition is handled exactly here: the ``good`` cube is a plain hypothesis
of the transfer theorem, never threaded into any row alias, carry edge or
terminal.
"""
import argparse
import json
from pathlib import Path

import module_prefix as mp


def emit_transfer(out, receipt, core_name, core_ns, namespace, prefix=''):
    """The ``good -> origPO = cofPO`` transfer module (imports the LRAT core)."""
    good = receipt['good']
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
def good (i : Nat → Bool) : Bool := graph.denote i {good}
theorem cofactorTransfer (i : Nat → Bool) (h : good i = true) :
    source.denote i {receipt['orig_po']} = graph.denote i {receipt['cof_po']} := by
  have hg : graph.denote i {good} = true := by simpa only [good] using h
  have hx : graph.denote i {receipt['xor']} = false := by
    have had := andValue graph {receipt['root']} {good} {receipt['xor']} (by native_decide) i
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


def emit_top(out, order, bit, orig_po, cof_po, namespace, transfer_ns, prefix=''):
    """The conditional top theorem ``multAssuming`` composing transfer + End2End."""
    src = mp.dest(out, 'End2EndAssuming', prefix)
    src.write_text(f'''import {mp.module_name('CofactorTransfer', prefix)}
import {mp.module_name('End2End', prefix)}
import {mp.module_name('WeightedChain', prefix)}
import {mp.module_name('InputSpec', prefix)}
open PacSat AffinityEngine.Original
namespace {namespace}
set_option maxHeartbeats 0
set_option maxRecDepth 100000
abbrev source : Aig := {transfer_ns}.source
abbrev cofactor : Aig := AffinityEngine.WeightedChain.source
abbrev graph : Aig := {transfer_ns}.graph
theorem cofPrefix : prefixCheck cofactor graph = true := by native_decide
private theorem cofactorEnd (i : Nat → Bool) :
    cofactor.denote i {cof_po} = decide ((AffinityEngine.InputSpec.product i / {1 << bit}) % 2 = 1) := by
  have E := AffinityEngine.End2End.mult i
  rw [show cofactor.outputs[{order}]? = some {cof_po} by native_decide] at E
  simpa only [Option.map_some, Option.some.injEq] using E
theorem multAssuming (i : Nat → Bool) (h : {transfer_ns}.good i = true) :
    (source.outputs[{order}]?).map (source.denote i) =
      some (decide ((AffinityEngine.InputSpec.product i / {1 << bit}) % 2 = 1)) := by
  rw [show source.outputs[{order}]? = some {orig_po} by native_decide]
  simp only [Option.map_some, Option.some.injEq]
  rw [{transfer_ns}.cofactorTransfer i h]
  rw [← prefixDenote cofPrefix i {cof_po} (by native_decide)]
  exact cofactorEnd i
#print axioms multAssuming
end {namespace}
''')
    return src
