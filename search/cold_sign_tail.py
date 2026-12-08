"""Canonicalize two's-complement sign extensions modulo the observed output width."""
def tail_terms(sign, first, width, fold):
    """Return (column, literal) terms and a constant offset modulo 2**width."""
    if not sign or first >= width:
        return [], 0
    if fold:
        return [(first, sign ^ 1)], -(1 << first)
    return [(c, sign) for c in range(first, width)], 0

def constant_terms(offset, width):
    assert width >= 0
    offset %= 1 << width
    return [(c, 1) for c in range(width) if (offset >> c) & 1]

def test():
    for width in range(1, 12):
        for first in range(width + 1):
            for v in (0, 1):
                def calc(terms, const):
                    env = {0:0, 1:1, 2:v, 3:1-v}
                    return (sum(env[l] << c for c,l in terms)+const) % (1<<width)
                assert calc(*tail_terms(2, first, width, True)) == calc(*tail_terms(2, first, width, False))
    assert len(constant_terms(-8,6)) == 3

if __name__ == '__main__':
    test()


def signed_pow2(value):
    """NAF digits for an integer. Opposite signs use complemented AIG edges."""
    ds = []
    k = 0
    while value:
        if value & 1:
            d = 2 - (value % 4)
            ds.append((k, d))
            value -= d
        value //= 2
        k += 1
    return ds


def normalize_weighted_frontier(counts, width):
    """Group both polarities into one modular coefficient per AIG variable."""
    from collections import Counter
    modulus = 1 << width
    coeff = Counter()
    offset = 0
    for (col, lit), m in counts.items():
        assert 0 <= col < width and lit >= 0 and m >= 0
        w = m << col
        if lit & 1:
            offset += w
            coeff[lit ^ 1] -= w
        else:
            coeff[lit] += w
    new = Counter()
    for v, c in sorted(coeff.items()):
        if v == 0:
            continue
        c %= modulus
        if 2*c >= modulus:
            c -= modulus
        ds = signed_pow2(c)
        assert sum(d << k for k,d in ds) == c
        for col, d in ds:
            if col < width:
                new[col, v ^ (d == -1)] += 1
                if d == -1:
                    offset -= 1 << col
    for term in constant_terms(offset,width):
        new[term] += 1
    return new


def modular_signature(counts, width):
    """Canonical offset and nonzero variable coefficients, checked independently."""
    from collections import defaultdict
    coeff = defaultdict(int)
    const = 0
    modulus = 1 << width
    for ((c, literal), multi) in counts.items():
        factor = multi * 2**c
        var = literal // 2
        if literal % 2 == 1:
            const += factor
            if var > 0:
                coeff[var] -= factor
        elif var > 0:
            coeff[var] += factor
    return const % modulus, sorted((k, v % modulus) for k,v in coeff.items() if v % modulus)
