"""Deterministic AIG samples for proposing carry certificates."""
import random

import numpy as np


def sampled(n, gates, columns, cut, size):
    rng = random.Random(901735)
    points = []
    for j in range(size):
        left, right = rng.getrandbits(n), rng.getrandbits(n)
        points.append((left, left & right, left | right)[j % 3])
    mask = (1 << size) - 1
    # Construct bit signatures linearly in sample size before bit packing.
    input_bits = np.array([[(p >> j) & 1 for j in range(n)] for p in points], dtype=np.uint8).T
    signatures = [0] + [int.from_bytes(np.packbits(bits, bitorder='little').tobytes(), 'little')
                        for bits in input_bits]

    def signature(lit):
        return signatures[lit // 2] ^ (mask if lit & 1 else 0)

    for left, right in gates:
        signatures.append(signature(left) & signature(right))

    def values(lit):
        raw = signature(lit).to_bytes((size + 7) // 8, 'little')
        bits = np.unpackbits(np.frombuffer(raw, dtype=np.uint8), bitorder='little')
        return bits[:size].astype(np.int64)

    carries = {0: np.zeros(size, dtype=np.int64)}
    by_column = {}
    for column, lit, coefficient in columns:
        by_column.setdefault(column, []).append((lit, coefficient))
    for column in range(cut):
        total = carries[column].copy()
        for lit, coefficient in by_column.get(column, []):
            total += coefficient * values(lit)
        carries[column + 1] = total // 2
    return signatures, mask, values, carries


def scores(values, terms, size):
    total = np.full(size, terms.get(-1, 0), dtype=np.int64)
    for lit, coefficient in terms.items():
        if lit != -1:
            total += coefficient * values(lit)
    return total
