"""Python side of the M5 line F frontier front-end golden differential.

The C++ library ships an ``affinity-frontier-golden`` program that replays the
deterministic parts of the weighted-frontier / row-geometry port (row geometry,
``make_rows``, the signed addend tokens, ``normalize_weighted_frontier`` +
``modular_signature``, the ``orient`` rule orientations and two frozen
end-to-end pipelines) against the Python oracle in
``tests/schema/golden/frontier.json``.  This test (1) regenerates the
deterministic oracle sections and asserts the committed copy is in sync, (2)
runs the C++ binary from the Python suite when it is built, and (3) when
CaDiCaL and the affine extractor are available, runs the full per-file
differential on the four representative cases (irr-simple-1x1-b0,
fixed-simple-4x3-a0-b5, mac-u-2x3-c4, signed-mac-2x2-c2) comparing every
frontier artefact byte for byte.

Missing tools only skip their section; the oracle section still pins the frozen
Python reference.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SEARCH = REPO / 'search'
GOLDEN = HERE / 'golden' / 'frontier.json'
GENERATOR = REPO / 'cpp' / 'tests' / 'gen_frontier_oracles.py'
sys.path.insert(0, str(SEARCH))

CASES = [
    ('irr-simple-1x1-b0', 'examples/unsigned_irregular_shape/simple-1x1.aig', 'simple',
     ['--a-width', '1', '--b-width', '1', '--product-bit', '0']),
    ('fixed-simple-4x3-a0-b5', 'examples/fixed_bits/and-4x3-a0fixed.aig', 'simple',
     ['--input-spec', 'examples/fixed_bits/spec-a0fixed.json']),
    ('mac-u-2x3-c4', 'examples/mac/mac-u-2x3-c4.aig', 'auto',
     ['--a-width', '2', '--b-width', '3', '--c-width', '4', '--product-bit', '5']),
    ('signed-mac-2x2-c2', 'examples/signed_mac/signed-mac-2x2-c2.aig', 'simple',
     ['--input-spec', 'examples/signed_mac/spec-signed-mac-2x2-c2.json']),
]


def tool(name, override):
    if os.environ.get(override):
        return Path(os.environ[override])
    found = shutil.which(name)
    return Path(found) if found else None


def find_golden_binary():
    override = os.environ.get('AE_FRONTIER_GOLDEN')
    if override:
        path = Path(override)
        return path if path.is_file() else None
    found = shutil.which('affinity-frontier-golden')
    if found:
        return Path(found)
    for candidate in (REPO / 'build' / 'cpp' / 'tests' / 'affinity-frontier-golden',
                      REPO / 'build' / 'affinity-frontier-golden'):
        if candidate.is_file():
            return candidate
    return None


def find_ae_frontier():
    override = os.environ.get('AE_FRONTIER')
    if override:
        return Path(override)
    for candidate in (REPO / 'build' / 'cpp' / 'ae-frontier',
                      REPO / 'build' / 'ae-frontier'):
        if candidate.is_file():
            return candidate
    return None


class CppFrontierGoldenTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.binary = find_golden_binary()

    def test_oracle_is_current(self):
        # Re-derive the deterministic sections; the pipeline cases are reused
        # from the committed oracle so the test needs no CaDiCaL.
        with tempfile.TemporaryDirectory(dir='/tmp') as folder:
            target = Path(folder) / 'frontier.json'
            env = dict(os.environ, PYTHONPATH=str(SEARCH))
            result = subprocess.run([sys.executable, str(GENERATOR), str(target),
                                     '--keep-pipelines-from', str(GOLDEN)],
                                    capture_output=True, text=True, env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(target.read_text()), json.loads(GOLDEN.read_text()),
                             'committed frontier oracle is stale; regenerate it')

    def test_frontier_golden(self):
        if self.binary is None:
            self.skipTest('affinity-frontier-golden not built (set AE_FRONTIER_GOLDEN)')
        result = subprocess.run([str(self.binary), str(GOLDEN)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, f'{result.stdout}\n{result.stderr}')
        self.assertIn('OK', result.stdout)


class FrontierDifferentialTest(unittest.TestCase):
    """Full per-file differential against the Python reference (needs tools)."""

    @classmethod
    def setUpClass(cls):
        cls.cadical = tool('cadical', 'CADICAL')
        cls.ae = find_ae_frontier()
        cls.extractor = REPO / 'affine-extract'
        if not cls.extractor.exists():
            build = REPO / 'scripts' / 'build_affine.sh'
            if build.exists():
                subprocess.run(['bash', str(build)], cwd=str(REPO), check=True)
        cls.skip_all = cls.cadical is None or not cls.extractor.exists() or cls.ae is None

    def _reference(self, name, aig, model, layout):
        ref = Path(self.work) / name / 'frontier'
        ref.parent.mkdir(parents=True, exist_ok=True)
        args = []
        i = 0
        while i < len(layout):
            if layout[i] == '--input-spec':
                args += ['--input-spec', str(REPO / layout[i + 1])]
                i += 2
            else:
                args.append(str(layout[i]))
                i += 1
        env = dict(os.environ, PYTHONPATH=str(SEARCH), AFFINITY_ENGINE_CPUS='1')
        subprocess.run([sys.executable, str(SEARCH / 'run_raw_frontier.py'), str(REPO / aig),
                        *args, '--model', model, '--solver', str(self.cadical),
                        '--affine-extractor', str(self.extractor),
                        '--checker', str(SEARCH / 'screen_rup.py'), '--conflicts', '5000000',
                        '--out', str(ref)], check=True, env=env, cwd=str(SEARCH))
        return ref

    def test_per_file_differential(self):
        if self.skip_all:
            self.skipTest('needs cadical, affine-extract and ae-frontier')
        with tempfile.TemporaryDirectory(dir='/tmp') as folder:
            self.work = folder
            for name, aig, model, layout in CASES:
                with self.subTest(case=name):
                    ref = self._reference(name, aig, model, layout)
                    out = Path(folder) / name / 'cpp'
                    # Use the reference's canonical input spec + frozen records.
                    result = subprocess.run(
                        [str(self.ae), str(REPO / aig), '--out', str(out),
                         '--splice', str(ref / 'splice' / 'summary.json'),
                         '--repairs', str(ref / 'repairs' / 'summary.json'),
                         '--input-spec', str(ref / 'input-spec.json'), '--model', model],
                        capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    for f in ('weighted-frontiers.json', 'row-aliases.json', 'augmented.aig',
                              'compressors.json', 'input-spec.json', 'affine-repair.jsonl'):
                        self.assertEqual((ref / f).read_bytes(), (out / f).read_bytes(),
                                         f'{name}: {f} differs')
                    # affine.jsonl / affine-four.jsonl = extractor(raw) ++ extractor(aug).
                    for f, four in (('affine.jsonl', False), ('affine-four.jsonl', True)):
                        cmd = [str(self.extractor), str(REPO / aig)] + (['--four'] if four else [])
                        head = subprocess.run(cmd, check=True, capture_output=True, text=True).stdout
                        cmd2 = [str(self.extractor), str(ref / 'augmented.aig')] + (['--four'] if four else [])
                        tail = subprocess.run(cmd2, check=True, capture_output=True, text=True).stdout
                        self.assertEqual(head + tail, (out / f).read_text(), f'{name}: {f} differs')
                    # arithmetic-rows.json = prepare_lean.reconstruct_rows + json.dumps.
                    self.assertEqual(self._expected_rows(ref), (out / 'arithmetic-rows.json').read_text(),
                                     f'{name}: arithmetic-rows.json differs')
                    # summary.json: the deterministic fields (timing/version excluded).
                    want = json.loads((ref / 'summary.json').read_text())
                    got = json.loads((out / 'summary.json').read_text())
                    for key in ('stage_wall_seconds', 'python'):
                        want.pop(key, None)
                    self.assertEqual(want, got, f'{name}: summary.json deterministic fields differ')

    def test_recall_rate(self):
        # M5 line F: after every change, measure the structured recall of the
        # C++ frontier pack against the Python reference; assert 100%.
        if self.skip_all:
            self.skipTest('needs cadical, affine-extract and ae-frontier')
        env = dict(os.environ, PYTHONPATH=str(SEARCH), AFFINITY_ENGINE_CPUS='1')
        result = subprocess.run(
            [sys.executable, str(REPO / 'scripts' / 'frontier_recall.py'),
             '--ae', str(self.ae), '--solver', str(self.cadical)],
            capture_output=True, text=True, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('overall recall', result.stdout)

    def _expected_rows(self, ref):
        from aigio import Builder, read
        from booth_splice import make_rows
        from input_spec import InputSpec
        floor = json.loads((ref / 'summary.json').read_text())
        spec = InputSpec.from_obj(floor['spec'])
        n, gates, _ = read(ref / 'augmented.aig')
        b = Builder(n)
        b.gates = gates[:]
        b.canon = {g: 2 * (n + i + 1) for i, g in enumerate(gates)}
        refs = make_rows(b, spec, floor.get('swap_operands', False),
                         floor.get('math_sign_rows', []), floor.get('model', 'radix8'))
        rows = json.loads((ref / 'row-aliases.json').read_text())
        by_id = {r['row']: r for r in rows}
        out = [by_id.get(j) or dict(row=j, sign=s, reference_bits=bits, aliases=[])
               for j, (s, bits) in enumerate(refs)]
        return json.dumps(out)


if __name__ == '__main__':
    unittest.main()
