"""AIGER roundtrip and CNF root/variable mapping golden (M4 P6).

The AIGER encoder must round-trip constants, inverted edges, hanging primary
inputs, unused gates and non-contiguous output selections byte for byte.  The
mismatch-CNF builder must map every AIG literal to the same DIMACS variable with
the same sign that the Lean Tseitin/LRAT replay assumes: gate ``v`` is variable
``v+1``, a positive literal is the variable and a complemented literal is its
negation, and the root is asserted by a unit clause.
"""
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
GOLDEN = HERE / 'golden'
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / 'search'))

from aigio import Builder, read  # noqa: E402
from certify_sparse_carry import dimacs  # noqa: E402


def _write_aig(directory, blob):
    path = Path(directory) / 'g.aig'
    path.write_bytes(blob)
    return path


class AigerRoundtripGoldenTest(unittest.TestCase):
    def test_frozen_cases_roundtrip(self):
        doc = json.loads((GOLDEN / 'aiger_cases.json').read_text())
        for name, case in doc['cases'].items():
            blob = bytes.fromhex(case['aiger_hex'])
            with TemporaryDirectory() as d:
                path = _write_aig(d, blob)
                n, gates, outputs = read(path)
            self.assertEqual(n, case['n'], name)
            self.assertEqual([list(g) for g in gates], case['gates'], name)
            self.assertEqual(outputs, case['outputs'], name)
            # re-encoding a canonical builder graph reproduces the bytes
            b = Builder(n)
            b.gates = [tuple(g) for g in gates]
            self.assertEqual(b.encode(outputs).hex(), case['aiger_hex'], name)

    def test_constants_hanging_inputs_and_non_contiguous_outputs(self):
        # a hanging primary input (index 3 never referenced) plus an unused gate
        b = Builder(4)
        x = b.land(2, 4)
        b.land(6, 8)  # gate never used by an output
        outputs = [x ^ 1, 0, 1, x]
        with TemporaryDirectory() as d:
            path = _write_aig(d, b.encode(outputs))
            n, gates, outs = read(path)
        self.assertEqual(n, 4)
        self.assertEqual(outs, outputs)
        self.assertEqual(gates, b.gates)

    def test_invalid_header_is_rejected(self):
        with TemporaryDirectory() as d:
            bad = Path(d) / 'bad.aig'
            bad.write_bytes(b'aag 3 3 0 1 0\n2\n')  # ASCII magic is not accepted
            with self.assertRaises(ValueError):
                read(bad)


class CnfMappingGoldenTest(unittest.TestCase):
    def _parse(self, cnf):
        header = None
        clauses = []
        for line in cnf.splitlines():
            fields = line.split()
            if not fields:
                continue
            if fields[0] == 'p':
                header = (fields[1], int(fields[2]), int(fields[3]))
                continue
            nums = list(map(int, fields))
            self.assertEqual(nums[-1], 0, 'clause not terminated by 0')
            clauses.append(tuple(nums[:-1]))
        return header, clauses

    def test_root_and_variable_mapping(self):
        b = Builder(3)
        a = b.land(2, 4)
        root = b.land(a, 6)
        cnf, live = dimacs(b.gates, b.n, root)
        kind, maxvar, count = self._parse(cnf)[0]
        self.assertEqual(kind, 'cnf')
        self.assertEqual(maxvar, b.n + len(b.gates) + 1)
        _, clauses = self._parse(cnf)
        self.assertEqual(len(clauses), count)
        # literal -> DIMACS variable mapping, matching the Lean replay
        enc = lambda l: (l // 2 + 1) * (-1 if l & 1 else 1)
        # the root is asserted by a unit clause
        self.assertIn((enc(root),), clauses)
        # the constant 0 is pinned false
        self.assertIn((-1,), clauses)
        # every live gate carries its Tseitin definition
        for v in range(b.n + 1, b.n + 1 + len(b.gates)):
            x, y = b.gates[v - b.n - 1]
            z = v + 1
            self.assertIn((-z, enc(x)), clauses)
            self.assertIn((-z, enc(y)), clauses)
            self.assertIn((z, -enc(x), -enc(y)), clauses)
        # only the cone of the root is emitted
        self.assertEqual(set(live), set(range(b.n + 1, b.n + 1 + len(b.gates))))

    def test_variable_count_is_independent_of_header(self):
        b = Builder(2)
        root = b.land(4, 6)
        cnf, _ = dimacs(b.gates, b.n, root)
        _, maxvar, _ = self._parse(cnf)[0]
        self.assertEqual(maxvar, 2 + 1 + 1)


if __name__ == '__main__':
    unittest.main()
