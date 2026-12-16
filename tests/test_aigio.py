"""AIG I/O roundtrip for constants, complemented edges and constant outputs (M2)."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from aigio import Builder, read


class AigioRoundtripTest(unittest.TestCase):
    def test_constants_and_inverted_edges_simplify(self):
        b = Builder(3)
        a = b.land(2, 4)
        self.assertEqual(b.land(2, 3), 0)      # x & !x == 0
        self.assertEqual(b.land(0, 4), 0)      # 0 & y == 0
        self.assertEqual(b.land(1, 4), 4)      # 1 & y == y
        self.assertEqual(b.land(2, 4), a)      # structural dedup

    def test_encode_read_roundtrip_with_constants_and_inversion(self):
        b = Builder(3)
        a = b.land(2, 4)
        c = b.land(a, 6)
        outputs = [a, c, c ^ 1, 0, 1]          # incl. constant 0/1 and an inverted edge
        with TemporaryDirectory() as d:
            path = Path(d) / 'roundtrip.aig'
            path.write_bytes(b.encode(outputs))
            n, gates, outs = read(path)
        self.assertEqual(n, 3)
        self.assertEqual(gates, b.gates)
        self.assertEqual(outs, outputs)

    def test_constant_output_only(self):
        b = Builder(2)
        with TemporaryDirectory() as d:
            path = Path(d) / 'const.aig'
            path.write_bytes(b.encode([0, 1]))
            n, gates, outs = read(path)
        self.assertEqual((n, gates, outs), (2, [], [0, 1]))


if __name__ == '__main__':
    unittest.main()
