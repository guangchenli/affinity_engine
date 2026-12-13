"""Input sampling for the sparse carry fitter.

The fitter trains on the first ``train`` samples and validates over the whole
set, so the sample set must give both the training slice and the validation
slice independent random inputs.  It mixes edge-case "special" vectors
(all-zero, all-one, each single bit set, each single bit cleared) with random
ones.

That mix breaks down for wide netlists: a 64x64 MAC has ``2n = 256`` primary
inputs, so there are ``2 + 2n = 514`` special vectors, more than the 512-sample
batch.  Building the batch as ``special + random`` (the historical order) then
leaves zero room for random samples and both batches become special-only, which
silently destroys signature deduplication, candidate selection and independent
validation.  ``make_points`` therefore leads with the random samples whenever
the special set cannot fit, keeping every batch randomly covered.
"""
import random


def special_vectors(n):
    """Edge-case input words for an n-input netlist."""
    m = (1 << n) - 1
    return [0, m, *[1 << i for i in range(n)], *[m ^ (1 << i) for i in range(n)]]


def make_points(n, dim, seed):
    """``dim`` edge-case/random words for an n-input netlist.

    Random samples lead the batch when the special vectors alone fill it, so a
    wide netlist still contributes random training and validation coverage.
    """
    rng = random.Random(seed)
    special = special_vectors(n)
    if len(special) >= dim:
        return [rng.getrandbits(n) for _ in range(dim)] + special
    return special + [rng.getrandbits(n) for _ in range(dim - len(special))]
