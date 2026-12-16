#!/usr/bin/env python3
"""Bounded functional compressor recovery for resynthesized multipliers.

Aggressive AIG rewriting (ABC's ``rewrite -z`` in particular) can reassociate
partial products so that a carry literal's structural cone no longer terminates
at the two/three partial products it belongs to. The affine extractor then finds
none of the initial half/full-adder cuts and the structural peel stalls, even
though the arithmetic identities remain valid.

This module recovers those identities without trusting simulation as evidence:

1. enumerate pairs and triples of same-column partial products ``a_j & b_k``;
2. locate candidate sum/carry literals by 256-bit simulation signature;
3. expand their cones to the operand primary inputs;
4. exhaustively verify the full-adder relation over at most six leaves with the
   shared truth-table checker ``peel_miter.verify_step``.

Simulation only proposes candidates; the truth table proves them. The verified
rules are written in the same ``{"row": ..., "leaves": ...}`` format the affine
extractor emits, so they can be appended to any rule bank the compressor peel
reads. This is defined for the ``simple`` reference model (direct partial
products); other models keep their own partial-product geometry.
"""
import argparse
import itertools
import json
import random
from collections import defaultdict
from pathlib import Path

from aigio import read
from booth_candidates import signed_eval
from column_peel import orient
from peel_miter import verify_step
from input_spec import InputSpec, load_input_spec

SIM_BITS = 256
SIM_SEED = 4913
MAX_LEAVES = 6


def _linear(terms):
    """Normalize complemented literals out of a signed affine row."""
    from carry_edges import linear
    return linear(terms)


def operand_products(spec, n, gates):
    """Column -> list of ``a_j & b_k`` AND-gate literals for the simple model."""
    canon = {tuple(sorted((x, y), reverse=True)): 2 * (n + i + 1)
             for i, (x, y) in enumerate(gates)}
    products = defaultdict(list)
    for j, av in enumerate(spec.a.bits):
        for k, bv in enumerate(spec.b.bits):
            a, b = av.literal(), bv.literal()
            if min(a, b) > 1:
                lit = canon.get(tuple(sorted((a, b), reverse=True)))
                if lit:
                    products[j + k].append(lit)
    return products


def _supports(n, gates):
    """Primary-input support of every literal (indexed by gate number)."""
    sup = [set()] + [{2 * j} for j in range(1, n + 1)]
    for i, (a, b) in enumerate(gates, n + 1):
        sup.append(sup[a // 2] | sup[b // 2])
    return sup


def recover(spec, n, gates, max_leaves=MAX_LEAVES):
    """Verified direct partial-product full/half-adder identities.

    Returns a list of ``{"row": [[lit, coefficient], ...], "leaves": [lits]}``
    rules; the same shape as the affine extractor's JSONL output.
    """
    if not gates or spec.a is None or spec.b is None:
        return []
    products = operand_products(spec, n, gates)
    if not products:
        return []
    rng = random.Random(SIM_SEED)
    mask = (1 << SIM_BITS) - 1
    values = signed_eval(n, gates, [rng.getrandbits(SIM_BITS) for _ in range(n)], mask)
    sup = _supports(n, gates)
    by_signature = defaultdict(list)
    for i, _ in enumerate(gates, n + 1):
        if len(sup[i]) <= max_leaves:
            by_signature[values[i]].append(2 * i)
            by_signature[values[i] ^ mask].append(2 * i + 1)
    seen = set()
    rules = []
    for column, literals in products.items():
        for size in (2, 3):
            for ins in itertools.combinations(literals, size):
                a, b, c = ([values[t // 2] for t in ins] + [0])[:3]
                for sm in by_signature.get(a ^ b ^ c, ()):
                    for co in by_signature.get((a & b) | (b & c) | (c & a), ()):
                        leaves = sorted(set().union(*(sup[x // 2]
                                                    for x in ins + (sm, co))))
                        if len(leaves) > max_leaves or not leaves:
                            continue
                        if min(sm & ~1, co & ~1) <= max(ins):
                            continue
                        row = sorted(_linear([(x, -1) for x in ins] +
                                             [(sm, 1), (co, 2)]).items())
                        key = (tuple(sorted(ins)), sm, co)
                        if key in seen:
                            continue
                        record = {'row': row, 'leaves': leaves}
                        if (tuple(sorted(ins)), (sm, co)) not in orient(record):
                            continue
                        try:
                            verify_step(gates, n, {'consumed': ins, 'sum': sm,
                                                   'carry': co, 'column': column}, record)
                        except AssertionError:
                            continue
                        seen.add(key)
                        rules.append(record)
    return rules


def write_rules(rules, path):
    path.write_text(''.join(json.dumps(r) + '\n' for r in rules))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('aig', type=Path)
    p.add_argument('--input-spec', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--max-leaves', type=int, default=MAX_LEAVES)
    a = p.parse_args()
    n, gates, _ = read(a.aig)
    spec = load_input_spec(a.input_spec).validate(pi_count=n)
    rules = recover(spec, n, gates, a.max_leaves)
    write_rules(rules, a.out)
    print(f'recovered {len(rules)} compressor identities')


if __name__ == '__main__':
    main()
