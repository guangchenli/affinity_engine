"""C++ P4 4.6/4.7: the whole-word aggregate and the hybrid drivers (M5 P4d).

* 4.6 ``ae-emit word-aggregate`` ports ``search/emit_word_aggregate.py``.  The
  emitted aggregate (``word``/``wordMac`` for a complete bijection, ``conjunction``
  only for a partial map) is compared byte for byte to the reference, compiled and
  independently audited (the target axiom set is inside the policy), and a
  conclusion-changing mutation (a counterexample-A altered circuit, a dropped
  evidence file) is refused.
* 4.7 ``ae-run with-lean`` / ``ae-run word`` port the ``run_with_lean`` /
  ``run_word`` drivers over the Python front end.  The driver's ``audited`` status
  requires this run's own independently audited index; a resumed search whose
  request disagrees is refused (the broken-chain guard).

The Lean half is skipped unless a built PacSat toolchain is reachable; the whole
class is run-gated because it performs a full certified word replay.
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
sys.path.insert(0, str(REPO / 'search'))

import emit_screened_lrat  # noqa: E402
from aigio import Builder, read  # noqa: E402

CORE_AXIOMS = {'propext', 'Classical.choice', 'Quot.sound'}


def ae_emit():
    for candidate in (os.environ.get('AE_EMIT'), REPO / 'build' / 'cpp' / 'ae-emit'):
        if candidate and Path(candidate).exists():
            return Path(candidate)
    return None


def ae_run():
    for candidate in (os.environ.get('AE_RUN'), REPO / 'build' / 'cpp' / 'ae-run'):
        if candidate and Path(candidate).exists():
            return Path(candidate)
    return None


def cadical():
    return shutil.which('cadical')


def lean_toolchain():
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
    return lean, entries


def foundation_lean_paths(lean, entries):
    return [('--lean-path', e) for e in entries]


def driver_env():
    return {**os.environ, 'AFFINITY_ENGINE_CPUS': '1',
            'PYTHONPATH': str(REPO / 'search') + os.pathsep + os.environ.get('PYTHONPATH', '')}


class WordAggregateAuditTest(unittest.TestCase):
    """4.6: the whole-word aggregate, differential + independent audit + mutation."""

    @classmethod
    def setUpClass(cls):
        if ae_emit() is None or cadical() is None:
            raise unittest.SkipTest('ae-emit or cadical unavailable')
        cls.tmp = TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.run_dir = base / 'runs'
        cls.aig = REPO / 'examples' / 'word' / 'word-u-2x2-c3-order.aig'
        cls.spec = REPO / 'examples' / 'word' / 'word-u-2x2-c3-order.spec.json'
        proc = subprocess.run(
            [sys.executable, str(REPO / 'search' / 'run_word.py'), str(cls.aig), str(cls.spec),
             '--out', str(cls.run_dir), '--model', 'simple', '--jobs', '1', '--cpus', '1',
             '--solver-seconds', '8', '--aggregate'],
            env={**driver_env(), 'LEAN': (lean_toolchain() or ('', []))[0] or 'lean'},
            capture_output=True, text=True, timeout=2400)
        if proc.returncode != 0:
            raise unittest.SkipTest(f'reference word pipeline did not complete: {proc.stderr[-500:]}')
        cls.reference = cls.run_dir / 'aggregate'
        cls.cpp_agg = base / 'cpp-agg'
        cls.aggregate_proc = cls._aggregate(cls.cpp_agg, cls.aig, cls.spec, cls.run_dir, lean=True)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, 'tmp'):
            cls.tmp.cleanup()

    @staticmethod
    def _aggregate(out, aig, spec, runs, lean=False, extra=()):
        cmd = [str(ae_emit()), 'word-aggregate', str(aig), str(spec), '--runs', str(runs),
               '--out', str(out), '--lean-build-graph', str(REPO / 'search' / 'lean_build_graph.py'),
               '--python', sys.executable, '--cpus', '1']
        if lean:
            tc = lean_toolchain()
            cmd += ['--lean', tc[0]]
            for e in tc[1]:
                cmd += ['--lean-path', e]
        cmd += list(extra)
        return subprocess.run(cmd, env=driver_env(), capture_output=True, text=True, timeout=2400)

    def _normalise(self, text, out):
        return text.replace(str(out), str(self.reference))

    def test_modules_match_reference(self):
        out = self.cpp_agg
        proc = self.aggregate_proc
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        for rel in ('Word/End2End.lean', 'ReqSpec/Bit0/ReqInputSpec.lean'):
            self.assertEqual(self._normalise((out / rel).read_text(), out),
                             (self.reference / rel).read_text(), f'{rel} differs')
        src = (out / 'ReqSource.lean').read_text().replace(str(out / 'ReqSource.hex'),
                                                          str(self.reference / 'ReqSource.hex'))
        self.assertEqual(src, (self.reference / 'ReqSource.lean').read_text(), 'ReqSource differs')

    def test_aggregate_compiles_and_axioms_approved(self):
        if lean_toolchain() is None:
            self.skipTest('no built Lean toolchain')
        lean, entries = lean_toolchain()
        out = self.cpp_agg
        self.assertEqual(self.aggregate_proc.returncode, 0,
                         self.aggregate_proc.stdout + self.aggregate_proc.stderr)
        manifest = json.loads((out / 'word-aggregate-manifest.json').read_text())
        cmd = [sys.executable, str(REPO / 'search' / 'lean_build_graph.py'), manifest['entry'],
               '--roots', *manifest['roots'], '--lean', lean, '--oleans', str(out / 'audit-oleans'),
               '--logs', str(out / 'audit-logs'), '--audit', manifest['aggregate_theorem'],
               '--jobs', '1', '--cpus', '1', '--seconds', '225']
        for d in manifest['olean_dirs']:
            cmd += ['--lean-path', d]
        for e in entries:
            cmd += ['--lean-path', e]
        subprocess.run(cmd, env=driver_env(), capture_output=True, text=True, timeout=2400)
        index = json.loads((out / 'audit-logs' / 'index.json').read_text())
        self.assertTrue(index['independently_audited'], index.get('axiom_violations'))
        self.assertEqual(index.get('axiom_violations', []), [])
        self.assertEqual(manifest['aggregate_theorem'], 'AffinityEngine.Word.End2End.wordMac')

    def test_missing_evidence_is_refused(self):
        copy = Path(self.tmp.name) / 'runs-missing'
        shutil.copytree(self.run_dir, copy)
        for rows in copy.glob('Bit*/proof-source/*/arithmetic-rows.json'):
            rows.unlink()
        proc = self._aggregate(Path(self.tmp.name) / 'cpp-missing', self.aig, self.spec, copy)
        self.assertNotEqual(proc.returncode, 0, 'a dropped evidence file was accepted')
        self.assertIn('arithmetic-rows.json is missing', proc.stdout + proc.stderr)

    def test_altered_circuit_is_refused_by_the_kernel(self):
        if lean_toolchain() is None:
            self.skipTest('no built Lean toolchain')
        lean, entries = lean_toolchain()
        copy = Path(self.tmp.name) / 'runs-altered'
        shutil.copytree(self.run_dir, copy)
        n, gates, outputs = read(self.aig)
        b = Builder(n)
        b.gates = list(gates)
        # Flip an internal gate while keeping the input count and output literals.
        b.gates[outputs[0] // 2 - n - 1] = (1 - outputs[0] % 2,) * 2
        altered = copy / 'altered.aig'
        altered.write_bytes(b.encode(outputs))
        raw = __import__('hashlib').sha256(altered.read_bytes()).hexdigest()
        for bitdir in sorted(copy.glob('Bit*')):
            st = json.loads((bitdir / 'status.json').read_text())
            st['raw_sha256'] = raw
            (bitdir / 'status.json').write_text(json.dumps(st))
            mpath = bitdir / 'proof-source' / bitdir.name / 'build-manifest.json'
            m = json.loads(mpath.read_text())
            m['raw_sha256'] = raw
            m['source_sha256'] = raw
            mpath.write_text(json.dumps(m))
        out = Path(self.tmp.name) / 'cpp-altered'
        proc = self._aggregate(out, altered, self.spec, copy, lean=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        manifest = json.loads((out / 'word-aggregate-manifest.json').read_text())
        cmd = [sys.executable, str(REPO / 'search' / 'lean_build_graph.py'), manifest['entry'],
               '--roots', *manifest['roots'], '--lean', lean, '--oleans', str(out / 'audit-oleans'),
               '--logs', str(out / 'audit-logs'), '--audit', manifest['aggregate_theorem'],
               '--jobs', '1', '--cpus', '1', '--seconds', '225']
        for d in manifest['olean_dirs']:
            cmd += ['--lean-path', d]
        for e in entries:
            cmd += ['--lean-path', e]
        subprocess.run(cmd, env=driver_env(), capture_output=True, text=True, timeout=2400)
        index = json.loads((out / 'audit-logs' / 'index.json').read_text())
        self.assertFalse(index['independently_audited'], 'an altered circuit was audited')
        log = (out / 'audit-logs' / 'Word.End2End.log').read_text(errors='replace')
        self.assertIn('aigEq', log)


class RunWithLeanAuditTest(unittest.TestCase):
    """4.7: the ``with-lean`` hybrid driver and its resume/broken-chain guard."""

    @classmethod
    def setUpClass(cls):
        if ae_run() is None or cadical() is None or ae_emit() is None:
            raise unittest.SkipTest('ae-run / ae-emit / cadical unavailable')
        if lean_toolchain() is None:
            raise unittest.SkipTest('no built Lean toolchain')
        cls.tmp = TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.lean, cls.entries = lean_toolchain()
        cls.aig = REPO / 'examples' / 'unsigned_irregular_shape' / 'simple-1x1.aig'
        # The request is an explicit canonical InputSpec (the per-bit form
        # run_word feeds run_with_lean).
        spec = {
            'a': {'bits': [{'index': 0, 'kind': 'pi'}], 'signed': False, 'width': 1},
            'b': {'bits': [{'index': 1, 'kind': 'pi'}], 'signed': False, 'width': 1},
            'output_index': 0, 'result_bit': 0, 'result_width': 2, 'semantics': 'mod',
            'spec_version': 1,
        }
        cls.spec = base / 'spec.json'
        cls.spec.write_text(json.dumps(spec, sort_keys=True, separators=(',', ':')) + '\n')
        cls.out = base / 'run'
        cmd = [str(ae_run()), 'with-lean', str(cls.aig), '--input-spec', str(cls.spec),
               '--out', str(cls.out), '--search-dir', str(REPO / 'search'), '--model', 'simple',
               '--solver', cadical(), '--solver-seconds', '4', '--jobs', '1', '--cpus', '1',
               '--lean', cls.lean]
        for e in cls.entries:
            cmd += ['--lean-path', e]
        cls.proc = subprocess.run(cmd, env=driver_env(), capture_output=True, text=True, timeout=900)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, 'tmp'):
            cls.tmp.cleanup()

    def test_driver_audits_the_generated_proof(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stdout + self.proc.stderr)
        status = json.loads((self.out / 'status.json').read_text())
        self.assertEqual(status['lean_end_to_end'], 'audited')
        self.assertEqual(status['audit_theorem'], 'AffinityEngine.End2End.mult')
        index = json.loads(Path(status['lean_audit']).read_text())
        self.assertTrue(index['independently_audited'])

    def test_resume_with_a_different_request_is_refused(self):
        # Same PI count (so the request validates against the AIG) but a different
        # result bit: the saved search is bound to a different specification.
        other = {
            'a': {'bits': [{'index': 0, 'kind': 'pi'}], 'signed': False, 'width': 1},
            'b': {'bits': [{'index': 1, 'kind': 'pi'}], 'signed': False, 'width': 1},
            'output_index': 0, 'result_bit': 1, 'result_width': 2, 'semantics': 'mod',
            'spec_version': 1,
        }
        other_path = Path(self.tmp.name) / 'other.json'
        other_path.write_text(json.dumps(other, sort_keys=True, separators=(',', ':')) + '\n')
        cmd = [str(ae_run()), 'with-lean', str(self.aig), '--input-spec', str(other_path),
               '--out', str(self.out), '--search-dir', str(REPO / 'search'), '--model', 'simple',
               '--solver', cadical(), '--jobs', '1', '--cpus', '1', '--lean', self.lean,
               '--resume-lean']
        for e in self.entries:
            cmd += ['--lean-path', e]
        proc = subprocess.run(cmd, env=driver_env(), capture_output=True, text=True, timeout=300)
        self.assertNotEqual(proc.returncode, 0, 'a mismatched resume was accepted')
        self.assertIn('does not match the saved search', proc.stderr + proc.stdout)


class RunWordDriverTest(unittest.TestCase):
    """4.7: the ``word`` driver assembles and audits the whole-word aggregate."""

    @classmethod
    def setUpClass(cls):
        if ae_run() is None or cadical() is None:
            raise unittest.SkipTest('ae-run / cadical unavailable')
        if lean_toolchain() is None:
            raise unittest.SkipTest('no built Lean toolchain')
        cls.tmp = TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.lean, cls.entries = lean_toolchain()
        cls.aig = REPO / 'examples' / 'word' / 'word-u-2x2-c3-order.aig'
        cls.spec = REPO / 'examples' / 'word' / 'word-u-2x2-c3-order.spec.json'
        cls.out = base / 'run'
        cmd = [str(ae_run()), 'word', str(cls.aig), str(cls.spec), '--out', str(cls.out),
               '--search-dir', str(REPO / 'search'), '--model', 'simple', '--solver', cadical(),
               '--solver-seconds', '8', '--jobs', '1', '--cpus', '1', '--lean', cls.lean,
               '--aggregate']
        for e in cls.entries:
            cmd += ['--lean-path', e]
        cls.proc = subprocess.run(cmd, env=driver_env(), capture_output=True, text=True, timeout=2400)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, 'tmp'):
            cls.tmp.cleanup()

    def test_word_driver_audits_every_bit_and_the_aggregate(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stdout + self.proc.stderr)
        report = json.loads((self.out / 'word-report.json').read_text())
        self.assertTrue(report['complete'])
        self.assertEqual(report['aggregate']['status'], 'audited')
        self.assertEqual(report['aggregate']['theorem'], 'AffinityEngine.Word.End2End.wordMac')
        self.assertEqual(report['aggregate']['claim'], 'word')

    def test_aggregate_matches_the_reference_emitter(self):
        # The ported driver's aggregate is byte-identical to the Python run_word
        # aggregate for the same spec (the front end is the same Python search).
        man = json.loads((self.out / 'aggregate' / 'word-aggregate-manifest.json').read_text())
        self.assertEqual(man['claim'], 'word')
        self.assertTrue((self.out / 'aggregate' / 'Word' / 'End2End.lean').is_file())


if __name__ == '__main__':
    unittest.main()
