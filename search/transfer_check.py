#!/usr/bin/env python3
"""Scenario B transfer: one local UNSAT query proving ``good -> origPO = cofPO``.

The cofactor front end (``cofactor.py``) preserves the original gate prefix, so
the original output literal and the cofactor output literal are both valid in
one graph.  This module builds

    root = good ∧ (origPO ⊕ cofPO)

over the generated cofactor graph and discharges it with the ordinary
carry-edge screen (``dimacs`` + ``run_solver``).  Root UNSAT is exactly

    good(i) -> origPO(i) = cofPO(i)

with no guard threaded into any row alias, carry edge or terminal: the entire
condition is handled once, here, at the transfer boundary.
"""
import argparse
import json
from pathlib import Path

from aigio import Builder, read
from carry_edges import run_solver
from certify_sparse_carry import dimacs


def build_query(n, gates, orig_po, cof_po, pi_values):
    """The transfer root, its decomposition and the pair-checker literals.

    ``pi_values`` maps 0-based primary-input indices to 0/1; the ``good`` cube is
    their conjunction.  Returns the builder plus the literals the Lean transfer
    module needs (root, good cube, xor, pair intermediates, endpoints).
    """
    b = Builder(n)
    b.gates = list(gates)
    b.canon = {gate: 2 * (n + i + 1) for i, gate in enumerate(gates)}
    good_lits = [(2 * (p + 1)) ^ (0 if value else 1)
                 for p, value in sorted(pi_values.items())]
    if len(good_lits) == 1:
        good = good_lits[0]
        good_chain = []
    else:
        acc = good_lits[-1]
        good_chain = []
        for lit in reversed(good_lits[:-1]):
            node = b.land(lit, acc)
            good_chain.append((node, lit, acc))
            acc = node
        good = acc
        good_chain.reverse()
    p = b.land(orig_po, cof_po ^ 1)
    q = b.land(orig_po ^ 1, cof_po)
    xor = b.lor(p, q)
    root = b.land(good, xor)
    return b, dict(root=root, good=good, xor=xor, p=p, q=q,
                   orig_po=orig_po, cof_po=cof_po, good_lits=good_lits,
                   good_chain=good_chain)


def screen(n, gates, query, folder, solver, checker, seconds=30, mib=64, conflicts=0, identity=None):
    """Discharge the transfer root; return the receipt dict."""
    folder.mkdir(parents=True, exist_ok=True)
    root = query['root']
    (folder / 'graph.hex').write_text(encode_graph(n, gates, root))
    cnf, live = dimacs(gates, n, root)
    (folder / 'mismatch.cnf').write_text(cnf)
    (folder / 'nodes').write_text(' '.join(str(v - n - 1) for v in live))
    verdict = run_solver(solver, checker, folder, seconds, mib, conflicts)
    receipt = dict(root=root, status=verdict, live_nodes=len(live),
                   good=query['good'], xor=query['xor'], p=query['p'], q=query['q'],
                   orig_po=query['orig_po'], cof_po=query['cof_po'],
                   good_lits=list(query['good_lits']),
                   good_chain=[list(c) for c in query['good_chain']])
    receipt.update(identity or {})
    (folder / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
    return receipt


def encode_graph(n, gates, root):
    """Hex of the gate list carrying ``root`` (all query literals are in it)."""
    b = Builder(n)
    b.gates = list(gates)
    return b.encode([root]).hex()


def transfer(raw_path, cofactor_path, output_index, pi_values, folder,
             solver, checker, conflicts=0, identity=None):
    """Full transfer: read the original PO and the cofactor PO, screen the root."""
    n_orig, _, orig_outputs = read(Path(raw_path))
    n_cof, cof_gates, cof_outputs = read(Path(cofactor_path))
    if n_orig != n_cof:
        raise ValueError('the cofactor changed the primary-input count')
    b, query = build_query(n_cof, cof_gates, orig_outputs[output_index],
                           cof_outputs[output_index], pi_values)
    return screen(n_cof, b.gates, query, Path(folder), solver, checker, conflicts=conflicts,
                  identity=identity)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('raw', type=Path)
    p.add_argument('cofactor', type=Path)
    p.add_argument('--output-index', type=int, default=0)
    p.add_argument('--assume', action='append', default=[], metavar='OP:BIT=VAL')
    p.add_argument('--input-spec', type=Path)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--solver', type=Path, required=True)
    p.add_argument('--checker', type=Path, required=True)
    p.add_argument('--conflicts', type=int, default=5000000)
    a = p.parse_args()
    from input_spec import load_input_spec, legacy_unsigned
    from assumed_spec import forced_pi_values
    spec = load_input_spec(a.input_spec) if a.input_spec else legacy_unsigned(32, 32, 63, a.output_index)
    values = forced_pi_values(spec, a.assume)
    receipt = transfer(a.raw, a.cofactor, a.output_index, values, a.out,
                       a.solver.resolve(), a.checker.resolve(), a.conflicts)
    print(json.dumps({k: receipt[k] for k in ('root', 'status', 'good', 'xor')}, indent=2))
    return 0 if receipt['status'] == 'rup_checked' else 2


if __name__ == '__main__':
    raise SystemExit(main())
