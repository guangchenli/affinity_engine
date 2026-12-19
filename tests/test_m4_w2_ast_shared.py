"""M4 W2 regression: the AST expansion cap must not block necessary small certs.

``emit_booth_math.ast`` expands a boolean ``Expr`` tree; a heavily reconvergent
(but small) AIG would unfold it exponentially.  The old cap made that failure a
hard ``ValueError``.  The fix keeps the cap but switches an over-cap cone to a
*shared* ``let`` encoding (one binding per distinct gate node), so generation
completes and the emitted term is linear.

The fast tests build a synthetic doubling cone and check the shared path.  The
opt-in Lean tests replay the audit's two counterexamples:

* the repo ``examples/signed_mac/signed-mac-2x2-c2.aig`` conditional MAC
  (``--assume c:1=1``) now audits; and
* the synthetic wide radix2 MAC *generates* its certificate without the old
  ``size cap`` ValueError.  (M4 W6 later replaces the ``let``-shared ``Expr``
  with a memoized ``Dag`` certificate whose check is O(#distinct gates), so the
  full audit is no longer blocked; the certified replay is in
  ``tests/test_m4_w6_dag.py``.)

    AE_M4_AST_AUDIT=1 PAC_SAT_LEAN_DIR=... LEAN=... \\
        python3 -m unittest tests.test_m4_w2_ast_shared
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SEARCH = REPO / 'search'
sys.path.insert(0, str(SEARCH))
sys.path.insert(0, str(REPO))

from aigio import Builder  # noqa: E402
from input_spec import mac_signed  # noqa: E402
import emit_booth_math as ebm  # noqa: E402

ENABLED = os.environ.get('AE_M4_AST_AUDIT') == '1'


def doubling_dag(levels):
    """A 2-input AIG whose root cone unfolds to ~2**levels tree nodes."""
    b = Builder(2)
    p0, p1 = 2, 4
    s = p0
    for _ in range(levels):
        t = b.land(s, p1)
        u = b.land(s, p1 ^ 1)
        s = b.land(t, u)
    return b.n, b.gates, s


class AstSharedEncodingTest(unittest.TestCase):
    def test_exponential_cone_is_shared_not_expanded(self):
        n, gates, root = doubling_dag(26)
        pins = [2, 4]
        projected = ebm._ast_len(n, gates, pins, root, {}, False)
        self.assertGreater(projected, ebm.AST_CHAR_CAP)
        expr, denot = ebm.ast(n, gates, pins, root)
        self.assertNotIn('size cap', expr)
        self.assertTrue(expr.startswith('(let '), expr[:40])
        self.assertTrue(denot.startswith('(let '), denot[:40])
        # The shared term is linear in the DAG size, not the tree size.
        self.assertLess(len(expr), 200 * (len(gates) + 1))

    def test_projected_length_is_exact_and_byte_stable_for_small_cones(self):
        # A small cone stays on the byte-identical tree path.
        n, gates, root = doubling_dag(3)
        pins = [2, 4]
        for l in range(2, 2 * (n + len(gates)) + 1):
            try:
                real = len(ebm.ast(n, gates, pins, l)[0])
            except ValueError:
                continue
            self.assertEqual(ebm._ast_len(n, gates, pins, l, {}, False), real)
            self.assertNotIn('let ', ebm.ast(n, gates, pins, l)[0])


def _tool(name, env):
    if os.environ.get(env):
        return Path(os.environ[env])
    found = shutil.which(name)
    return Path(found) if found else None


@unittest.skipUnless(ENABLED, 'set AE_M4_AST_AUDIT=1 to run the AST cap audit')
class AstCapAuditTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cadical = _tool('cadical', 'CADICAL')
        if cls.cadical is None:
            raise unittest.SkipTest('cadical is not available')
        extractor = REPO / 'affine-extract'
        if not extractor.exists() and (REPO / 'scripts' / 'build_affine.sh').exists():
            subprocess.run([str(REPO / 'scripts' / 'build_affine.sh')], cwd=str(REPO), check=True)

    def _run(self, args, lean_seconds=None):
        env = dict(os.environ, PYTHONPATH=str(SEARCH) + os.pathsep + str(REPO),
                   LEAN=os.environ.get('LEAN', 'lean'))
        cmd = [sys.executable, str(SEARCH / 'run_with_lean.py'), *[str(x) for x in args]]
        if lean_seconds is not None:
            cmd += ['--lean-seconds', str(lean_seconds)]
        return subprocess.run(cmd, cwd=str(REPO), env=env, capture_output=True, text=True, timeout=2400)

    def test_repo_signed_mac_c2_relative_assumption_audits(self):
        # Counterexample B: previously the cofactor proof construction raised the
        # 250000-char size cap; it now audits.
        with tempfile.TemporaryDirectory(dir='/tmp') as d:
            out = Path(d) / 'out'
            p = self._run([REPO / 'examples/signed_mac/signed-mac-2x2-c2.aig',
                           '--a-width', '2', '--b-width', '2', '--c-width', '2',
                           '--signed-a', '--signed-b', '--signed-c',
                           '--assume', 'c:1=1', '--model', 'simple',
                           '--jobs', '1', '--cpus', '2', '--out', out])
            self.assertEqual(p.returncode, 0, p.stderr[-3000:])
            status = json.loads((out / 'status.json').read_text())
            self.assertEqual(status['lean_end_to_end'], 'audited')
            self.assertTrue(status['audit_theorem'].endswith('macAssuming'), status['audit_theorem'])

    def test_radix2_wide_mac_generates_shared_certificate(self):
        # Counterexample A: generation must no longer raise the size cap.  The
        # heavy cone is emitted as a linear payload instead of a giant term.
        # M4 W6 supersedes the W2 ``let``-shared ``Expr`` with the memoized
        # ``Dag`` certificate (whose check is O(#distinct gates), so the full
        # audit is no longer a blocker); generation is pinned here, and the
        # certified replay lives in tests/test_m4_w6_dag.py.
        from tests.test_signed_mac import _synthetic_aig
        with tempfile.TemporaryDirectory(dir='/tmp') as d:
            directory = Path(d)
            aig, specfile = _synthetic_aig(
                mac_signed(2, 2, 2, True, True, 4, 0, signed_c=True), 'radix2', False, directory)
            out = directory / 'out'
            p = self._run([aig, '--input-spec', specfile, '--model', 'radix2',
                           '--jobs', '1', '--cpus', '2', '--out', out], lean_seconds=1)
            self.assertNotIn('size cap', p.stdout + p.stderr)
            self.assertNotIn('exceeds the 250000', p.stdout + p.stderr)
            # Generation ran prepare_lean and the edge rows, and produced a
            # compact (Dag) certificate instead of a giant term.
            modules = list((out / 'proof-source').glob('CheckedBound_*.lean'))
            self.assertTrue(modules)
            text = '\n'.join(m.read_text() for m in modules)
            self.assertIn('AffinityEngine.AffineCertificate.DagRel', text)


if __name__ == '__main__':
    unittest.main()
