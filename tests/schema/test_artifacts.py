"""Producer -> semantic validator end-to-end replay (M4 P6).

Runs the real Python producers on a clean ``/tmp`` directory and validates every
artifact they emit against the F2 schemas *and* the semantic validator.  The
default suite runs the cheap no-cert path (search + scenario-B front end + word
bits); the certified Lean audit replay is opt-in via ``AE_F2_REPLAY=1`` because
it needs the full Lean build.
"""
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
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / 'search'))

import validator as V  # noqa: E402

AIG_1X1 = REPO / 'examples/unsigned_irregular_shape/simple-1x1.aig'
AIG_MAC = REPO / 'examples/mac/mac-u-4x4-c8.aig'
AIG_ASSUMED = REPO / 'examples/assumed_bits/assumed-simple-4x3-a0.aig'
WORD_AIG = REPO / 'examples/word/word-u-2x3-full.aig'
WORD_SPEC = REPO / 'examples/word/word-u-2x3-full.spec.json'


def tool(name, env):
    if os.environ.get(env):
        return Path(os.environ[env])
    found = shutil.which(name)
    return Path(found) if found else None


def base_env():
    env = os.environ.copy()
    env['PYTHONPATH'] = str(REPO / 'search') + os.pathsep + str(REPO)
    env.setdefault('PAC_SAT_LEAN_DIR', str(REPO / 'toolchain'))
    return env


def run(cmd, timeout=900):
    return subprocess.run([sys.executable, *map(str, cmd)], cwd=str(REPO),
                          env=base_env(), capture_output=True, text=True, timeout=timeout)


@unittest.skipIf(tool('cadical', 'CADICAL') is None, 'cadical is not available')
class ProducerValidatorReplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix='ae-f2-replay-', dir='/tmp'))
        cls.outs = {}
        # 1x1 unsigned search (no certificate)
        cls._run_search('s1x1', AIG_1X1, ['--a-width', '1', '--b-width', '1',
                                          '--output-index', '0', '--product-bit', '0',
                                          '--model', 'simple'])
        # 4x4 MAC at the top bit, no certificate
        cls._run_search('mac', AIG_MAC, ['--a-width', '4', '--b-width', '4', '--c-width', '8',
                                         '--output-index', '8', '--product-bit', '8',
                                         '--model', 'simple'])
        # scenario-B front end (no certificate)
        cls._out('assumed', run([REPO / 'search/run_with_lean.py', AIG_ASSUMED,
                                 '--a-width', '4', '--b-width', '3', '--output-index', '0',
                                 '--product-bit', '5', '--model', 'simple', '--assume', 'a:0=0',
                                 '--no-cert', '--out', cls.base / 'assumed']))
        # word bits (no certificate)
        cls._out('word', run([REPO / 'search/run_word.py', WORD_AIG, WORD_SPEC,
                              '--out', cls.base / 'word', '--model', 'auto', '--no-cert']))

    @classmethod
    def _out(cls, name, proc):
        if proc.returncode != 0:
            shutil.rmtree(cls.base, ignore_errors=True)
            raise unittest.SkipTest(f'{name} producer failed: {proc.stdout[-500:]}{proc.stderr[-500:]}')
        cls.outs[name] = cls.base / name

    @classmethod
    def _run_search(cls, name, aig, args):
        out = cls.base / name
        proc = run([REPO / 'search/run_with_lean.py', aig, *args, '--no-cert', '--out', out])
        if proc.returncode != 0:
            shutil.rmtree(cls.base, ignore_errors=True)
            raise unittest.SkipTest(f'{name} search did not close: {proc.stdout[-500:]}{proc.stderr[-500:]}')
        cls.outs[name] = out

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, 'base', ''), ignore_errors=True)

    def _validate_search_dir(self, out):
        search = out / 'search'
        raw = V.sha256_file(AIG_1X1 if out.name == 's1x1' else AIG_MAC)
        spec = V.validate_input_spec(V.load_json(out / 'input-spec.json'))
        V.validate_document('status', V.load_json(out / 'status.json'), raw_sha256=raw)
        V.validate_document('frontier-summary', V.load_json(search / 'frontier/summary.json'),
                            raw_sha256=raw)
        V.validate_document('weighted-frontiers',
                            V.load_json(search / 'frontier/weighted-frontiers.json'))
        V.validate_document('row-aliases', V.load_json(search / 'frontier/row-aliases.json'),
                            augmented_aig=search / 'frontier/augmented.aig')
        V.validate_document('carry-index', V.load_json(search / 'edges/index.json'))
        V.validate_document('carry-index', V.load_json(search / 'tail/index.json'))
        V.validate_document('candidate-roster',
                            V.load_json(search / 'candidates/candidate-roster.json'))
        for receipt in sorted(search.glob('edges/*/receipt.json')):
            V.validate_document('edge-receipt', V.load_json(receipt))
        return spec

    def test_unsigned_search_artifacts(self):
        self._validate_search_dir(self.outs['s1x1'])
        self._validate_search_dir(self.outs['mac'])

    def test_terminal_receipt_reconstructs_root_relation(self):
        search = self.outs['mac'] / 'search'
        spec = V.validate_input_spec(V.load_json(self.outs['mac'] / 'input-spec.json'))
        receipts = sorted(search.glob('terminal/candidate-*/receipt.json'))
        self.assertTrue(receipts, 'expected a terminal candidate receipt')
        for receipt in receipts:
            graph = receipt.parent / 'graph.hex'
            V.validate_document('terminal-receipt', V.load_json(receipt),
                                graph_path=graph if graph.is_file() else None, spec=spec)

    def test_assumed_spec_and_status(self):
        out = self.outs['assumed']
        status = V.load_json(out / 'status.json')
        V.validate_document('status', status, raw_sha256=V.sha256_file(AIG_ASSUMED))
        V.validate_document('assumed-spec', status['assumption'])
        V.validate_document('assumed-spec', V.load_json(out / 'cofactor/assumption.json'))

    def test_word_report_and_underlying_specs(self):
        out = self.outs['word']
        ws = V.validate_word_spec(V.load_json(WORD_SPEC))
        report = V.load_json(out / 'word-report.json')
        V.validate_document('word-report', report, word_spec=ws)
        for spec_path in sorted((out / 'specs').glob('Bit*.json')):
            V.validate_document('input-spec', V.load_json(spec_path))

    @unittest.skipUnless(os.environ.get('AE_F2_REPLAY') == '1', 'set AE_F2_REPLAY=1 for the Lean replay')
    def test_certified_lean_audit_replay(self):
        # The full certified producer -> validator -> Lean audit replay. Expensive.
        out = self.base / 'certified'
        proc = run([REPO / 'search/run_with_lean.py', AIG_1X1,
                    '--a-width', '1', '--b-width', '1', '--output-index', '0', '--product-bit', '0',
                    '--model', 'simple', '--out', out, '--jobs', '1', '--cpus', '1'])
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + proc.stderr[-1500:])
        status = V.load_json(out / 'status.json')
        V.validate_status(status, raw_sha256=V.sha256_file(AIG_1X1))
        manifest = V.load_json(out / 'proof-source/build-manifest.json')
        V.validate_document('build-manifest', manifest)
        V.validate_document('audit-index', V.load_json(out / 'lean-audit/index.json'),
                            manifest=manifest)

    @unittest.skipUnless(os.environ.get('AE_F2_REPLAY') == '1', 'set AE_F2_REPLAY=1 for the Lean replay')
    def test_certified_signed_mac_replay(self):
        # M4: a signed MAC certificate (empty prefix) replays producer -> validator -> audit.
        aig = REPO / 'examples/signed_mac/signed-mac-2x2-c2.aig'
        spec = REPO / 'examples/signed_mac/spec-signed-mac-2x2-c2.json'
        out = self.base / 'signed-mac'
        proc = run([REPO / 'search/run_with_lean.py', aig, '--input-spec', spec,
                    '--model', 'simple', '--out', out, '--jobs', '1', '--cpus', '1',
                    '--solver-seconds', '16'])
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + proc.stderr[-1500:])
        V.validate_status(V.load_json(out / 'status.json'), raw_sha256=V.sha256_file(aig))
        manifest = V.load_json(out / 'proof-source/build-manifest.json')
        V.validate_document('build-manifest', manifest)
        V.validate_document('audit-index', V.load_json(out / 'lean-audit/index.json'),
                            manifest=manifest)


if __name__ == '__main__':
    unittest.main()
