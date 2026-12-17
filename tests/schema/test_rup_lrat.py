"""RUP/LRAT positive and negative controls for the local screen (M4 P6).

The external screen ``screen_rup.py`` accepts a CNF and its LRAT proof.  A proof
of an UNSAT instance must be accepted; a tampered hint, a wrong claim, or a
proof for a satisfiable instance must be rejected.  This pins the checker the
whole carry/terminal route depends on.
"""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / 'search'))

import screen_rup  # noqa: E402


def cadical():
    return shutil.which('cadical')


def run_cadical(cnf, lrat):
    return subprocess.run([cadical(), '--lrat', '--no-binary', str(cnf), str(lrat)],
                          capture_output=True, text=True, timeout=60)


UNSAT = 'p cnf 2 3\n1 0\n-1 2 0\n-2 0\n'
SAT = 'p cnf 1 1\n1 0\n'


@unittest.skipIf(cadical() is None, 'cadical is not available')
class RupLratTest(unittest.TestCase):
    def test_valid_unsat_proof_is_accepted(self):
        with TemporaryDirectory() as d:
            cnf, lrat = Path(d) / 'a.cnf', Path(d) / 'a.lrat'
            cnf.write_text(UNSAT)
            self.assertEqual(run_cadical(cnf, lrat).returncode, 20, 'expected UNSAT')
            proof = lrat.read_text().splitlines()
            self.assertTrue(screen_rup.check(str(cnf), proof), 'valid proof rejected')

    def test_tampered_hint_is_rejected(self):
        with TemporaryDirectory() as d:
            cnf, lrat = Path(d) / 'a.cnf', Path(d) / 'a.lrat'
            cnf.write_text(UNSAT)
            run_cadical(cnf, lrat)
            lines = lrat.read_text().splitlines()
            tampered = []
            for line in lines:
                t = line.split()
                if len(t) >= 3 and t[0] != 'c' and t[1] != 'd':
                    t[2] = '999999'  # point at a nonexistent clause id
                    line = ' '.join(t)
                tampered.append(line)
            self.assertFalse(screen_rup.check(str(cnf), tampered), 'tampered hint accepted')

    def test_proof_for_satisfiable_instance_is_rejected(self):
        with TemporaryDirectory() as d:
            cnf, lrat = Path(d) / 'sat.cnf', Path(d) / 'sat.lrat'
            cnf.write_text(SAT)
            proc = run_cadical(cnf, lrat)
            self.assertEqual(proc.returncode, 10, 'expected SAT')
            proof = lrat.read_text().splitlines() if lrat.is_file() else []
            self.assertFalse(screen_rup.check(str(cnf), proof))

    def test_truncated_proof_is_rejected(self):
        with TemporaryDirectory() as d:
            cnf, lrat = Path(d) / 'a.cnf', Path(d) / 'a.lrat'
            cnf.write_text(UNSAT)
            run_cadical(cnf, lrat)
            lines = lrat.read_text().splitlines()
            self.assertFalse(screen_rup.check(str(cnf), lines[:-1]), 'truncated proof accepted')


if __name__ == '__main__':
    unittest.main()
