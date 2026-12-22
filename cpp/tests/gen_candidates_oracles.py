#!/usr/bin/env python3
"""Regenerate the M5 G candidate-discovery golden oracle.

The oracle freezes the *Python* reference for the two deterministic primitives
the C++ port must reproduce byte-for-byte: the CPython ``random.Random``
``getrandbits`` sequence (so both fitters sample the same training/validation
vectors) and the structural zero-carry bound (``carry_bound.prefix_carry_is_zero``).
It is replayed by ``cpp/tests/candidates_golden.cpp`` via CTest.

Run:  PYTHONPATH=search python3 cpp/tests/gen_candidates_oracles.py OUT.json
"""
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'search'))

from carry_bound import prefix_carry_is_zero, prefix_weight  # noqa: E402


def main():
    out = Path(sys.argv[1])

    rng_cases = []
    for seed, nbits in [(0, 8), (1, 8), (190917, 256), (923106, 256),
                        (901735, 64), (171912, 256), (819417, 256),
                        (20261221, 64), (7, 1)]:
        rng = random.Random(seed)
        rng_cases.append({
            'seed': seed,
            'bits': nbits,
            'values': [rng.getrandbits(nbits) for _ in range(6)],
        })

    fixtures = [([(0, 2, 1), (1, 4, 1)], 1), ([(0, 2, 2)], 1), ([(2, 6, 3)], 3)]
    rr = random.Random(20261216)
    for _ in range(60):
        width = rr.randint(2, 7)
        terms = [(rr.randrange(width), rr.randrange(2, 6), rr.randint(1, 3))
                 for _ in range(rr.randint(0, 6))]
        fixtures.append((terms, rr.randrange(1, width)))
    prefix_cases = []
    for terms, cut in fixtures:
        prefix_cases.append({
            'terms': [[w, l, c] for w, l, c in terms],
            'cut': cut,
            'weight': prefix_weight(terms, cut),
            'expected': prefix_carry_is_zero(terms, cut),
        })

    out.write_text(json.dumps({'pyrandom': rng_cases, 'prefix_bound': prefix_cases},
                              indent=2, sort_keys=True) + '\n')
    print(f'wrote {out}')


if __name__ == '__main__':
    main()
