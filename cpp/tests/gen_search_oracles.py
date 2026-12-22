#!/usr/bin/env python3
"""Regenerate the golden oracles for the C++ carry-search core (M5 P2).

The oracles are the *Python* reference outputs for the deterministic parts of
the M5 P2.1 checkpoints: ``linear``/``bounds``/``lin_offset``, the carry-edge
range claim (``delta`` + the criterion ``0 <= T < (width_b+1)*D - width_a``),
the beam ``Rewriter.limit`` trace, and the terminal selection.  They are frozen
into tests/schema/golden/search_edge.json and replayed by the C++ binary
cpp/tests/search_golden.cpp via CTest, so the differential works without Python.

Run:  PYTHONPATH=search python3 cpp/tests/gen_search_oracles.py OUT.json
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'search'))

from carry_edges import (  # noqa: E402
    Carry, Rewriter, bounds, carry_groups, delta, lin_offset, linear)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'search'))
from carry_refine import cubes, implied, substitute  # noqa: E402
from carry_edges import conjunction_leaves  # noqa: E402
from carry_samples import sampled  # noqa: E402
from carry_recovery import probe_cuts, relax_exact_candidates  # noqa: E402


def row_to_pairs(row):
    return [[int(l), int(c)] for l, c in sorted(row.items())]


def build_bank():
    """A small, deterministic rule bank exercised by the beam search.

    Each rule is a locally valid affine identity over its leaves (verified by
    the truth table in recheck); the bank mixes width-2 and width-3 rules so the
    search has to choose between competing rewrites.
    """
    # leaves are AIG literals (even); rows reference gate literals.
    # x + y - 2*(x&y) - (x^y) = 0  (half-adder identity), leaves {2,4}
    rules = [
        {'row': [[6, 1], [2, -1], [4, -1], [8, 1]], 'leaves': [2, 4]},
        {'row': [[2, 1], [4, 1], [6, -2], [8, -1]], 'leaves': [2, 4]},
        {'row': [[2, 2], [4, 2], [10, -2]], 'leaves': [2, 4, 6]},
        {'row': [[12, 1], [8, 1], [10, 1], [14, -1]], 'leaves': [8, 10]},
    ]
    return rules


def main():
    out = Path(sys.argv[1])
    bank = build_bank()

    # ---- linear / bounds / offset -----------------------------------------
    linear_cases = []
    term_lists = [
        [[-1, 5], [2, 3], [4, -2]],
        [[1, 4], [3, 2], [-1, -1]],
        [[6, 1], [6, 1], [0, 9], [2, -1]],
        [[5, 1], [7, -3]],
    ]
    for terms in term_lists:
        row = linear(terms)
        lo, hi = bounds(row)
        linear_cases.append({
            'terms': terms,
            'linear': {str(k): int(v) for k, v in sorted(row.items())},
            'offset': int(lin_offset(row)),
            'bounds': [int(lo), int(hi)],
        })

    # ---- delta / carry-edge range -----------------------------------------
    edge_cases = []
    for src_cut, dst_cut, sw, dw, off_s, off_d, terms_s, terms_d in [
        (0, 5, 0, 0, 0, 0, [], []),
        (0, 6, 0, 1, 0, 0, [], [[6, 1]]),
        (3, 8, 0, 0, 2, 1, [[2, -1]], []),
    ]:
        src = Carry(src_cut, off_s, sw, tuple(terms_s))
        dst = Carry(dst_cut, off_d, dw, tuple(terms_d))
        columns = [[w, 2 * (w + 1), 1] for w in range(src_cut, dst_cut)]
        target = delta(src, dst, columns)
        D = 1 << (dst_cut - src_cut)
        lim = (dw + 1) * D - sw
        lo, hi = bounds(target)
        edge_cases.append({
            'source': src.encode(),
            'dest': dst.encode(),
            'columns': columns,
            'denominator': int(D),
            'limit': int(lim),
            'target': {str(k): int(v) for k, v in sorted(target.items())},
            'bounds': [int(lo), int(hi)],
            'arithmetic_lower': lo >= 0,
            'arithmetic_upper': hi < lim,
        })

    # ---- beam rewriter trace ----------------------------------------------
    limit_cases = []
    rw = Rewriter(bank)
    for t, threshold, side in [
        ({2: 4, 4: -2}, 0, 'lower'),
        ({2: 6, 4: 2}, 0, 'lower'),
        ({2: -3, 4: -3}, 4, 'upper'),
        ({2: 2, 4: 2, 6: -1}, 0, 'lower'),
    ]:
        reduced, trace = rw.limit(t, threshold, side, width=16, depth=10, actions=16, max_scale=8)
        limit_cases.append({
            'bank': bank,
            'row': {str(k): int(v) for k, v in t.items()},
            'threshold': threshold,
            'side': side,
            'width': 16,
            'depth': 10,
            'actions': 16,
            'max_scale': 8,
            'reduced': {str(k): int(v) for k, v in sorted(reduced.items())},
            'trace': [[int(j), int(c)] for j, c in trace],
        })
    # Deeper, tie-prone cases: seeded rows that force a multi-step beam and
    # exercise the deterministic order on equal-rank states (M5 P2.2: record the
    # tie order).  Keep Python's output; the C++ must reproduce it exactly.
    import random as _random
    rng = _random.Random(20261221)
    deep = 0
    attempts = 0
    while deep < 6 and attempts < 4000:
        attempts += 1
        n_terms = rng.randint(2, 4)
        row = {}
        for _ in range(n_terms):
            lit = 2 * rng.randint(1, 7)
            row[lit] = row.get(lit, 0) + rng.choice([-4, -3, -2, -1, 1, 2, 3, 4])
        row = {k: v for k, v in row.items() if v}
        if not row:
            continue
        side = rng.choice(['lower', 'upper'])
        threshold = rng.choice([0, 1, 2, 4, 8, 12])
        reduced, trace = rw.limit(row, threshold, side, width=10, depth=12, actions=10, max_scale=8)
        if len(trace) >= 2:
            limit_cases.append({
                'bank': bank,
                'row': {str(k): int(v) for k, v in row.items()},
                'threshold': threshold,
                'side': side,
                'width': 10,
                'depth': 12,
                'actions': 10,
                'max_scale': 8,
                'reduced': {str(k): int(v) for k, v in sorted(reduced.items())},
                'trace': [[int(j), int(c)] for j, c in trace],
            })
            deep += 1

    # ---- terminal selection (check_terminal) ------------------------------
    terminal_cases = []
    product_cut = 63
    states = [
        {'cut': 51, 'width': 0, 'offset': 3, 'terms': []},
        {'cut': 50, 'width': 0, 'offset': 0, 'terms': []},
        {'cut': 62, 'width': 1, 'offset': 0, 'terms': []},
        {'cut': 48, 'width': 0, 'offset': 1, 'terms': []},
    ]
    exact = [r for r in states if r['cut'] <= product_cut and r['width'] == 0]
    candidates = sorted((r for r in exact if product_cut - r['cut'] < 13), key=lambda r: -r['cut'])[:3]
    terminal_cases.append({
        'product': {'cut': product_cut, 'width': 0, 'offset': 0, 'terms': []},
        'states': states,
        'window': 13,
        'candidates': candidates,
        'reason': None if candidates else (
            'no_exact_carry_in_terminal_window' if exact else 'no_certified_exact_terminal_carry'),
        'highest_exact_cut': max((r['cut'] for r in exact), default=None),
    })
    terminal_cases.append({
        'product': {'cut': 63, 'width': 0, 'offset': 0, 'terms': []},
        'states': [{'cut': 63, 'width': 1, 'offset': 0, 'terms': []}],
        'window': 13,
        'candidates': [],
        'reason': 'no_certified_exact_terminal_carry',
        'highest_exact_cut': None,
    })

    doc = {
        'linear': linear_cases,
        'edges': edge_cases,
        'limits': limit_cases,
        'terminals': terminal_cases,
    }

    # ---- sampling (carry_sampling.special_vectors / make_points) -----------
    from carry_sampling import special_vectors
    sampling_cases = [
        {'n': 1, 'special': special_vectors(1)},
        {'n': 8, 'special': special_vectors(8)},
        # A narrow batch leads with the special vectors; the random tail uses a
        # different generator in each language, so only the prefix is pinned.
        {'n': 8, 'dim': 512, 'seed': 1, 'special_count': len(special_vectors(8))},
    ]
    doc['sampling'] = sampling_cases

    # ---- cofactor / transfer (cofactor.build_cofactor, transfer_check.build_query)
    from aigio import Builder
    from cofactor import build_cofactor
    from transfer_check import build_query
    builder = Builder(3)
    g01 = builder.land(2, 4)
    g12 = builder.land(4, 6)
    top = builder.land(g01, g12)
    gates = [list(g) for g in builder.gates]
    outputs = [top]
    pi_values = {0: 0, 2: 1}
    cof_gates, cof_outputs = build_cofactor(3, [tuple(g) for g in builder.gates], outputs, pi_values)
    _, q = build_query(3, cof_gates, outputs[0], cof_outputs[0], pi_values)
    doc['cofactor'] = {
        'n': 3,
        'gates': gates,
        'outputs': outputs,
        'pi_values': {str(k): v for k, v in pi_values.items()},
        'cofactor_gates': [list(g) for g in cof_gates],
        'cofactor_outputs': cof_outputs,
        'query': {'root': q['root'], 'good': q['good'], 'xor': q['xor'],
                  'p': q['p'], 'q': q['q'], 'orig_po': q['orig_po'], 'cof_po': q['cof_po'],
                  'good_lits': q['good_lits'], 'good_chain': [list(c) for c in q['good_chain']]},
    }

    # ---- carry_refine: conjunction_leaves / implied / substitute -----------
    from aigio import Builder  # noqa: E402
    b = Builder(4)
    g01 = b.land(2, 4)
    g12 = b.land(4, 6)
    g23 = b.lor(6, g01)         # a propagated carry-ish signal
    top = b.land(g12, g23)
    gates = [list(pair) for pair in b.gates]
    cut_leaves = []
    for literal in (top, top ^ 1, g23, g23 ^ 1):
        for limit in (2, 8, 200):
            cut_leaves.append({
                'n': 4, 'gates': gates, 'literal': literal, 'limit': limit,
                'leaves': list(conjunction_leaves(4, [tuple(x) for x in gates], literal, limit)),
            })
    implied_cases = []
    for literal in (top, g23, g01):
        values, reasons, conflict = implied([tuple(x) for x in gates], 4, literal)
        implied_cases.append({
            'n': 4, 'gates': gates, 'literal': literal,
            'values': {str(k): int(v) for k, v in sorted(values.items())},
            'trail': [int(v) for v, _ in reasons], 'conflict': bool(conflict),
        })
    substitute_cases = []
    for known in ({g01 // 2: 0}, {g01 // 2: 1, g23 // 2: 1}, {}, {g12 // 2: 0, g01 // 2: 1}):
        a = {g01: 2, g23: -3, 6: 1, -1: 5}
        new, uses = substitute(a, known)
        substitute_cases.append({
            'row': sorted((int(k), int(v)) for k, v in a.items()),
            'known': {str(k): int(v) for k, v in known.items()},
            'result': sorted((int(k), int(v)) for k, v in new.items()),
            'uses': [[int(l), int(v)] for l, v in uses],
        })

    # ---- carry_refine: cubes (fixed signatures, decoupled from the RNG) ----
    sample_builder = Builder(3)
    n0 = sample_builder.land(2, 4)
    n1 = sample_builder.land(4, 6)
    n2 = sample_builder.land(n0, 6)
    n3 = sample_builder.lor(n1, n2)
    sgates = [list(pair) for pair in sample_builder.gates]
    size = 64
    signatures, mask, *_ = sampled(3, [tuple(x) for x in sgates], [], 0, size)
    sig_hex = [int(s).to_bytes((size + 7) // 8, 'little').hex() for s in signatures]
    full = (1 << size) - 1
    wanted = int(signatures[7])           # node 7 is one; its own signature separates it
    wrong = full ^ wanted                 # node 7 is zero
    nodes = [4, 5, 6, 7]  # the gate nodes actually present (n=3, 4 gates)
    cube_cases = [{
        'n': 3, 'gates': sgates, 'size': size, 'mask': int(mask).to_bytes((size + 7) // 8, 'little').hex(),
        'signatures': sig_hex,
        'wanted': wanted.to_bytes((size + 7) // 8, 'little').hex(),
        'wrong': wrong.to_bytes((size + 7) // 8, 'little').hex(),
        'nodes': nodes, 'beam': 8,
        'expected': [list(q) for q in cubes(signatures, (1 << size) - 1, 3,
                                            [tuple(x) for x in sgates], wanted, wrong, nodes, 8)],
    }]

    doc['cut_leaves'] = cut_leaves
    doc['implied'] = implied_cases
    doc['substitute'] = substitute_cases
    doc['cubes'] = cube_cases

    # ---- carry_recovery: probe_cuts / relax_exact_candidates ---------------
    probe = []
    for cuts, target, probed in [([10, 14], 63, set()), ([10], 12, set()),
                                 ([29], 63, {40, 48}), ([29, 36], 63, {12})]:
        probe.append({
            'states': cuts, 'target': target, 'probed': sorted(probed),
            'expected': probe_cuts([{'cut': k} for k in cuts], target, set(probed)),
        })
    doc['probe_cuts'] = probe

    relax_builder = Builder(3)
    relax_shallow = relax_builder.land(2, 4)
    relax_deep = relax_builder.land(relax_shallow, 6)
    relax_gates = [list(pair) for pair in relax_builder.gates]
    import tempfile
    relax_cases = []
    with tempfile.TemporaryDirectory() as folder:
        relax_raw = Path(folder) / 'relax_input.aig'
        relax_raw.write_bytes(relax_builder.encode([relax_deep]))
        for coefficient in (-1, 1):
            exact = [dict(cut=24, offset=3, terms=[[relax_shallow, -1], [relax_deep, coefficient]])]
            states = [dict(cut=8)]
            relax_cases.append({
                'n': 3, 'gates': relax_gates, 'exact': exact, 'states': [8],
                'expected': relax_exact_candidates(relax_raw, exact, states),
            })
    doc['relax'] = relax_cases

    out.write_text(json.dumps(doc, indent=2, sort_keys=True) + '\n')
    print(f'wrote {out}')


if __name__ == '__main__':
    main()
