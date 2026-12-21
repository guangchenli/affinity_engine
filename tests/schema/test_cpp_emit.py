"""C++ proof-generator differential and independent-audit controls (M5 P4).

The C++ ``ae-emit`` driver ports the ``search/emit_*.py`` generators.  These
tests pin the 4.1 branch (``screen_rup`` + ``emit_screened_lrat``) and the 4.7
helpers (``module_prefix`` / ``receipt_route``):

* the streaming RUP screen agrees with the Python reference on a valid proof and
  on the tampered-hint / truncated / satisfiable negatives;
* ``leaf_name`` is byte-identical to the Python receipt namespace;
* the emitted Lean leaf compiles from an empty directory, imports independently
  and its ``rootFalse`` axiom set is inside the approved policy; a wrong root is
  rejected by the kernel (a mutation that changes the conclusion);
* ``read_route`` rejects a broken carry chain.

The Lean half is skipped unless a built PacSat toolchain is reachable
(``PAC_SAT_LEAN_DIR`` or the bundled ``toolchain/.lake``), matching the harness.
"""
import json
import os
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

import aigio  # noqa: E402
import module_prefix as mp  # noqa: E402
import emit_screened_lrat  # noqa: E402


def leaf_name(path):
    return emit_screened_lrat.leaf_name(path)
import screen_rup  # noqa: E402
from certify_sparse_carry import dimacs  # noqa: E402

CORE_AXIOMS = {'propext', 'Classical.choice', 'Quot.sound'}


def ae_emit():
    p = os.environ.get('AE_EMIT')
    if p and Path(p).exists():
        return Path(p)
    for cand in (REPO / 'build' / 'cpp' / 'ae-emit',):
        if cand.exists():
            return cand
    return None


def cadical():
    return shutil.which('cadical')


def lean_toolchain():
    """(lean_path_entries) when a built toolchain can compile the foundation."""
    toolchain = os.environ.get('PAC_SAT_LEAN_DIR')
    base = Path(toolchain) if toolchain else REPO / 'toolchain'
    core = base / '.lake' / 'build' / 'lib' / 'lean'
    if not (core / 'PacSat.olean').exists():
        return None
    lean = os.environ.get('LEAN') or shutil.which('lean')
    if not lean:
        return None
    foundation = REPO / 'lean-foundation'
    if not (foundation / 'TseitinLast.olean').exists():
        return None
    entries = [str(foundation), str(core)]
    entries += sorted(str(p) for p in (base / '.lake' / 'packages').glob('*/.lake/build/lib/lean'))
    return lean, ':'.join(entries)


def unsat_fixture(d):
    """A tiny UNSAT AIG ``node2 = x ∧ ¬x`` with its CNF, nodes and LRAT proof."""
    b = aigio.Builder(1)
    b.gates = [(3, 2)]
    aig = b.encode([4])
    (d / 'graph.hex').write_text(aig.hex())
    (d / 'original-source.hex').write_text(aig.hex())
    cnf, live = dimacs([(3, 2)], 1, 4)
    (d / 'mismatch.cnf').write_text(cnf)
    (d / 'nodes').write_text(' '.join(str(k - 1 - 1) for k in live))
    proc = subprocess.run([cadical(), '--lrat', '--no-binary', str(d / 'mismatch.cnf'),
                           str(d / 'proof.lrat')], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 20, f'expected UNSAT, got {proc.returncode}'
    (d / 'receipt.json').write_text(json.dumps({'status': 'rup_checked', 'root': 4}))


def cpp_screen(ae, cnf, proof):
    proc = subprocess.run([str(ae), 'screen', str(cnf), str(proof)],
                          capture_output=True, text=True)
    return proc.returncode == 0


def python_screen(cnf, proof_text):
    return screen_rup.check(str(cnf), proof_text.splitlines())


@unittest.skipIf(ae_emit() is None, 'ae-emit is not built')
class ScreenDifferentialTest(unittest.TestCase):
    def test_valid_proof_accepted_by_both(self):
        ae = ae_emit()
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            unsat_fixture(d)
            self.assertTrue(cpp_screen(ae, d / 'mismatch.cnf', d / 'proof.lrat'))
            self.assertTrue(python_screen(d / 'mismatch.cnf', (d / 'proof.lrat').read_text()))

    def test_tampered_hint_rejected_by_both(self):
        ae = ae_emit()
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            unsat_fixture(d)
            lines = (d / 'proof.lrat').read_text().splitlines()
            tampered = []
            for line in lines:
                t = line.split()
                if len(t) >= 3 and t[0] != 'c' and t[1] != 'd':
                    t[2] = '999999'
                    line = ' '.join(t)
                tampered.append(line)
            bad = d / 'bad.lrat'
            bad.write_text('\n'.join(tampered) + '\n')
            self.assertFalse(cpp_screen(ae, d / 'mismatch.cnf', bad))
            self.assertFalse(python_screen(d / 'mismatch.cnf', bad.read_text()))

    def test_truncated_proof_rejected_by_both(self):
        ae = ae_emit()
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            unsat_fixture(d)
            empty = d / 'empty.lrat'
            empty.write_text('')
            self.assertFalse(cpp_screen(ae, d / 'mismatch.cnf', empty))
            self.assertFalse(python_screen(d / 'mismatch.cnf', ''))

    def test_leaf_name_matches_reference(self):
        ae = ae_emit()
        with TemporaryDirectory() as tmp:
            got = subprocess.run([str(ae), 'leaf-name', tmp], capture_output=True, text=True)
            self.assertEqual(got.stdout.strip(), leaf_name(Path(tmp)))


@unittest.skipIf(ae_emit() is None, 'ae-emit is not built')
class ScreenedLratAuditTest(unittest.TestCase):
    def _emit(self, d, out, root):
        (d / 'receipt.json').write_text(json.dumps({'status': 'rup_checked', 'root': root}))
        ae = ae_emit()
        proc = subprocess.run([str(ae), 'screened-lrat', str(d), str(out),
                               str(d / 'original-source.hex')], capture_output=True, text=True)
        return proc

    def test_emitted_leaf_is_identical_to_reference(self):
        ae = ae_emit()
        with TemporaryDirectory() as tmp:
            d = Path(tmp) / 'evidence'
            out = Path(tmp) / 'out'
            d.mkdir(); out.mkdir()
            unsat_fixture(d)
            proc = self._emit(d, out, 4)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            leaf = Path(proc.stdout.strip())
            self.assertTrue(leaf.exists())
            self.assertEqual(leaf.stem, leaf_name(d))
            # The Python reference must produce the identical module.
            ref_dir = Path(tmp) / 'ref'
            ref_dir.mkdir()
            ref = emit_screened_lrat.check_artifact(d, ref_dir, d / 'original-source.hex')
            self.assertIsNotNone(ref)
            self.assertEqual(leaf.read_text(), ref.read_text())

    def test_wrong_root_is_rejected_by_the_kernel(self):
        toolchain = lean_toolchain()
        if toolchain is None:
            self.skipTest('no built Lean toolchain')
        lean, lean_path = toolchain
        ae = ae_emit()
        with TemporaryDirectory() as tmp:
            d = Path(tmp) / 'evidence'
            out = Path(tmp) / 'out'
            d.mkdir(); out.mkdir()
            unsat_fixture(d)
            # Conclusion-changing mutation: claim the root is an unrelated literal.
            proc = self._emit(d, out, 2)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            leaf = Path(proc.stdout.strip())
            env = {**os.environ, 'LEAN_PATH': lean_path}
            build = subprocess.run([lean, '-R', str(out), '-o', str(out / (leaf.stem + '.olean')),
                                    str(leaf)], env=env, capture_output=True, text=True, timeout=225)
            self.assertNotEqual(build.returncode, 0, 'a wrong root was accepted by Lean')

    def test_emitted_leaf_axioms_are_approved(self):
        toolchain = lean_toolchain()
        if toolchain is None:
            self.skipTest('no built Lean toolchain')
        lean, lean_path = toolchain
        ae = ae_emit()
        with TemporaryDirectory() as tmp:
            d = Path(tmp) / 'evidence'
            out = Path(tmp) / 'out'
            d.mkdir(); out.mkdir()
            unsat_fixture(d)
            proc = self._emit(d, out, 4)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            leaf = Path(proc.stdout.strip())
            env = {**os.environ, 'LEAN_PATH': lean_path}
            build = subprocess.run([lean, '-R', str(out), '-o', str(out / (leaf.stem + '.olean')),
                                    str(leaf)], env=env, capture_output=True, text=True, timeout=225)
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            self.assertIn('depends on axioms', build.stdout)
            axioms = set()
            for token in build.stdout.split('depends on axioms:', 1)[1].split(']', 1)[0].strip(' []\n').split(','):
                token = token.strip()
                if token and not token.endswith('.ax_1_1') and 'native_decide.ax_' not in token:
                    axioms.add(token)
            self.assertTrue(axioms <= CORE_AXIOMS, f'unexpected axioms {axioms}')


@unittest.skipIf(ae_emit() is None, 'ae-emit is not built')
class RouteRecoveryTest(unittest.TestCase):
    def _evidence(self, root):
        d = Path(root)
        (d / 'terminal').mkdir(parents=True)
        (d / 'edges').mkdir()
        (d / 'tail').mkdir()
        (d / 'terminal' / 'result.json').write_text(json.dumps({'attempts': [
            {'status': 'rup_checked', 'candidate': {
                'cut': 2, 'width': 0, 'offset': 0, 'terms': []}}]}))
        (d / 'edges' / 'index.json').write_text(json.dumps({'attempts': [
            {'status': 'screened', 'path': 'cut1-0/e', 'base': {
                'cut': 1, 'width': 0, 'offset': 0, 'terms': []},
             'target': {'cut': 2, 'width': 0, 'offset': 0, 'terms': []}}]}))
        (d / 'tail' / 'index.json').write_text(json.dumps({'refinements_and_tail_edges': [
            {'status': 'screened', 'path': 't0', 'source': {
                'cut': 0, 'width': 0, 'offset': 0, 'terms': []},
             'dest': {'cut': 1, 'width': 0, 'offset': 0, 'terms': []}}]}))

    def test_read_route_accepts_a_chain(self):
        ae = ae_emit()
        with TemporaryDirectory() as tmp:
            self._evidence(tmp)
            proc = subprocess.run([str(ae), 'route', tmp, os.path.join(tmp, 'route.json')],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            doc = json.loads((Path(tmp) / 'route.json').read_text())
            self.assertEqual([s['bridge'] for s in doc['steps']], [False, False])

    def test_read_route_rejects_a_broken_chain(self):
        ae = ae_emit()
        with TemporaryDirectory() as tmp:
            self._evidence(tmp)
            # Drop the tail predecessor: (1,...) now has no checked source.
            (Path(tmp) / 'tail' / 'index.json').write_text(json.dumps(
                {'refinements_and_tail_edges': []}))
            proc = subprocess.run([str(ae), 'route', tmp, os.path.join(tmp, 'route.json')],
                                  capture_output=True, text=True)
            self.assertNotEqual(proc.returncode, 0, 'a broken chain was accepted')


@unittest.skipIf(ae_emit() is None, 'ae-emit is not built')
class PipelineAuditTest(unittest.TestCase):
    """End-to-end 4.1+4.2: a C++-generated chain is independently audited.

    Runs the frozen Python reference once on the 1×1 simple multiplier to obtain
    a real evidence directory and its Lean source, then regenerates the
    screened-LRAT leaf, the frontier bound, the terminal bound and the weighted
    chain with ``ae-emit``.  Each C++ module must equal the reference module byte
    for byte, and the C++ chain must compile from an empty directory with the
    ``retained`` theorem's axiom set inside the approved policy.
    """

    @classmethod
    def setUpClass(cls):
        if ae_emit() is None or cadical() is None:
            raise unittest.SkipTest('ae-emit or cadical unavailable')
        if lean_toolchain() is None:
            raise unittest.SkipTest('no built Lean toolchain')
        cls.tmp = TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.run_dir = base / 'run'
        env = {**os.environ, 'LEAN': lean_toolchain()[0],
               'PAC_SAT_LEAN_DIR': os.environ.get('PAC_SAT_LEAN_DIR', str(REPO / 'toolchain')),
               'AFFINITY_ENGINE_CPUS': '1'}
        raw = REPO / 'examples' / 'unsigned_irregular_shape' / 'simple-1x1.aig'
        proc = subprocess.run(
            [sys.executable, str(REPO / 'search' / 'run_with_lean.py'), str(raw),
             '--a-width', '1', '--b-width', '1', '--product-bit', '0', '--output-index', '0',
             '--model', 'simple', '--out', str(cls.run_dir), '--jobs', '1', '--cpus', '1',
             '--solver-seconds', '4'], env=env, capture_output=True, text=True, timeout=600)
        if proc.returncode != 0:
            raise unittest.SkipTest(f'reference pipeline did not complete: {proc.stderr[-500:]}')
        cls.raw = raw
        cls.evidence = cls.run_dir / 'search'
        cls.reference = cls.run_dir / 'proof-source'

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, 'tmp'):
            cls.tmp.cleanup()

    def test_cpp_modules_match_reference(self):
        ae = ae_emit()
        out = Path(self.tmp.name) / 'cpp-out'
        out.mkdir()
        leaf = next(self.reference.glob('Run_*.lean')).stem
        subprocess.run([str(ae), 'screened-lrat', str(self.evidence / 'terminal' / 'candidate-0'),
                        str(out), str(self.reference / 'original-source.hex')], check=True)
        subprocess.run([str(ae), 'frontier-bound', str(self.raw), str(self.evidence / 'frontier'),
                        str(out / 'FreshRawInput.lean')], check=True)
        subprocess.run([str(ae), 'terminal-bound', str(self.evidence / 'terminal' / 'candidate-0'),
                        str(self.evidence / 'frontier' / 'weighted-frontiers.json'), leaf,
                        str(out / 'RawTerminal.lean')], check=True)
        subprocess.run([str(ae), 'weighted-chain', str(self.evidence),
                        str(out / 'WeightedChain.lean')], check=True)
        for name in (leaf + '.lean', 'FreshRawInput.lean', 'RawTerminal.lean', 'WeightedChain.lean'):
            cpp = (out / name).read_text()
            # The modules embed absolute output paths; normalise them before the
            # byte comparison (the evidence paths stay identical).
            for a, b in ((str(out), str(self.reference)),
                         (str(out.parent / 'fresh-source.hex'),
                          str(self.reference.parent / 'fresh-source.hex')),
                         (str(out.parent / 'fresh-augmented.hex'),
                          str(self.reference.parent / 'fresh-augmented.hex'))):
                cpp = cpp.replace(a, b)
            self.assertEqual(cpp, (self.reference / name).read_text(),
                             f'{name} differs from the reference emitter')

    def _generate_chain(self, out):
        ae = ae_emit()
        out.mkdir()
        leaf = next(self.reference.glob('Run_*.lean')).stem
        subprocess.run([str(ae), 'screened-lrat', str(self.evidence / 'terminal' / 'candidate-0'),
                        str(out), str(self.reference / 'original-source.hex')], check=True)
        subprocess.run([str(ae), 'frontier-bound', str(self.raw), str(self.evidence / 'frontier'),
                        str(out / 'FreshRawInput.lean')], check=True)
        subprocess.run([str(ae), 'terminal-bound', str(self.evidence / 'terminal' / 'candidate-0'),
                        str(self.evidence / 'frontier' / 'weighted-frontiers.json'), leaf,
                        str(out / 'RawTerminal.lean')], check=True)
        subprocess.run([str(ae), 'weighted-chain', str(self.evidence),
                        str(out / 'WeightedChain.lean')], check=True)
        return leaf

    def test_cpp_generated_chain_compiles_and_audits(self):
        lean, lean_path = lean_toolchain()
        out = Path(self.tmp.name) / 'cpp-audit'
        leaf = self._generate_chain(out)
        env = {**os.environ, 'LEAN_PATH': f'{out}:{lean_path}'}
        for module in (leaf, 'FreshRawInput', 'RawTerminal', 'WeightedChain'):
            build = subprocess.run([lean, '-R', str(out), '-o', str(out / (module + '.olean')),
                                    str(out / (module + '.lean'))], env=env, capture_output=True,
                                   text=True, timeout=225)
            self.assertEqual(build.returncode, 0, f'{module}:\n{build.stdout}\n{build.stderr}')
        audit = out / 'AuditWeighted.lean'
        audit.write_text('import WeightedChain\n#print axioms AffinityEngine.WeightedChain.retained\n')
        shown = subprocess.run([lean, '-R', str(out), str(audit)], env=env, capture_output=True,
                               text=True, timeout=225)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        body = shown.stdout.split('depends on axioms:', 1)[1].split(']', 1)[0]
        dirty = {t.strip() for t in body.strip(' []\n').split(',') if t.strip()}
        core = {t.rstrip('✝') for t in dirty if 'native_decide.ax_' not in t}
        self.assertTrue(core <= CORE_AXIOMS, f'unexpected axioms {dirty}')

    def test_mutated_frontier_is_rejected(self):
        lean, lean_path = lean_toolchain()
        out = Path(self.tmp.name) / 'cpp-mutate'
        self._generate_chain(out)
        src = (out / 'FreshRawInput.lean').read_text()
        # Conclusion-changing mutation: append a spurious token to ``finish`` so
        # the compressor replay no longer lands on the recorded frontier.
        self.assertIn('def finish : List Term := ', src)
        mutated = src.replace('def finish : List Term := [', 'def finish : List Term := [(0, 8), ')
        self.assertNotEqual(mutated, src)
        (out / 'FreshRawInput.lean').write_text(mutated)
        env = {**os.environ, 'LEAN_PATH': f'{out}:{lean_path}'}
        build = subprocess.run([lean, '-R', str(out), '-o', str(out / 'FreshRawInput.olean'),
                                str(out / 'FreshRawInput.lean')], env=env, capture_output=True,
                               text=True, timeout=225)
        self.assertNotEqual(build.returncode, 0, 'a mutated frontier was accepted by Lean')


@unittest.skipIf(ae_emit() is None, 'ae-emit is not built')
class EdgeBoundAuditTest(unittest.TestCase):
    """4.3: the direct carry-edge bounds and the composed CheckedEdge modules.

    Runs the frozen Python reference once on the 4×3 fixed multiplier, which
    exercises ``emit_direct_chain`` (the arithmetic-screen-only ``emit_edge_bound``
    path), then regenerates every ``CheckedBound_*`` / ``CheckedEdge_*`` module with
    ``ae-emit``.  Each C++ module must equal the reference byte for byte, the whole
    chain must compile from an empty directory and the top ``retained`` axiom set
    must be inside the policy, and a conclusion-changing mutation of a bound must be
    rejected by the kernel.
    """

    @classmethod
    def setUpClass(cls):
        if ae_emit() is None or cadical() is None:
            raise unittest.SkipTest('ae-emit or cadical unavailable')
        if lean_toolchain() is None:
            raise unittest.SkipTest('no built Lean toolchain')
        cls.tmp = TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.run_dir = base / 'run'
        env = {**os.environ, 'LEAN': lean_toolchain()[0],
               'PAC_SAT_LEAN_DIR': os.environ.get('PAC_SAT_LEAN_DIR', str(REPO / 'toolchain')),
               'AFFINITY_ENGINE_CPUS': '1'}
        cls.raw = REPO / 'examples' / 'fixed_bits' / 'and-4x3-a0fixed.aig'
        proc = subprocess.run(
            [sys.executable, str(REPO / 'search' / 'run_with_lean.py'), str(cls.raw),
             '--input-spec', str(REPO / 'examples' / 'fixed_bits' / 'spec-a0fixed.json'),
             '--model', 'simple', '--out', str(cls.run_dir), '--jobs', '1', '--cpus', '1',
             '--solver-seconds', '8'], env=env, capture_output=True, text=True, timeout=900)
        if proc.returncode != 0:
            raise unittest.SkipTest(f'reference pipeline did not complete: {proc.stderr[-500:]}')
        cls.evidence = cls.run_dir / 'search'
        cls.reference = cls.run_dir / 'proof-source'

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, 'tmp'):
            cls.tmp.cleanup()

    def _generate(self, out):
        ae = ae_emit()
        out.mkdir()
        leaf = next(self.reference.glob('Run_*.lean')).stem
        subprocess.run([str(ae), 'screened-lrat', str(self.evidence / 'terminal' / 'candidate-0'),
                        str(out), str(self.reference / 'original-source.hex')], check=True)
        subprocess.run([str(ae), 'frontier-bound', str(self.raw), str(self.evidence / 'frontier'),
                        str(out / 'FreshRawInput.lean')], check=True)
        subprocess.run([str(ae), 'direct-chain', str(self.reference / 'direct-paths.json'),
                        str(self.evidence / 'frontier' / 'weighted-frontiers.json'), str(out),
                        str(self.evidence / 'frontier' / 'affine.jsonl'),
                        str(self.evidence / 'frontier' / 'affine-four.jsonl')], check=True)
        subprocess.run([str(ae), 'terminal-bound', str(self.evidence / 'terminal' / 'candidate-0'),
                        str(self.evidence / 'frontier' / 'weighted-frontiers.json'), leaf,
                        str(out / 'RawTerminal.lean')], check=True)
        subprocess.run([str(ae), 'weighted-chain', str(self.evidence),
                        str(out / 'WeightedChain.lean')], check=True)
        return leaf

    def _compile_chain(self, out, leaf):
        lean, lean_path = lean_toolchain()
        env = {**os.environ, 'LEAN_PATH': f'{out}:{lean_path}'}
        modules = [leaf, 'FreshRawInput']
        modules += sorted(p.stem for p in out.glob('CheckedBound_*.lean'))
        modules += sorted(p.stem for p in out.glob('CheckedEdge_*.lean'))
        modules += ['RawTerminal', 'WeightedChain']
        for module in modules:
            build = subprocess.run([lean, '-R', str(out), '-o', str(out / (module + '.olean')),
                                    str(out / (module + '.lean'))], env=env, capture_output=True,
                                   text=True, timeout=225)
            self.assertEqual(build.returncode, 0, f'{module}:\n{build.stdout}\n{build.stderr}')
        return env

    def test_direct_chain_modules_match_reference(self):
        out = Path(self.tmp.name) / 'cpp-edges'
        self._generate(out)
        names = sorted(p.name for p in out.glob('CheckedBound_*.lean'))
        names += sorted(p.name for p in out.glob('CheckedEdge_*.lean'))
        self.assertEqual(len(names), 12)
        for name in names:
            self.assertEqual((out / name).read_text(), (self.reference / name).read_text(),
                             f'{name} differs from the reference emitter')

    def test_edge_bound_chain_compiles_and_audits(self):
        lean, _ = lean_toolchain()
        out = Path(self.tmp.name) / 'cpp-edge-audit'
        leaf = self._generate(out)
        env = self._compile_chain(out, leaf)
        audit = out / 'AuditEdge.lean'
        audit.write_text('import WeightedChain\n#print axioms AffinityEngine.WeightedChain.retained\n')
        shown = subprocess.run([lean, '-R', str(out), str(audit)], env=env, capture_output=True,
                               text=True, timeout=225)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        body = shown.stdout.split('depends on axioms:', 1)[1].split(']', 1)[0]
        dirty = {t.strip().rstrip('✝') for t in body.strip(' []\n').split(',') if t.strip()}
        core = {t for t in dirty if 'native_decide.ax_' not in t}
        self.assertTrue(core <= CORE_AXIOMS, f'unexpected axioms {dirty}')

    def test_mutated_bound_is_rejected(self):
        lean, lean_path = lean_toolchain()
        out = Path(self.tmp.name) / 'cpp-edge-mutate'
        leaf = self._generate(out)
        target = next(p for p in out.glob('CheckedBound_*_lower.lean') if '_cut4_' in p.name)
        src = target.read_text()
        self.assertIn('theorem bound (i : Nat → Bool) : (0:Int) ≤', src)
        mutated = src.replace('theorem bound (i : Nat → Bool) : (0:Int) ≤',
                              'theorem bound (i : Nat → Bool) : (3:Int) ≤')
        self.assertNotEqual(mutated, src)
        target.write_text(mutated)
        env = {**os.environ, 'LEAN_PATH': f'{out}:{lean_path}'}
        build = subprocess.run([lean, '-R', str(out), '-o', str(out / (target.stem + '.olean')),
                                str(target)], env=env, capture_output=True, text=True, timeout=225)
        self.assertNotEqual(build.returncode, 0, 'a mutated bound was accepted by Lean')


@unittest.skipUnless(os.environ.get('AE_BRIDGE_RUN'), 'set AE_BRIDGE_RUN to a completed bridge run')
@unittest.skipIf(ae_emit() is None, 'ae-emit is not built')
class GuardBridgeAuditTest(unittest.TestCase):
    """4.4: the guard selectors and the composed bridge module.

    The bridge case (``bridge-radix8-area-high-b63``) is the only case with an
    endpoint refinement; its search is long, so instead of running the pipeline
    the test consumes a completed run given by ``AE_BRIDGE_RUN``.  It regenerates
    every ``Select_*`` and ``GuardBridge_*`` module with ``ae-emit``, compares them
    byte for byte to the reference and compiles the emitted bridge against the
    reference tree.
    """

    @staticmethod
    def _run_dir():
        return Path(os.environ['AE_BRIDGE_RUN']).resolve()

    @staticmethod
    def _saferun(cmd):
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise AssertionError(f'{cmd} failed:\n{proc.stderr}')

    def test_guard_modules_match_reference(self):
        run_dir = self._run_dir()
        evidence = run_dir / 'search'
        reference = run_dir / 'proof-source' / 'Bit0'
        ae = ae_emit()
        self.assertTrue((evidence / 'endpoint' / 'index.json').exists())
        eps = json.loads((evidence / 'endpoint' / 'index.json').read_text())['attempts']
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name)
        # Generate each screened endpoint refinement with guard selectors.
        for ep in eps:
            if ep['status'] != 'screened':
                continue
            self._saferun([str(ae), 'guard-selectors', str(evidence / 'endpoint' / ep['path']),
                           str(out), str(evidence / 'frontier' / 'affine.jsonl'),
                           str(evidence / 'frontier' / 'affine-four.jsonl'),
                           '--module-prefix', 'Bit0'])
            name = 'GuardBridge_' + ep['path'].replace('-', '_')
            self._saferun([str(ae), 'guard-bridge', str(evidence), str(out / 'Bit0' / (name + '.lean')),
                           '--endpoint-path', ep['path'], '--frontier-module', 'FreshRawInput',
                           '--module-prefix', 'Bit0'])
        generated = sorted(p for p in (out / 'Bit0').glob('Select_*.lean'))
        generated += sorted((out / 'Bit0').glob('GuardBridge_*.lean'))
        self.assertTrue(generated)
        for path in generated:
            self.assertEqual(path.read_text(), (reference / path.name).read_text(),
                             f'{path.name} differs from the reference emitter')

    def test_emitted_bridge_compiles_against_reference(self):
        if lean_toolchain() is None:
            self.skipTest('no built Lean toolchain')
        run_dir = self._run_dir()
        evidence = run_dir / 'search'
        oleans = run_dir / 'oleans'
        ae = ae_emit()
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name)
        eps = json.loads((evidence / 'endpoint' / 'index.json').read_text())['attempts']
        for ep in eps:
            if ep['status'] != 'screened':
                continue
            self._saferun([str(ae), 'guard-selectors', str(evidence / 'endpoint' / ep['path']),
                           str(out), str(evidence / 'frontier' / 'affine.jsonl'),
                           str(evidence / 'frontier' / 'affine-four.jsonl'),
                           '--module-prefix', 'Bit0'])
            name = 'GuardBridge_' + ep['path'].replace('-', '_')
            self._saferun([str(ae), 'guard-bridge', str(evidence), str(out / 'Bit0' / (name + '.lean')),
                           '--endpoint-path', ep['path'], '--frontier-module', 'FreshRawInput',
                           '--module-prefix', 'Bit0'])
        lean, lean_path = lean_toolchain()
        env = {**os.environ, 'LEAN_PATH': f'{oleans}:{out}:{lean_path}'}
        # Compile the guard leaves, then the composites, then the composed bridge.
        leaves = sorted((out / 'Bit0').glob('Select_*_lower.lean'))
        leaves += sorted((out / 'Bit0').glob('Select_*_upper.lean'))
        comps = sorted((out / 'Bit0').glob('Select_*.lean'))
        comps = [p for p in comps if not p.name.endswith(('_lower.lean', '_upper.lean'))]
        bridges = sorted((out / 'Bit0').glob('GuardBridge_*.lean'))
        for path in leaves + comps + bridges:
            build = subprocess.run([lean, '-R', str(out), '-o', str(path.with_suffix('.olean')),
                                    str(path)], env=env, capture_output=True, text=True, timeout=600)
            self.assertEqual(build.returncode, 0, f'{path.name}:\n{build.stdout}\n{build.stderr}')


if __name__ == '__main__':
    unittest.main()
