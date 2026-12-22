"""M5 P2 E-negative: flipping an augmented-frontier literal breaks re-certification.

M5 plan P2 deliverable (docs/M5-plan.md:100): "on a valid signal selected by
``frontier_augmented`` flip one literal that changes the result, keep the original
evidence, confirm the re-certification refuses, and the unchanged sample passes".

``frontier_augmented`` (``search/fit_sparse_carry_ranked.py:69``) whitelists
exactly the *augmented-graph* variables (``l >> 1 > n_orig``) that the frontier's
own ``after`` columns reference; those signals carry the Booth-splice corrections
and synthesized reference rows that the raw AIG prefix alone cannot express.  The
re-certification of a local mismatch is the positive-hint RUP screen
(``search/screen_rup.py``) run by ``carry_edges.run_solver`` and
``check_terminal.py`` over the CNF reconstructed from the *augmented* graph by
``certify_sparse_carry.dimacs``.  The proof obligation therefore depends on the
augmented signal: the same textual LRAT proof must be accepted for the unchanged
graph and rejected once that signal's defining literal is flipped.

The fixture is a tiny but genuine augmented graph: one original AND gate and one
appended "signal" gate, with the mismatch root built from a functionally-equal
but structurally-distinct cone so the root gate is identically false and the CNF
is UNSAT only because of its gate definitions.
"""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / 'search'))

from aigio import Builder                       # noqa: E402
from certify_sparse_carry import dimacs         # noqa: E402
import screen_rup                               # noqa: E402


def cadical():
    return shutil.which('cadical')


def augmented_graph(flip):
    """A small augmented graph and its mismatch root.

    Gate 0 is the original prefix (``g = a & b``).  Gate 1 is the augmented
    signal (``h = g & c``, or ``g & ~c`` when ``flip``), i.e. a literal
    ``h >> 1 > n_orig`` exactly like the pool ``frontier_augmented`` selects.
    ``level = a & (b & c)`` is functionally equal to ``h`` but structurally
    distinct, so ``root = h XOR level`` is a real gate cone that is identically
    false; ``flip`` breaks that equality and makes the proposition satisfiable.
    """
    n = 3
    b = Builder(n)
    a, bb, c = 2, 4, 6
    g = b.land(a, bb)
    h = b.land(g, c ^ 1 if flip else c)
    bc = b.land(bb, c)
    level = b.land(a, bc)
    root = b.lxor(h, level)
    n_orig = n + 1  # one original gate; augmented signals are strictly beyond
    return n, b.gates, root, n_orig, h


@unittest.skipIf(cadical() is None, 'cadical is not available')
class FlippedAugmentedLiteralTest(unittest.TestCase):
    def _prove(self, base, flip):
        """Write the mismatch CNF for ``flip`` and run CaDiCaL to get its LRAT."""
        n, gates, root, n_orig, h = augmented_graph(flip)
        cnf, _ = dimacs(gates, n, root)
        tag = 'flipped' if flip else 'pristine'
        cnf_path = Path(base) / f'{tag}.cnf'
        cnf_path.write_text(cnf)
        lrat_path = Path(base) / f'{tag}.lrat'
        proc = subprocess.run([cadical(), '--lrat', '--no-binary',
                               str(cnf_path), str(lrat_path)],
                              capture_output=True, text=True, timeout=60)
        proof = lrat_path.read_text().splitlines() if lrat_path.is_file() else []
        return cnf_path, proof, (n, gates, root, n_orig, h), proc.returncode

    def test_flip_changes_the_result_then_breaks_recertification(self):
        with TemporaryDirectory(dir='/tmp') as base:
            cnf, proof, (n, gates, root, n_orig, h), rc = self._prove(base, False)
            self.assertEqual(rc, 20, 'the unchanged mismatch CNF must be UNSAT')
            # The flipped literal is a genuine augmented signal, by the same
            # criterion frontier_augmented uses to admit a variable.
            self.assertGreater(h >> 1, n_orig)
            self.assertTrue(screen_rup.check(str(cnf), proof),
                            'the unchanged sample must pass re-certification')

            cnf2, proof2, (_, gates2, root2, _, h2), rc2 = self._prove(base, True)
            self.assertEqual(rc2, 10, 'the flipped proposition must be satisfiable')
            # The defining literal of the augmented signal (and only it) changed.
            self.assertEqual(h2 >> 1, h >> 1)
            self.assertNotEqual(gates2[1], gates[1], 'the augmented gate was not flipped')
            self.assertEqual(gates2[0], gates[0], 'the original prefix gate changed')
            # Same original proof, flipped graph: re-certification refuses.
            self.assertFalse(screen_rup.check(str(cnf2), proof),
                             'a proof for the unchanged signal was accepted after the flip')


if __name__ == '__main__':
    unittest.main()
