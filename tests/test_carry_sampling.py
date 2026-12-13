import unittest

from carry_sampling import make_points, special_vectors


class CarrySamplingTest(unittest.TestCase):
    def test_special_vector_count(self):
        self.assertEqual(len(special_vectors(256)), 2 + 2 * 256)

    def test_wide_inputs_keep_random_coverage(self):
        # A 64x64 MAC has 256 primary inputs: 514 special vectors exceed the
        # 512-sample batch, so the historical order left both batches
        # special-only. Each slice must now carry random samples.
        n = 256
        pts = make_points(n, 512, 190917) + make_points(n, 512, 923106)
        special = set(special_vectors(n))
        train, valid = pts[:512], pts[512:]
        train_random = [p for p in train if p not in special]
        valid_random = [p for p in valid if p not in special]
        self.assertTrue(train_random, 'training slice has no random samples')
        self.assertTrue(valid_random, 'validation slice has no random samples')
        self.assertTrue(set(train_random).isdisjoint(set(valid_random)),
                        'training and validation random samples must be independent')

    def test_narrow_inputs_unchanged(self):
        n = 16
        pts = make_points(n, 512, 1)
        self.assertEqual(len(pts), 512)
        self.assertTrue(set(special_vectors(n)).issubset(set(pts)))


if __name__ == '__main__':
    unittest.main()
