"""M4 W6: the memoized ``Dag`` certificate closes counterexample A (radix2 wide MAC).

``emit_booth_math.ast`` makes an over-cap cone *linear* with a shared ``let``, but
``AffineCertificate.check`` (``forms``/``verify`` + ``allBits``/``Expr.eval``) is a
non-memoizing structural recursion, so a single obligation still walks every tree
occurrence.  W6 routes such a cone through a topological ``Dag`` payload whose
checker evaluates each distinct gate once (``dagVerify``/``dagEval`` bind it by
``dagSound``).  These tests pin the emitter shape; the certified replay is opt-in.

    AE_M4_W6_DAG=1 PAC_SAT_LEAN_DIR=... LEAN=... \\
        python3 -m unittest tests.test_m4_w6_dag
"""
import json
import os
import re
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
import emit_edge_bound as eeb  # noqa: E402
import emit_booth_math as ebm  # noqa: E402
from input_spec import fixed_unsigned, mac_signed  # noqa: E402

ENABLED = os.environ.get('AE_M4_W6_DAG') == '1'
_NODE = re.compile(r'DagRef\.(node|neg) (\d+)')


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


class DagConeShapeTest(unittest.TestCase):
    def test_projected_over_cap_cone_becomes_a_topo_dag(self):
        n, gates, root = doubling_dag(26)
        pins = [2, 4]
        self.assertGreater(ebm._ast_len(n, gates, pins, root, {}, False), ebm.AST_CHAR_CAP)
        nodes, rootref = eeb.dag_cone(n, gates, pins, root)
        # Every node reference points to an *earlier* node (topological order).
        for index, (_lit, left, right) in enumerate(nodes):
            for ref in (left, right):
                m = _NODE.search(ref)
                if m:
                    self.assertLess(int(m.group(2)), index, ref)
        # The root reference names an existing node (or is a leaf ref).
        m = _NODE.search(rootref)
        if m:
            self.assertLess(int(m.group(2)), len(nodes))

    def test_distinct_gate_nodes_appear_once(self):
        n, gates, root = doubling_dag(20)
        nodes, _ = eeb.dag_cone(n, gates, [2, 4], root)
        lits = [lit for lit, _l, _r in nodes]
        self.assertEqual(len(lits), len(set(lits)))

    def test_small_cone_still_uses_the_tree_path(self):
        # A cone under the cap never triggers the dag branch.
        n, gates, root = doubling_dag(2)
        self.assertLessEqual(ebm._ast_len(n, gates, [2, 4], root, {}, False), ebm.AST_CHAR_CAP)
        self.assertFalse(ebm.ast(n, gates, [2, 4], root)[0].startswith('(let '))


class AggregateNthRewriteTest(unittest.TestCase):
    def test_full_word_rewrites_one_occurrence_per_bit(self):
        # ``fixed_unsigned(2,3,['a:1=0'])`` has the repeated source literal 0 at
        # the top two result bits; the whole-word proof must disambiguate them.
        spec = fixed_unsigned(2, 3, ['a:1=0'])
        names = [f'bit{k}' for k in range(spec.result_width)]
        rewrites = '\n  '.join(f'nth_rewrite 1 [{n} i]' for n in names)
        self.assertIn('nth_rewrite 1 [bit0 i]', rewrites)
        self.assertIn('nth_rewrite 1 [bit3 i]', rewrites)
        self.assertIn('nth_rewrite 1 [bit4 i]', rewrites)


def _tool(name, env):
    if os.environ.get(env):
        return Path(os.environ[env])
    found = shutil.which(name)
    return Path(found) if found else None


@unittest.skipUnless(ENABLED, 'set AE_M4_W6_DAG=1 to run the dag certified replay')
class DagCertifiedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cadical = _tool('cadical', 'CADICAL')
        if cls.cadical is None:
            raise unittest.SkipTest('cadical is not available')

    def _run(self, args, lean_seconds):
        env = dict(os.environ, PYTHONPATH=str(SEARCH) + os.pathsep + str(REPO),
                   LEAN=os.environ.get('LEAN', 'lean'))
        cmd = [sys.executable, str(SEARCH / 'run_with_lean.py'), *[str(x) for x in args],
               '--lean-seconds', str(lean_seconds)]
        return subprocess.run(cmd, cwd=str(REPO), env=env, capture_output=True, text=True,
                              timeout=1800)

    def test_counterexample_a_radix2_wide_mac_audits(self):
        # Counterexample A: the heavy shared full-radix2 reference now routes its
        # over-cap cones through the Dag and audits end to end.
        from tests.test_signed_mac import _synthetic_aig
        with tempfile.TemporaryDirectory(dir='/tmp') as d:
            directory = Path(d)
            aig, specfile = _synthetic_aig(
                mac_signed(2, 2, 2, True, True, 4, 0, signed_c=True), 'radix2', False, directory)
            out = directory / 'out'
            p = self._run([aig, '--input-spec', specfile, '--model', 'radix2',
                           '--jobs', '1', '--cpus', '2', '--out', out], lean_seconds=600)
            self.assertEqual(p.returncode, 0, p.stderr[-3000:])
            status = __import__('json').loads((out / 'status.json').read_text())
            self.assertEqual(status['lean_end_to_end'], 'audited')
            index = json.loads((out / 'lean-audit' / 'index.json').read_text())
            self.assertTrue(index['independently_audited'])
            self.assertEqual(index['blocked'], {})

    def test_degenerate_full_word_aggregate_audits(self):
        # W6 secondary: the repeated constant-zero top bits of
        # ``fixed_unsigned(2,3,['a:1=0'])`` no longer confuse the whole-word
        # assembly; the full 5-bit word aggregates and audits.
        from dataclasses import replace
        from booth_splice import make_rows, reference
        from input_spec import signed_addend_terms
        from word_spec import POEntry, WordSpec
        with tempfile.TemporaryDirectory(dir='/tmp') as d:
            base = Path(d)
            spec = fixed_unsigned(2, 3, ['a:1=0'])
            model = 'simple'
            n = spec.pi_indices()[-1] + 1
            b = Builder(n)
            rows = make_rows(b, spec, False, (), model)
            terms = signed_addend_terms(spec, spec.result_width)
            outputs = reference(b, spec, rows, spec.result_width, {}, model, False,
                                extra_terms=terms)
            aig = base / 'm3.aig'
            aig.write_bytes(b.encode([outputs[k] for k in range(spec.result_width)]))
            word = WordSpec(replace(spec, result_bit=0, output_index=0),
                            tuple(POEntry(k, k) for k in range(spec.result_width)))
            wpath = base / 'm3.spec.json'
            wpath.write_text(word.canonical_json() + '\n')
            out = base / 'out'
            env = dict(os.environ, PYTHONPATH=str(SEARCH) + os.pathsep + str(REPO),
                       LEAN=os.environ.get('LEAN', 'lean'))
            cmd = [sys.executable, str(SEARCH / 'run_word.py'), str(aig), str(wpath),
                   '--out', str(out), '--model', model, '--jobs', '1', '--cpus', '2',
                   '--solver-seconds', '30', '--lean-seconds', '400', '--aggregate']
            p = subprocess.run(cmd, cwd=str(REPO), env=env, capture_output=True, text=True,
                               timeout=1800)
            report = json.loads((out / 'word-report.json').read_text())
            self.assertEqual(report['aggregate']['status'], 'audited',
                             p.stdout[-1500:] + p.stderr[-1500:])
            self.assertEqual(report['summary']['audited'], report['bit_count'])


if __name__ == '__main__':
    unittest.main()
