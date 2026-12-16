"""Structural zero-carry bound for a normalized multiplier frontier.

A candidate carry out of a column prefix is provable -- not merely sampled --
whenever the total lower-column weight cannot reach the next power of two.
"""


def prefix_weight(terms, k):
    """Total column weight strictly below cut ``k`` in a normalized frontier."""
    return sum(c << w for w, l, c in terms if w < k)


def prefix_carry_is_zero(terms, k):
    """True when the carry out of the first ``k`` columns is identically zero.

    Every product literal in a normalized frontier is Boolean, so the column
    sum below cut ``k`` is at most ``prefix_weight(terms, k)``. A carry needs a
    full ``2**k``, so a strictly smaller prefix weight forces it to zero for all
    inputs. This is a sound structural fact, unlike a sample-only alias.
    """
    return prefix_weight(terms, k) < (1 << k)
