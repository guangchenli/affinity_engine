#!/usr/bin/env python3
"""Split a saved terminal miter at a raw carry gate and emit Lean replay."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
from random import Random
import shutil

from aigio import read
from carry_edges import run_solver
from certify_sparse_carry import cone, dimacs, gate_cofactors
from booth_candidates import signed_eval
from emit_booth_math import array, ast, gates_builder
from emit_screened_lrat import check_artifact
import nocert


MAX_PINS = 12


def split_carry(builder, raw, expected, cut):
    """Cofactor just the raw output, retaining the original reference cone."""
    when_zero, when_one, pins = gate_cofactors(builder, raw, cut)
    propagates = builder.lxor(when_zero, when_one)
    mismatch_at_zero = builder.lxor(when_zero, expected)
    masked = builder.land(propagates ^ 1, mismatch_at_zero)
    active = builder.land(propagates, builder.lxor(cut & ~1, mismatch_at_zero))
    if expected > 1:
        pins = sorted(set(pins) | {expected & ~1})
    return pins, (masked, active), propagates


def choose_cut(n, gates, raw, expected, miter):
    """Follow the largest raw fanin and rank cuts by screened cone savings."""
    support = [0] * (n + len(gates) + 1)
    for node in cone(gates, n, raw):
        x, y = gates[node - n - 1]
        support[node] = support[x // 2] | support[y // 2] | (1 << (node - n - 1))
    original_size = len(cone(gates, n, miter))
    samples = 512
    rng = Random(726)
    inputs = [rng.getrandbits(samples) for _ in range(n)]
    mask = (1 << samples) - 1
    ranked = []
    node = raw // 2
    for _ in range(2 * MAX_PINS):
        if node <= n:
            break
        x, y = gates[node - n - 1]
        node = max((x // 2, y // 2), key=lambda v: (support[v].bit_count(), v))
        if node <= n:
            break
        cut = 2 * node
        builder = gates_builder(n, gates)
        pins, (masked, _), propagates = split_carry(builder, raw, expected, cut)
        if len(pins) > MAX_PINS:
            continue
        savings = original_size - len(cone(builder.gates, n, masked))
        if savings <= 0:
            continue
        values = signed_eval(n, builder.gates, inputs, mask)
        stops = values[propagates // 2] ^ (mask if propagates % 2 == 0 else 0)
        ranked.append((savings * stops.bit_count(), savings, -len(pins), cut))
    if not ranked or max(ranked)[0] == 0:
        raise ValueError('No automatically selected raw cut reduces the masked cone')
    return max(ranked)[-1]


def emit_lean(out, builder, pins, roots, propagates, raw, expected, output_index, proof_modules):
    lits = (raw, expected, *roots, propagates)
    names = ('raw', 'expected', 'masked', 'active', 'propagates')
    forms = []
    bindings = []
    for name, lit in zip(names, lits):
        body, _ = ast(builder.n, builder.gates, pins, lit, budget=[512])
        forms.append(f'private def {name}Expr : Expr := {body}')
        bindings.append(f'  have {name}Bind := verifySound G pins i {name}Expr {lit} (by native_decide)')

    imports = '\n'.join(f'import {module}' for module in proof_modules.values())
    branch_proofs = []
    assumptions = []
    for name, lit in zip(names[2:], roots):
        if name in proof_modules:
            module = f'AffinityEngine.{proof_modules[name]}'
            branch_proofs.append(f'''  have {name}False : G.denote i {lit} = false :=
    (prefixDenote (show prefixCheck G {module}.graph = true by native_decide)
      i {lit} (by native_decide)).trans ({module}.rootFalse i)''')
        else:
            assumptions.append(f'    ({name}False : G.denote i {lit} = false)')

    masked_theorem = ''
    if 'masked' in proof_modules and 'active' not in proof_modules:
        masked_theorem = f'''
theorem agreesWhenMasked (i : Nat → Bool) (stops : G.denote i {propagates} = false) :
    source.outputs[{output_index}]?.map (source.denote i) = some (G.denote i {expected}) :=
  closes i ((partition i).2 stops)
'''
    (out / 'TerminalSplit.lean').write_text(f'''import FiniteMux
{imports}
open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.FiniteMux
namespace AffinityEngine.TerminalSplit
set_option maxHeartbeats 0
set_option maxRecDepth 100000

opaque source : Aig := fromFile (include_str "raw.hex") #[] #[]
opaque G : Aig := fromFile (include_str "split.hex") #[] #[]
private def pins : Array Nat := {array(pins)}
{chr(10).join(forms)}

private def partitions (env : Nat → Bool) : Bool :=
  ((rawExpr.eval env != expectedExpr.eval env) == (maskedExpr.eval env || activeExpr.eval env)) &&
    (!activeExpr.eval env || propagatesExpr.eval env)

theorem partition (i : Nat → Bool) :
    ((G.denote i {raw} != G.denote i {expected}) =
      (G.denote i {roots[0]} || G.denote i {roots[1]})) ∧
    (G.denote i {propagates} = false → G.denote i {roots[1]} = false) := by
  let bits := pins.toList.map (G.denote i)
  have len : bits.length = pins.size := by simp [bits]
  have member : bits ∈ allBits pins.size := len ▸ enumerate bits
  have checks : (allBits pins.size).all (fun xs => partitions (lookup xs)) = true :=
    by native_decide
  have value : lookup bits = (fun j => G.denote i (pins[j]?.getD 0)) := by
    funext j
    simp only [bits,lookup,List.getElem?_map,Array.getElem?_toList]
    cases pins[j]? <;> simp [Aig.denote_zero]
  have H := List.all_eq_true.mp checks bits member
  rw [value] at H
  unfold partitions at H
{chr(10).join(bindings)}
  rw [rawBind, expectedBind, maskedBind, activeBind, propagatesBind] at H
  simp only [Bool.and_eq_true, beq_iff_eq] at H
  exact ⟨H.1, fun h => by simpa [h] using H.2⟩

theorem closes (i : Nat → Bool)
{chr(10).join(assumptions)}
    : source.outputs[{output_index}]?.map (source.denote i) = some (G.denote i {expected}) := by
{chr(10).join(branch_proofs)}
  have H := (partition i).1
  rw [maskedFalse, activeFalse] at H
  have eq : G.denote i {raw} = G.denote i {expected} := by
    cases a : G.denote i {raw} <;> cases b : G.denote i {expected} <;> simp_all
  have selected : source.outputs[{output_index}]? = some {raw} := by native_decide
  rw [selected]
  exact congrArg some ((prefixDenote (show prefixCheck source G = true by native_decide)
    i {raw} (by native_decide)).trans eq)

{masked_theorem}
#print axioms closes
end AffinityEngine.TerminalSplit
''')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('raw', type=Path)
    parser.add_argument('attempt', type=Path, help='saved terminal candidate directory')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--cut-literal', type=int,
                        help='raw AND literal to probe (default: select from the output cone)')
    parser.add_argument('--solver', type=Path, default=shutil.which('cadical'))
    parser.add_argument('--checker', type=Path, default=Path(__file__).with_name('screen_rup.py'))
    parser.add_argument('--seconds', type=int, default=16)
    parser.add_argument('--conflicts', type=int, default=5000000, help='cap CaDiCaL conflicts per query instead of time (default 5000000)')
    args = parser.parse_args()
    out = args.out.resolve()
    if not out.is_relative_to('/tmp') or args.seconds <= 0 or args.solver is None or nocert.enabled():
        parser.error('use a fresh /tmp directory, a positive time limit and a certified solver run')

    nr, raw_gates, outputs = read(args.raw)
    source = args.raw.read_bytes()
    attempt = json.loads((args.attempt / 'receipt.json').read_text())
    index = attempt['output_index']
    raw, expected = attempt['orig'], attempt['expected']
    if not (0 <= index < len(outputs) and outputs[index] == raw
            and attempt['source'] == sha256(source).hexdigest()):
        parser.error('terminal receipt does not identify the selected raw output')
    cut = args.cut_literal
    if cut is not None and not 2 * nr < cut < 2 * (nr + len(raw_gates) + 1):
        parser.error('cut literal must refer to an internal raw gate')

    out.mkdir()
    (out / 'raw.hex').write_text(source.hex())
    terminal = out / 'terminal.aig'
    terminal.write_bytes(bytes.fromhex((args.attempt / 'graph.hex').read_text()))
    n, gates, roots = read(terminal)
    if n != nr or gates[:len(raw_gates)] != raw_gates or roots != [attempt['root']]:
        parser.error('terminal graph does not match the raw prefix and recorded miter')
    if not 0 <= expected < 2 * (n + len(gates) + 1):
        parser.error('terminal result literal is outside its AIG')

    builder = gates_builder(n, gates)
    if builder.lxor(raw, expected) != roots[0]:
        parser.error('terminal miter does not compare the recorded outputs')
    try:
        if cut is None:
            cut = choose_cut(n, gates, raw, expected, roots[0])
        pins, branches, propagates = split_carry(builder, raw, expected, cut)
    except ValueError as exc:
        parser.error(str(exc))
    if len(pins) > MAX_PINS:
        parser.error('selected cut exceeds the local truth-table budget')
    graph = builder.encode(list(branches)).hex()
    (out / 'split.hex').write_text(graph)

    def check(job):
        name, root = job
        folder = out / name
        folder.mkdir()
        cnf, live = dimacs(builder.gates, n, root)
        (folder / 'mismatch.cnf').write_text(cnf)
        (folder / 'nodes').write_text(' '.join(str(v - n - 1) for v in live))
        (folder / 'graph.hex').write_text(graph)
        status = run_solver(args.solver.resolve(), args.checker.resolve(), folder, args.seconds, 32, args.conflicts)
        result = dict(root=root, status=status, live_ands=len(live))
        (folder / 'receipt.json').write_text(json.dumps(result) + '\n')
        module = check_artifact(folder, out, out / 'raw.hex')
        return name, result, module

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(check, zip(('masked', 'active'), branches)))
    modules = {name: module.stem for name, _, module in results if module is not None}
    emit_lean(out, builder, pins, branches, propagates, raw, expected, index, modules)
    summary = dict(cut_literal=cut & ~1, cut_selected_automatically=args.cut_literal is None,
                   free_pins=pins, propagates=propagates,
                   original_live_ands=len(cone(gates, n, roots[0])),
                   all_branches_rup_checked=len(modules) == len(branches),
                   branches={name: result for name, result, _ in results})
    (out / 'result.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
