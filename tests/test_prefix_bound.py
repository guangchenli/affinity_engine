import random
import unittest

from carry_bound import prefix_carry_is_zero, prefix_weight


def true_carry_is_always_zero(terms, k):
    """Brute force: is the carry out of the first k columns zero for every input?"""
    literals = sorted({l for _, l, _ in terms})
    for bits in range(1 << len(literals)):
        value = {l: (bits >> i) & 1 for i, l in enumerate(literals)}
        low = 0
        for w, l, c in terms:
            if w < k:
                low += c * value[l] * (1 << w)
        if low >> k:
            return False
    return True


class PrefixBoundTest(unittest.TestCase):
    def test_low_prefix_weight_is_provably_zero(self):
        terms = [(0, 2, 1), (1, 4, 1)]
        self.assertTrue(prefix_carry_is_zero(terms, 1))
        self.assertTrue(true_carry_is_always_zero(terms, 1))

    def test_weight_at_the_power_of_two_is_not_claimed(self):
        terms = [(0, 2, 2)]
        self.assertEqual(prefix_weight(terms, 1), 2)
        self.assertFalse(prefix_carry_is_zero(terms, 1))
        self.assertFalse(true_carry_is_always_zero(terms, 1))

    def test_weight_above_the_power_of_two_is_not_claimed(self):
        terms = [(2, 6, 3)]
        self.assertEqual(prefix_weight(terms, 3), 12)
        self.assertFalse(prefix_carry_is_zero(terms, 3))

    def test_bound_is_sound_on_random_frontiers(self):
        rng = random.Random(20261216)
        for _ in range(400):
            width = rng.randint(2, 7)
            terms = [(rng.randrange(width), rng.randrange(2, 6), rng.randint(1, 3))
                     for _ in range(rng.randint(0, 6))]
            for k in range(1, width):
                if prefix_carry_is_zero(terms, k):
                    self.assertTrue(
                        true_carry_is_always_zero(terms, k),
                        f'unsound zero carry at cut {k} for {terms}')

    def test_agrees_with_all_ones_sum(self):
        # With every literal set to 1 the column sum below cut k is exactly
        # prefix_weight, so the bound is exactly "the all-ones sum cannot carry".
        rng = random.Random(7)
        for _ in range(200):
            width = rng.randint(2, 8)
            terms = [(rng.randrange(width), 2, rng.randint(1, 4))
                     for _ in range(rng.randint(1, 8))]
            for k in range(1, width):
                self.assertEqual(prefix_carry_is_zero(terms, k),
                                 (prefix_weight(terms, k) >> k) == 0)


if __name__ == '__main__':
    unittest.main()
