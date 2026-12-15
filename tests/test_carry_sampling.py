import unittest

from carry_sampling import make_points, special_vectors


class CarrySamplingTest(unittest.TestCase):
    def test_special_vector_count(self):
        self.assertEqual(len(special_vectors(256)), 2 + 2 * 256)

    def test_returns_exactly_dim(self):
        for n, dim in ((16, 512), (256, 512)):
            self.assertEqual(len(make_points(n, dim, 1)), dim)
            self.assertEqual(len(make_points(n, dim, 2)), dim)

    def test_wide_inputs_stay_random(self):
        # A 64x64 MAC has 256 primary inputs: 514 special vectors cannot fit
        # alongside random samples in a 512-word batch, so the batch is filled
        # entirely with random words (the historical `special + random` order
        # left zero random samples). Training and validation must stay
        # independent.
        n = 256
        train = make_points(n, 512, 190917)
        valid = make_points(n, 512, 923106)
        self.assertTrue(set(train).isdisjoint(set(valid)),
                        'training and validation samples must be independent')

    def test_narrow_inputs_keep_edge_cases(self):
        n = 16
        pts = make_points(n, 512, 1)
        self.assertEqual(len(pts), 512)
        self.assertTrue(set(special_vectors(n)).issubset(set(pts)))


if __name__ == '__main__':
    unittest.main()
