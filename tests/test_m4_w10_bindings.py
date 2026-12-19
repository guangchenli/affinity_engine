"""M4 W10: close the third-audit B1/B3 blockers (real circuit + native origin).

B3 (``native_decide`` provenance): the auditor no longer approves a stub by name
alone.  Lean introspection must show a real non-axiom parent declaration whose
proof value uses the stub, with the stub shaped as the native evaluator emits
it (``decide _ = true``).  The cheap ``test_*`` cases here replay the re-audit's
hand-written ``ax_1_1`` and forged-parent counterexamples against
``lean_build_graph.py``; a genuine ``by native_decide`` still audits.

B1 (aggregate attribution): the whole-word aggregate now (a) makes the saved
search evidence (``augmented.aig`` / ``arithmetic-rows.json``) mandatory, (b)
records and re-checks the compiled **olean** content hash, (c) binds the
requested raw circuit to the imported proof with a kernel ``aigEq`` equation,
and (d) re-generates the requested-spec reference from the requested spec.  The
end-to-end cases below are opt-in (``AE_M4_W10_E2E=1``) because they run a full
certified word replay.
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

REPO = Path(__file__).resolve().parents[1]
SEARCH = REPO / 'search'
sys.path.insert(0, str(SEARCH))
sys.path.insert(0, str(REPO))

import lean_build_graph as lbg          # noqa: E402
from aigio import read, Builder         # noqa: E402
from run_word import aggregate_word     # noqa: E402

LEAN_E2E = os.environ.get('AE_M4_W10_E2E') == '1'
WORD_AIG = REPO / 'examples' / 'word' / 'word-s-2x2-c2-full.aig'
WORD_SPEC = REPO / 'examples' / 'word' / 'word-s-2x2-c2-full.spec.json'


def _lean():
    env = os.environ.get('LEAN')
    if env:
        return Path(env)
    found = shutil.which('lean')
    return Path(found) if found else None


class ProvenanceParsingTest(unittest.TestCase):
    """Cheap, Lean-free checks of the provenance bookkeeping helpers."""

    def test_native_pattern_selects_only_ax_stubs(self):
        policy = lbg.load_axiom_policy()
        axioms = ['propext',
                  'Foo._native.native_decide.ax_1_1',
                  'Foo._native.native_decide.ax_1',
                  'extraTrust']
        self.assertEqual(lbg.native_pattern_axioms(axioms, policy),
                         ['Foo._native.native_decide.ax_1_1'])

    def test_verdict_matches_private_prefixed_names(self):
        report = {'_private.rows.Bit0.0.AffinityEngine.Bit0.X.ax_1_1': 'ok',
                  'AffinityEngine.Bit0.Y.ax_1_1': 'fail:no-parent'}
        self.assertEqual(
            lbg.native_provenance_verdict('AffinityEngine.Bit0.X.ax_1_1', report), 'ok')
        self.assertEqual(
            lbg.native_provenance_verdict('AffinityEngine.Bit0.Y.ax_1_1', report),
            'fail:no-parent')
        self.assertEqual(lbg.native_provenance_verdict('Z.ax_1_1', report), 'missing')


class NativeProvenanceAuditTest(unittest.TestCase):
    """B3: the audit refuses name-matched stubs with no verifiable origin."""

    @classmethod
    def setUpClass(cls):
        cls.lean = _lean()
        if cls.lean is None:
            raise unittest.SkipTest('no lean executable available')

    def audit(self, source, audit='bad'):
        base = Path(tempfile.mkdtemp(prefix='ae-w10-ax-', dir='/tmp'))
        try:
            (base / 'Trust.lean').write_text(source)
            env = dict(os.environ, PYTHONPATH=str(SEARCH) + os.pathsep + str(REPO))
            env.setdefault('PAC_SAT_LEAN_DIR', str(REPO / 'toolchain'))
            proc = subprocess.run(
                [sys.executable, str(SEARCH / 'lean_build_graph.py'),
                 str(base / 'Trust.lean'), '--roots', str(base), '--lean', str(self.lean),
                 '--oleans', str(base / 'oleans'), '--logs', str(base / 'logs'),
                 '--audit', audit, '--seconds', '120'],
                cwd=str(REPO), env=env, capture_output=True, text=True, timeout=400)
            index = json.loads((base / 'logs' / 'index.json').read_text())
            return proc, index
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_handwritten_ax_stub_without_parent_is_rejected(self):
        proc, index = self.audit(
            'axiom Foo._native.native_decide.ax_1_1 : False\n'
            'theorem bad : False := Foo._native.native_decide.ax_1_1\n')
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('verified origin' in v for v in index['axiom_violations']),
                        index['axiom_violations'])

    def test_stub_with_axiom_parent_is_rejected(self):
        proc, index = self.audit(
            'axiom Foo : False\n'
            'axiom Foo._native.native_decide.ax_1_1 : False\n'
            'theorem bad : False := Foo._native.native_decide.ax_1_1\n')
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(index['independently_audited'])

    def test_stub_whose_parent_does_not_use_it_is_rejected(self):
        proc, index = self.audit(
            'theorem Bar : True := trivial\n'
            'axiom Bar._native.native_decide.ax_1_1 : decide True = true\n'
            'theorem bad : decide True = true := Bar._native.native_decide.ax_1_1\n')
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(index['independently_audited'])

    def test_genuine_native_decide_is_audited(self):
        proc, index = self.audit(
            'def n : Nat := 3\ntheorem bad : n = 3 := by native_decide\n')
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['axiom_violations'], [])
        prov = index['axiom_policy'].get('native_provenance', {})
        self.assertTrue(prov and all(v == 'ok' for v in prov.values()), prov)


@unittest.skipUnless(LEAN_E2E, 'set AE_M4_W10_E2E=1 for the certified word replay')
class AggregateCircuitBindingTest(unittest.TestCase):
    """B1 end to end: the real word audits; altered circuit/evidence is refused."""

    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix='ae-w10-e2e-', dir='/tmp'))
        cls.lean = _lean()
        if cls.lean is None:
            raise unittest.SkipTest('no lean executable available')
        cls.runs = cls.base / 'runs'
        proc = subprocess.run(
            [sys.executable, str(SEARCH / 'run_word.py'), str(WORD_AIG), str(WORD_SPEC),
             '--out', str(cls.runs), '--model', 'simple', '--jobs', '1', '--cpus', '2',
             '--solver-seconds', '30', '--lean-seconds', '400', '--aggregate'],
            cwd=str(REPO), capture_output=True, text=True, timeout=3600)
        report = json.loads((cls.runs / 'word-report.json').read_text())
        cls.proc, cls.report = proc, report

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, 'base', ''), ignore_errors=True)

    def test_positive_full_word_is_audited(self):
        self.assertEqual(self.report['aggregate']['status'], 'audited',
                         self.proc.stdout[-1500:] + self.proc.stderr[-1500:])
        self.assertEqual(self.report['aggregate']['theorem'],
                         'AffinityEngine.Word.End2End.wordMac')
        self.assertEqual(self.report['summary']['audited'], self.report['bit_count'])

    def aggregate_via(self, runs, aig, spec):
        args = type('A', (), dict(no_cert=False, lean=self.lean, word_spec=Path(spec),
                                  cpus=2, lean_path=[], lean_seconds=400))
        return aggregate_word(args, Path(runs), Path(aig), True)

    def test_counterexample_A_altered_aig_is_refused(self):
        # Change one internal gate of the requested AIG, preserving the input
        # count and output literal numbers, and synchronise every editable raw
        # identity field; the kernel aigEq equation must still refuse.
        copy = self.base / 'runs-A'
        shutil.copytree(self.runs, copy)
        n, gates, outputs = read(WORD_AIG)
        b = Builder(n)
        b.gates = list(gates)
        b.gates[outputs[0] // 2 - n - 1] = (1 - outputs[0] % 2,) * 2
        altered = copy / 'altered.aig'
        altered.write_bytes(b.encode(outputs))
        raw = hashlib.sha256(altered.read_bytes()).hexdigest()
        for bitdir in sorted(copy.glob('Bit*')):
            st = json.loads((bitdir / 'status.json').read_text())
            st['raw_sha256'] = raw
            (bitdir / 'status.json').write_text(json.dumps(st))
            mpath = bitdir / 'proof-source' / bitdir.name / 'build-manifest.json'
            m = json.loads(mpath.read_text())
            m['raw_sha256'] = raw
            m['source_sha256'] = raw
            mpath.write_text(json.dumps(m))
        rec = self.aggregate_via(copy, altered, WORD_SPEC)
        self.assertNotEqual(rec['status'], 'audited', rec)
        log = copy / 'aggregate-logs' / 'Word.End2End.log'
        self.assertTrue(log.is_file() and 'aigEq' in log.read_text(errors='replace'),
                        'the refusal must be the kernel aigEq equation')

    def test_counterexample_B_dropped_evidence_is_refused(self):
        # Fix a requested operand bit and delete the arithmetic rows; the
        # mandatory-evidence rule must refuse rather than share the imported
        # ``FreshWord``/``FreshRow`` definitions.
        from word_spec import WordSpec
        copy = self.base / 'runs-B'
        shutil.copytree(self.runs, copy)
        raw = json.loads(WORD_SPEC.read_text())
        raw['base']['b']['bits'][0] = {'kind': 'const', 'value': 0}
        new_path = self.base / 'b-fixed.spec.json'
        new_path.write_text(json.dumps(raw))
        new = WordSpec.from_json(new_path.read_text())
        # Synchronise the editable spec metadata too (the re-audit's B1/B kept
        # the metadata consistent and relied on the deleted evidence alone).
        for bitdir in sorted(copy.glob('Bit*')):
            k = int(bitdir.name[3:])
            per = new.per_bit(k)
            st = json.loads((bitdir / 'status.json').read_text())
            st['spec'] = per.obj()
            st['spec_sha256'] = per.spec_sha256()
            st['spec_version'] = per.spec_version
            (bitdir / 'status.json').write_text(json.dumps(st))
            mpath = bitdir / 'proof-source' / bitdir.name / 'build-manifest.json'
            m = json.loads(mpath.read_text())
            m.update(spec=per.obj(), spec_sha256=per.spec_sha256(),
                     spec_version=per.spec_version)
            mpath.write_text(json.dumps(m))
            for rows in bitdir.glob('proof-source/*/arithmetic-rows.json'):
                rows.unlink()
        proc = subprocess.run(
            [sys.executable, str(SEARCH / 'emit_word_aggregate.py'), str(WORD_AIG),
             str(new_path), '--runs', str(copy), '--out', str(self.base / 'agg-B')],
            cwd=str(REPO), capture_output=True, text=True, timeout=600)
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn('arithmetic-rows.json is missing', proc.stderr + proc.stdout)


if __name__ == '__main__':
    unittest.main()
