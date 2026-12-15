"""Input sampling for the sparse carry fitter.

``make_points`` returns exactly ``dim`` words.  It mixes edge-case "special"
vectors (all-zero, all-one, each single bit set, each single bit cleared) with
random ones so the fitter's training slice (the first ``train`` samples) and its
validation slice both see boundary cases.

That mix cannot fit for wide netlists: a 64x64 MAC has ``2n = 256`` primary
inputs, so there are ``2 + 2n = 514`` special vectors, more than the 512-word
batch.  There the batch is filled entirely with random words instead -- leading
with random coverage is what keeps the fitter's training and validation slices
independent.  Building the batch as ``special + random`` (the historical order)
left zero random samples and silently broke signature deduplication, candidate
selection and independent validation.
"""
import random


def special_vectors(n):
    """Edge-case input words for an n-input netlist."""
    m = (1 << n) - 1
    return [0, m, *[1 << i for i in range(n)], *[m ^ (1 << i) for i in range(n)]]


def make_points(n, dim, seed):
    """Exactly ``dim`` sample words for an n-input netlist."""
    rng = random.Random(seed)
    special = special_vectors(n)
    if len(special) >= dim:
        return [rng.getrandbits(n) for _ in range(dim)]
    return special + [rng.getrandbits(n) for _ in range(dim - len(special))]
