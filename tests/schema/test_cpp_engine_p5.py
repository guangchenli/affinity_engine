"""End-to-end Engine test (M5 P5): search + emit_proof through the public API.

Generates a frontier + candidate roster for the smallest example with the Python
front end (the one input that still comes from it, an accepted P2/P4 gap), then
drives `search` and `emit_proof` through the public `affinity_engine::Engine` via
the thin `affinity-engine-consumer`.  The Engine's committed search evidence is
then handed to the *Python* reference emitter and the two generated bundles are
compared, so the C++ wiring is differentially checked against the reference.

Skips unless the consumer binary, CaDiCaL, the extractor and the Python search
modules are all available.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SEARCH = REPO / 'search'
AIG = REPO / 'examples' / 'unsigned_irregular_shape' / 'simple-1x1.aig'
sys.path.insert(0, str(SEARCH))


def find(name, env, *candidates):
    if env.get(name) and Path(env[name]).exists():
        return Path(env[name])
    for c in candidates:
        if Path(c).exists():
            return Path(c)
    return None


class EngineHarness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.consumer = find('AE_ENGINE_P5', os.environ,
                            REPO / 'build' / 'cpp' / 'affinity-engine-consumer')
        cls.extractor = find('AE_EXTRACT', os.environ,
                             REPO / 'build' / 'cpp' / 'affinity-extract', REPO / 'affine-extract')
        cls.cadical = shutil.which('cadical')
        if not (cls.consumer and cls.extractor and cls.cadical):
            return
        try:
            import numpy  # noqa: F401
            import scipy  # noqa: F401
        except ImportError:
            cls.consumer = None

    def setUp(self):
        if not self.consumer:
            self.skipTest('consumer, extractor, cadical or scipy missing')
        self.tmp = Path(tempfile.mkdtemp(prefix='ae-p5-engine-'))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def exec_cmd(self, *cmd, cwd=None, env=None):
        proc = subprocess.run([str(x) for x in cmd], cwd=cwd or REPO,
                              env=env or dict(os.environ, AFFINITY_ENGINE_CPUS='1'),
                              capture_output=True, text=True, timeout=1800)
        return proc

    def build_inputs(self):
        inputs = self.tmp / 'inputs'
        inputs.mkdir()
        env = dict(os.environ, PYTHONPATH=str(SEARCH), AFFINITY_ENGINE_CPUS='1')
        layout = ['--a-width', '1', '--b-width', '1', '--product-bit', '0', '--output-index', '0']
        frontier = inputs / 'frontier'
        proc = self.exec_cmd(sys.executable, SEARCH / 'run_raw_frontier.py', AIG, *layout,
                        '--solver', self.cadical, '--affine-extractor', self.extractor,
                        '--model', 'simple', '--out', frontier, cwd=SEARCH, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr[-500:])
        # Aggregate the affine banks exactly as run_search.py/run_hybrid.py.
        wide = frontier / 'affine-four.jsonl'
        augfour = frontier / 'affine-aug-four.jsonl'
        augbase = frontier / 'affine-aug.jsonl'
        for args, out in (([str(AIG), '--four'], wide),
                          ([str(frontier / 'augmented.aig'), '--four'], augfour),
                          ([str(frontier / 'augmented.aig')], augbase)):
            proc = self.exec_cmd(self.extractor, *args)
            self.assertEqual(proc.returncode, 0, proc.stderr[-200:])
            out.write_text(proc.stdout)
        (frontier / 'affine.jsonl').write_text(
            (frontier / 'affine.jsonl').read_text() + augbase.read_text())
        wide.write_text(wide.read_text() + augfour.read_text())
        proc = self.exec_cmd(sys.executable, SEARCH / 'run_carry_discovery.py', AIG, frontier,
                        '--out', inputs / 'candidates', '--jobs', '1', cwd=SEARCH, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr[-500:])
        spec = REPO / 'tests' / 'schema' / 'golden'
        self._spec = self.tmp / 'spec.json'
        from input_spec import legacy_unsigned
        self._spec.write_text(legacy_unsigned(1, 1, 0, 0).canonical_json())
        return inputs


class EngineEndToEndTest(EngineHarness):
    def test_prove_and_reference(self):
        inputs = self.build_inputs()
        run = self.tmp / 'run'
        proc = self.exec_cmd(self.consumer, 'prove', '--raw', AIG, '--spec', self._spec,
                        '--inputs', inputs, '--workspace', run, '--solver', self.cadical,
                        '--seconds', '4')
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr[-500:])
        result = json.loads(proc.stdout)
        self.assertTrue(result['ok'])
        self.assertEqual(result['entry_module'], 'WeightedChain')
        self.assertTrue((run / 'run-manifest.json').is_file())
        # The Engine search evidence is self-contained (frontier inside it).
        self.assertTrue((run / 'search' / 'frontier' / 'summary.json').is_file())

        # Reference: the Python emitter over the *same* engine evidence.
        ref = self.tmp / 'reference'
        env = dict(os.environ, PYTHONPATH=str(SEARCH), AFFINITY_ENGINE_CPUS='1')
        proc = self.exec_cmd(sys.executable, SEARCH / 'prepare_lean.py', AIG, run / 'search', ref,
                        '--solver', self.cadical, cwd=SEARCH, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr[-800:])
        # Compare the ported subset byte for byte after normalising the embedded
        # output paths (the modules embed include_str paths).
        import re
        produced = run / 'proof'
        mismatches = []
        for name in ['FreshRawInput.lean', 'RawTerminal.lean', 'WeightedChain.lean']:
            a = (produced / name).read_text()
            b = (ref / name).read_text()
            for x, y in ((str(produced), str(ref)),):
                a = a.replace(x, y)
            if a != b:
                mismatches.append(name)
        leaf = [p.name for p in produced.glob('Run_*.lean')]
        ref_leaf = [p.name for p in ref.glob('Run_*.lean')]
        self.assertEqual(leaf, ref_leaf, 'the terminal leaf name must match the reference')
        self.assertEqual(mismatches, [], f'engine bundle diverged from the reference: {mismatches}')


class EngineIdentityTest(EngineHarness):
    """Audit #3 R1: the Engine must bind the request to the prepared inputs."""

    def test_mismatched_specification_is_rejected(self):
        inputs = self.build_inputs()
        run = self.tmp / 'run-cross'
        from input_spec import legacy_unsigned
        wrong = self.tmp / 'wrong-spec.json'
        # A 2x2 spec can never describe the 1x1 frontier that was prepared.
        wrong.write_text(legacy_unsigned(2, 2, 3, 0).canonical_json())
        proc = self.exec_cmd(self.consumer, 'search', '--raw', AIG, '--spec', wrong,
                        '--inputs', inputs, '--workspace', run, '--solver', self.cadical,
                        '--seconds', '4')
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr[-500:])
        result = json.loads(proc.stdout)
        self.assertFalse(result['ok'])
        self.assertEqual(result['stage'], 'search')
        self.assertFalse((run / 'search' / 'stage-manifest.json').is_file(),
                         'a cross-specification search must not commit a success marker')

    def test_whole_word_request_is_rejected(self):
        # Audit #4 F2: the single-bit Engine search must not submit one bit's
        # success under a whole-word identity.
        inputs = self.build_inputs()
        run = self.tmp / 'run-word'
        from input_spec import legacy_unsigned
        base = legacy_unsigned(1, 1, 0, 0)
        word = {'word_version': 1, 'base': base.obj(),
                'po_map': [{'output_index': 0, 'result_bit': 0}]}
        word_spec = self.tmp / 'word.json'
        word_spec.write_text(json.dumps(word, sort_keys=True, separators=(',', ':')))
        proc = self.exec_cmd(self.consumer, 'search', '--raw', AIG, '--spec', word_spec,
                        '--inputs', inputs, '--workspace', run, '--solver', self.cadical,
                        '--seconds', '4')
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr[-500:])
        result = json.loads(proc.stdout)
        self.assertFalse(result['ok'])
        self.assertIn('whole-word', result['reason'])
        self.assertFalse((run / 'search' / 'stage-manifest.json').is_file(),
                         'a whole-word request must not commit a single-bit success')

    def test_edited_summary_output_index_is_rejected(self):
        # Audit #4 F3: a summary whose top-level output_index was edited must not
        # be executed verbatim while the receipt keeps the request's identity.
        inputs = self.build_inputs()
        run = self.tmp / 'run-po'
        summary = inputs / 'frontier' / 'summary.json'
        doc = json.loads(summary.read_text())
        doc['output_index'] = 1
        summary.write_text(json.dumps(doc))
        proc = self.exec_cmd(self.consumer, 'search', '--raw', AIG, '--spec', self._spec,
                        '--inputs', inputs, '--workspace', run, '--solver', self.cadical,
                        '--seconds', '4')
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr[-500:])
        result = json.loads(proc.stdout)
        self.assertFalse(result['ok'])
        self.assertEqual(result['stage'], 'search')
        self.assertFalse((run / 'search' / 'stage-manifest.json').is_file(),
                         'an edited output_index must not commit a success marker')

    def test_recovery_rounds_budget_is_honoured(self):
        # R6: the caller's recovery-rounds budget reaches the driver.  The 1x1
        # case closes on the first terminal, so 0/1/default must all agree.
        inputs = self.build_inputs()
        outcomes = []
        for rounds in ('0', '1', None):
            run = self.tmp / f'run-rounds-{rounds}'
            cmd = [self.consumer, 'search', '--raw', AIG, '--spec', self._spec,
                   '--inputs', inputs, '--workspace', run, '--solver', self.cadical,
                   '--seconds', '4']
            if rounds is not None:
                cmd += ['--recovery-rounds', rounds]
            proc = self.exec_cmd(*cmd)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr[-500:])
            outcomes.append(json.loads(proc.stdout)['closed'])
        self.assertEqual(outcomes, [True, True, True])


class EngineFaultMatrixTest(EngineHarness):
    """G3 clean-consumer faults: timeout, no success marker, repeated call."""

    def test_timeout_leaves_no_success_marker(self):
        inputs = self.build_inputs()
        run = self.tmp / 'run-timeout'
        # A zero wall budget expires before the first candidate: Stage::Timeout.
        proc = self.exec_cmd(self.consumer, 'search', '--raw', AIG, '--spec', self._spec,
                        '--inputs', inputs, '--workspace', run, '--solver', self.cadical,
                        '--seconds', '4', '--wall-seconds', '0')
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr[-500:])
        result = json.loads(proc.stdout)
        self.assertFalse(result['ok'])
        self.assertEqual(result['stage'], 'timeout')
        self.assertFalse((run / 'search' / 'stage-manifest.json').is_file(),
                         'a timed-out search must not commit a success marker')

    def test_repeated_search_is_rejected(self):
        inputs = self.build_inputs()
        run = self.tmp / 'run-repeat'
        first = self.exec_cmd(self.consumer, 'search', '--raw', AIG, '--spec', self._spec,
                         '--inputs', inputs, '--workspace', run, '--solver', self.cadical,
                         '--seconds', '4')
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr[-500:])
        # A second, non-recover call on the same committed workspace is refused
        # without disturbing the committed stage.
        second = self.exec_cmd(self.consumer, 'search', '--raw', AIG, '--spec', self._spec,
                          '--inputs', inputs, '--workspace', run, '--solver', self.cadical,
                          '--seconds', '4')
        self.assertEqual(second.returncode, 1, second.stdout + second.stderr[-500:])
        self.assertFalse(json.loads(second.stdout)['ok'])
        self.assertTrue((run / 'search' / 'stage-manifest.json').is_file(),
                        'the committed stage survives the refused repeat')


if __name__ == '__main__':
    unittest.main()
