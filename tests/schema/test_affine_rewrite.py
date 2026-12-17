"""Affine coefficient rewrite golden (M4 P6).

The affine carry representation is the Python mirror of ``add_literal`` in
``cpp/affine.cpp``: an odd literal folds into the constant term ``-1`` with a
sign flip, an even literal ``>1`` accumulates on its node variable, and
coefficients are arbitrary-precision integers.  The ``Rewriter`` normalises a
rule bank by deduplicating the linearised rows.
"""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
GOLDEN = HERE / 'golden'
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / 'search'))

from carry_edges import linear, bounds, Rewriter  # noqa: E402


def cpp_add_literal(terms):
    """Reference translation of affine.cpp::add_literal's coefficient bookkeeping.

    The Python row keys even *literals* (node ``2*index``); affine.cpp keys the
    *node index*; the coefficient arithmetic is otherwise identical: an odd
    literal contributes ``+c`` to the constant ``-1`` and ``-c`` to its node, and
    an even literal ``>1`` contributes ``+c`` to its node.  This mirror keeps the
    literal-key convention only so it can be compared with ``linear`` directly.
    """
    from collections import Counter
    row = Counter()
    for lit, coef in terms:
        if lit & 1:
            row[-1] += coef
        if lit > 1:
            row[lit & ~1] += -coef if (lit & 1) else coef
    return {l: c for l, c in row.items() if c}


class AffineLinearGoldenTest(unittest.TestCase):
    def test_frozen_pairs(self):
        doc = json.loads((GOLDEN / 'affine_linear.json').read_text())
        for pair in doc['pairs']:
            got = linear(pair['terms'])
            want = {int(k): v for k, v in pair['linear'].items()}
            self.assertEqual(got, want, pair['terms'])
            self.assertEqual(list(bounds(got)), pair['bounds'], pair['terms'])

    def test_matches_cpp_add_literal(self):
        import random
        rng = random.Random(0)
        for _ in range(200):
            terms = [[rng.randrange(1, 40), rng.randrange(-5, 6)] for _ in range(rng.randrange(1, 5))]
            self.assertEqual(linear(terms), cpp_add_literal(terms), terms)

    def test_arbitrary_precision_coefficients(self):
        big = 2 ** 130 + 7
        self.assertEqual(linear([[8, big], [8, -big]]), {})
        self.assertEqual(linear([[8, big]]), {8: big})
        self.assertEqual(linear([[9, big]]), {-1: big, 8: -big})


class RewriterBankTest(unittest.TestCase):
    def test_rule_bank_is_linearised_and_deduplicated(self):
        rows = [json.loads(line) for line in (GOLDEN / 'affine_rules.jsonl').read_text().splitlines()]
        rw = Rewriter(rows)
        self.assertEqual(len(rw.rules), len(rows))
        for (index, terms), row in zip(rw.rules, rows):
            self.assertEqual(dict(terms), linear(row['row']))
        # the reverse index points every non-constant literal back at its rule
        for j, (_, terms) in enumerate(rw.rules):
            for lit, coef in terms:
                if lit != -1:
                    self.assertIn((j, coef), rw.reverse[lit])


if __name__ == '__main__':
    unittest.main()
