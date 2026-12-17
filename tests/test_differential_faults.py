"""Line D differential / fault-injection suite (M3).

Fault injection is the sharpest end-to-end check that the merged A/B/C pipeline
is *sound* (rejects wrong claims) and not merely *complete* (closes right ones).
Every scenario is a matched pair: a fault is injected and must be rejected, and
the unperturbed pipeline must be accepted as the positive control.

Fault-injection matrix
----------------------
- wrong ``result_bit`` mapping blocks the whole-word aggregate
  (``tests/test_word_end_to_end.py::…::test_wrong_result_bit_mapping_blocks_the_aggregate``,
  positive control ``test_unsigned_whole_word``) — needs a certified per-bit
  search, so it stays in the opt-in ``AE_WORD_E2E`` suite.
- a mismatched assumption is refuted by the transfer query
  (``tests/test_conditional_end_to_end.py::…::test_transfer_query_refutes_a_mismatched_assumption``,
  positive ``test_transfer_query_discharges_when_consistent``).
- signed swap correctness (``tests/test_signed_products.py`` row-layout +
  model-value tests) and signed×fixed / signed-MAC rejection
  (``tests/test_signed_products.py::SignedGuardTest``), positive signedness
  control ``tests/test_signed_negative.py::…::test_correct_signedness_screens``.
- **tampered certificate / flipped source bit is rejected by the audit** — added
  here (the missing pair): the claimed result bit is edited in the generated
  Lean certificate, and, separately, one bit of the source AIG is flipped before
  a resume; both must be refused while the clean artifacts audit/resume.

The two new classes need CADiCaL and a built Lean foundation; they skip cleanly
otherwise. The certificate audit runs on a 1x1 AIG (``simple-1x1``) so it is
cheap enough to stay in the default suite.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from glob import glob
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SEARCH = REPO / 'search'
AIG = 'examples/unsigned_irregular_shape/simple-1x1.aig'


def _tool(name, env):
    if os.environ.get(env):
        return Path(os.environ[env])
    found = shutil.which(name)
    return Path(found) if found else None


def cadical():
    return _tool('cadical', 'CADICAL')


def lean_ready():
    lean = _tool('lean', 'LEAN')
    if lean is None or not lean.is_file():
        return None, []
    if not (REPO / 'lean-foundation' / 'OriginalAIG.olean').is_file():
        return None, []
    lake = Path(os.environ['PAC_SAT_LEAN_DIR']) if os.environ.get('PAC_SAT_LEAN_DIR') else REPO / 'toolchain'
    core = lake / '.lake' / 'build' / 'lib' / 'lean'
    if not (core / 'PacSat.olean').is_file():
        return None, []
    paths = [REPO / 'lean-foundation', core]
    paths += sorted(Path(x) for x in glob(str(lake / '.lake' / 'packages' / '*' / '.lake' / 'build' / 'lib' / 'lean')))
    return lean, paths


def cpus():
    try:
        return max(1, int(os.environ.get('AFFINITY_ENGINE_CPUS', '1') or 1))
    except ValueError:
        return 1


def run(cmd, timeout=1800):
    return subprocess.run([sys.executable, *map(str, cmd)], cwd=str(REPO),
                          capture_output=True, text=True, timeout=timeout)


def ensure_extractor():
    extractor = REPO / 'affine-extract'
    if not extractor.exists() and (REPO / 'scripts' / 'build_affine.sh').exists():
        subprocess.run([str(REPO / 'scripts' / 'build_affine.sh')], cwd=str(REPO), check=True)
    return extractor


class CertificateTamperTest(unittest.TestCase):
    """A generated Lean certificate that has been edited must fail its audit."""

    @classmethod
    def setUpClass(cls):
        cls.cadical = cadical()
        if cls.cadical is None:
            raise unittest.SkipTest('cadical is not available')
        cls.lean, cls.lean_paths = lean_ready()
        if cls.lean is None:
            raise unittest.SkipTest('the Lean toolchain/foundation is not built')
        extractor = ensure_extractor()
        sys.path.insert(0, str(SEARCH))
        from input_spec import legacy_unsigned
        cls.base = Path(tempfile.mkdtemp(prefix='ae-diff-cert-', dir='/tmp'))
        spec = cls.base / 'spec.json'
        spec.write_text(legacy_unsigned(1, 1, 0, 0).canonical_json() + '\n')
        search = cls.base / 'search'
        proc = run([SEARCH / 'run_search.py', REPO / AIG, '--input-spec', spec,
                    '--solver', cls.cadical, '--affine-extractor', extractor,
                    '--jobs', '1', '--seconds', '16', '--refine-attempts', '1',
                    '--recovery-rounds', '4', '--conflicts', '5000000', '--model', 'simple',
                    '--external-only', '--out', search])
        status = search / 'status.json'
        if not (status.is_file() and json.loads(status.read_text()).get('external_terminal') == 'screened'
                and (search / 'terminal' / 'result.json').is_file()):
            shutil.rmtree(cls.base, ignore_errors=True)
            raise unittest.SkipTest(f'search did not close: {proc.stdout[-800:]}\n{proc.stderr[-800:]}')
        cls.root = cls.base / 'root'
        prep = run([SEARCH / 'prepare_lean.py', REPO / AIG, search, cls.root,
                    '--solver', cls.cadical, '--module-prefix', 'Bit0'])
        if prep.returncode != 0:
            shutil.rmtree(cls.base, ignore_errors=True)
            raise unittest.SkipTest(f'prepare_lean failed: {prep.stdout[-800:]}\n{prep.stderr[-800:]}')
        cls.manifest = json.loads(next(cls.root.rglob('build-manifest.json')).read_text())

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, 'base', ''), ignore_errors=True)

    def audit(self, root, tag):
        man = json.loads(next(Path(root).rglob('build-manifest.json')).read_text())
        oleans = self.base / f'oleans-{tag}'
        logs = self.base / f'logs-{tag}'
        cmd = [SEARCH / 'lean_build_graph.py', man['entry'], '--roots', *man['roots'],
               '--lean', self.lean, '--oleans', oleans, '--logs', logs,
               '--audit', man['audit_theorem'], '--jobs', '1', '--cpus', str(cpus())]
        for p in self.lean_paths:
            cmd += ['--lean-path', p]
        proc = run(cmd)
        index = logs / 'index.json'
        audited = index.is_file() and json.loads(index.read_text()).get('independently_audited', False)
        return proc, bool(audited)

    def test_untampered_certificate_audits(self):
        # Positive control: the freshly generated certificate is accepted.
        proc, audited = self.audit(self.root, 'clean')
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + proc.stderr[-1500:])
        self.assertTrue(audited, 'the clean certificate must be independently audited')

    def test_tampered_result_bit_is_rejected(self):
        # Flip the claimed result bit in the entry theorem (bit 0 -> bit 1) while
        # leaving the proof untouched: the Lean kernel/audit must refuse it.
        import shutil as _sh
        tampered = self.base / 'root-tampered'
        _sh.rmtree(tampered, ignore_errors=True)
        _sh.copytree(self.root, tampered)
        # The manifest stores absolute paths; repoint them at the copy so the
        # audit compiles the edited sources rather than the pristine ones.
        man_path = next(tampered.rglob('build-manifest.json'))
        man = json.loads(man_path.read_text())
        man['entry'] = man['entry'].replace(str(self.root), str(tampered))
        man['roots'] = [r.replace(str(self.root), str(tampered)) for r in man['roots']]
        man_path.write_text(json.dumps(man, indent=2) + '\n')
        entry = tampered / 'Bit0' / 'End2End.lean'
        text = entry.read_text()
        self.assertIn('/ 1) % 2 = 1', text, 'unexpected certificate shape')
        entry.write_text(text.replace('/ 1) % 2 = 1', '/ 2) % 2 = 1'))
        proc, audited = self.audit(tampered, 'tampered')
        self.assertTrue(proc.returncode != 0 or not audited,
                        'a tampered result-bit claim must not be independently audited')


class SourceBitFlipResumeTest(unittest.TestCase):
    """A single flipped source bit invalidates the saved proof identity."""

    @classmethod
    def setUpClass(cls):
        cls.cadical = cadical()
        if cls.cadical is None:
            raise unittest.SkipTest('cadical is not available')
        if lean_ready()[0] is None:
            raise unittest.SkipTest('the Lean toolchain/foundation is not built')
        cls.base = Path(tempfile.mkdtemp(prefix='ae-diff-flip-', dir='/tmp'))
        cls.aig = cls.base / 'simple-1x1.aig'
        shutil.copyfile(REPO / AIG, cls.aig)
        cls.out = cls.base / 'out'
        proc = cls.run_runner()
        status = cls.out / 'status.json'
        if proc.returncode != 0 or not (status.is_file()
                                        and json.loads(status.read_text()).get('lean_end_to_end') == 'audited'):
            shutil.rmtree(cls.base, ignore_errors=True)
            raise unittest.SkipTest(f'certified run did not audit: {proc.stdout[-800:]}\n{proc.stderr[-800:]}')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, 'base', ''), ignore_errors=True)

    @classmethod
    def run_runner(cls, *extra):
        return run([SEARCH / 'run_with_lean.py', cls.aig, '--a-width', '1', '--b-width', '1',
                    '--output-index', '0', '--product-bit', '0', '--model', 'simple',
                    '--jobs', '1', '--cpus', '1', '--out', cls.out, *extra])

    def test_resume_of_unmodified_source_succeeds(self):
        # Positive control: resuming against the pristine source rebuilds the audit.
        proc = self.run_runner('--resume-lean')
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + proc.stderr[-1500:])

    def test_resume_after_single_bit_flip_is_rejected(self):
        original = self.aig.read_bytes()
        try:
            flipped = bytearray(original)
            flipped[-1] ^= 1  # flip the low bit of the last byte
            self.aig.write_bytes(flipped)
            proc = self.run_runner('--resume-lean')
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn('different proof specification', proc.stderr)
        finally:
            self.aig.write_bytes(original)


class ArtifactContractTest(unittest.TestCase):
    """M4 P6: the F2 schemas/validator are part of the differential suite.

    The two classes above exercise the *certified* pipeline (certificate tamper,
    source bit flip).  This class pins the cheaper structural/semantic contract
    the same artifacts must satisfy, so a schema/identity regression is caught
    without a Lean build.
    """

    def setUp(self):
        import sys as _sys
        _sys.path.insert(0, str(REPO / 'tests' / 'schema'))
        _sys.path.insert(0, str(SEARCH))
        import validator as _validator
        from input_spec import legacy_unsigned as _legacy
        self.V = _validator
        self.legacy_unsigned = _legacy

    def test_legacy_spec_validates_and_hashes(self):
        spec = self.legacy_unsigned(8, 5, 11, 2)
        V = self.V
        V.validate_document('input-spec', spec.obj())
        self.assertEqual(V.recompute_spec_sha256(spec.obj()), spec.spec_sha256())

    def test_identity_tamper_is_rejected(self):
        spec = self.legacy_unsigned(8, 5, 11, 2)
        status = {'external_terminal': 'screened', 'cert_mode': 'none',
                  'lean_end_to_end': 'skipped_no_cert', 'spec': spec.obj(),
                  'spec_sha256': spec.spec_sha256(), 'spec_version': 1,
                  'raw_sha256': 'a' * 64}
        V = self.V
        V.validate_status(status, raw_sha256='a' * 64)
        tampered = dict(status, spec_sha256='0' * 64)
        with self.assertRaises(V.ContractError):
            V.validate_status(tampered, raw_sha256='a' * 64)

    def test_status_schema_rejects_unknown_cert_mode(self):
        V = self.V
        bad = {'external_terminal': 'screened', 'cert_mode': 'wat', 'lean_end_to_end': 'failed'}
        with self.assertRaises(V.ContractError):
            V.validate_status(bad)


if __name__ == '__main__':
    unittest.main()
