"""M4 W12: close the fourth-audit B1/B3 blockers and forward the aggregate timeout.

B3 (``lean_build_graph.py``): the provenance introspection now (a) keys every
verdict by the declaration's *user* name (``privateToUserName``), the exact name
``#print axioms`` prints, so an unrelated ``Other.Foo._native...`` stub can no
longer answer for ``Foo._native...`` (counterexample B), and (b) independently
re-runs the trusted evaluator on each candidate stub's ``decide _ = true``
proposition, so a fabricated ``decide False = true`` axiom is refused
(counterexample A).  The genuine ``by native_decide`` still audits.

B1 (``emit_word_aggregate.py``): the aggregate no longer trusts the stored per-bit
olean on its recorded content hash.  It recompiles the whole per-bit proof from
the on-disk sources -- which ``bind_imported_sources`` has just proven
byte-identical to the requested spec's regeneration -- so a relabel that rewrites
the spec-dependent sources (``FreshWord``/``FreshRow*``/``InputSpec``) and their
index source hashes while keeping every original olean is refused (the old proof
no longer typechecks against the new operand interpretation).

M6 (``run_word.py``): the requested ``--lean-seconds`` is forwarded to the
aggregate builder (``--seconds``) instead of the builder's 220s default.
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

import emit_word_aggregate as agg          # noqa: E402
import run_word                            # noqa: E402
import lean_build_graph as lbg             # noqa: E402

E2E = os.environ.get('AE_M4_W12_E2E') == '1'
WORD_AIG = REPO / 'examples' / 'word' / 'word-s-2x2-c2-full.aig'
WORD_SPEC = REPO / 'examples' / 'word' / 'word-s-2x2-c2-full.spec.json'


def _lean():
    if os.environ.get('LEAN'):
        return Path(os.environ['LEAN'])
    found = shutil.which('lean')
    return Path(found) if found else None


class ProvenanceKeyTest(unittest.TestCase):
    """B3: verdicts resolve by exact user name, never by suffix."""

    def test_private_prefix_is_folded_but_unrelated_suffix_is_not(self):
        report = {'_private.rows.Bit0.0.AffinityEngine.Inst.ax_1_1': 'ok'}
        self.assertEqual(
            lbg.native_provenance_verdict('AffinityEngine.Inst.ax_1_1', report), 'ok')
        # ``Other.Foo._native...`` must not answer for ``Foo._native...``.
        self.assertEqual(
            lbg.native_provenance_verdict('Foo._native.native_decide.ax_1_1',
                                          {'Other.Foo._native.native_decide.ax_1_1': 'ok'}),
            'missing')

    def test_exact_user_name_wins(self):
        report = {'AffinityEngine.Inst.ax_1_1': 'fail:parent-missing'}
        self.assertEqual(
            lbg.native_provenance_verdict('AffinityEngine.Inst.ax_1_1', report),
            'fail:parent-missing')


class NativeProvenanceExactTest(unittest.TestCase):
    """B3: the fourth-audit counterexamples A and B are refused."""

    @classmethod
    def setUpClass(cls):
        cls.lean = _lean()
        if cls.lean is None:
            raise unittest.SkipTest('no lean executable available')

    def audit(self, source, audit='bad'):
        base = Path(tempfile.mkdtemp(prefix='ae-w12-ax-', dir='/tmp'))
        try:
            (base / 'Trust.lean').write_text(source)
            env = dict(os.environ, PYTHONPATH=str(SEARCH) + os.pathsep + str(REPO))
            env.setdefault('PAC_SAT_LEAN_DIR', str(REPO / 'toolchain'))
            proc = subprocess.run(
                [sys.executable, str(SEARCH / 'lean_build_graph.py'),
                 str(base / 'Trust.lean'), '--roots', str(base), '--lean', str(self.lean),
                 '--oleans', str(base / 'oleans'), '--logs', str(base / 'logs'),
                 '--audit', audit, '--seconds', '240'],
                cwd=str(REPO), env=env, capture_output=True, text=True, timeout=600)
            return proc, json.loads((base / 'logs' / 'index.json').read_text())
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_counterexample_A_fabricated_decide_false_is_rejected(self):
        # A hand-written parent + the exact ``decide False = true`` shape: the
        # independent evaluator recheck must find the proposition false.
        proc, index = self.audit(
            'axiom Foo._native.native_decide.ax_1_1 : decide False = true\n'
            'theorem Foo : False := of_decide_eq_true Foo._native.native_decide.ax_1_1\n'
            'theorem bad : False := Foo\n')
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('proposition-false' in v for v in index['axiom_violations']),
                        index['axiom_violations'])

    def test_counterexample_B_suffix_namespace_is_rejected(self):
        proc, index = self.audit(
            'theorem Other.Foo : 1 + 2 = 3 := by native_decide\n'
            'axiom Foo._native.native_decide.ax_1_1 : False\n'
            'theorem bad : False := Foo._native.native_decide.ax_1_1\n')
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(index['independently_audited'])

    def test_genuine_native_decide_is_audited(self):
        proc, index = self.audit('def n : Nat := 3\ntheorem bad : n = 3 := by native_decide\n')
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['axiom_violations'], [])


class AggregateTimeoutForwardingTest(unittest.TestCase):
    """M6: the aggregate builder receives the requested ``--lean-seconds``."""

    def test_lean_seconds_is_forwarded_to_both_emitter_and_builder(self):
        calls = []

        def fake_run(cmd, *a, **k):
            calls.append([str(c) for c in cmd])
            joined = ' '.join(calls[-1])
            if 'emit_word_aggregate.py' in joined:
                out = Path(cmd[cmd.index('--out') + 1])
                out.mkdir(parents=True, exist_ok=True)
                (out / 'word-aggregate-manifest.json').write_text(json.dumps({
                    'entry': str(out / 'End2End.lean'), 'roots': [str(out)],
                    'aggregate_theorem': 'AffinityEngine.Word.End2End.word',
                    'claim': 'word', 'olean_dirs': []}))
                return subprocess.CompletedProcess(cmd, 0)
            logs = Path(cmd[cmd.index('--logs') + 1])
            logs.mkdir(parents=True, exist_ok=True)
            (logs / 'index.json').write_text(json.dumps({'independently_audited': True}))
            return subprocess.CompletedProcess(cmd, 0)

        orig = run_word.subprocess.run
        run_word.subprocess.run = fake_run
        try:
            with tempfile.TemporaryDirectory(dir='/tmp') as d:
                out = Path(d) / 'out'
                out.mkdir()
                args = type('A', (), dict(no_cert=False, lean=Path('/bin/true'),
                                          word_spec=WORD_SPEC, cpus=2, lean_path=[],
                                          lean_seconds=123))
                rec = run_word.aggregate_word(args, out, WORD_AIG, True)
        finally:
            run_word.subprocess.run = orig
        self.assertEqual(rec['status'], 'audited', rec)
        emit = next(c for c in calls if 'emit_word_aggregate.py' in ' '.join(c))
        builder = next(c for c in calls if 'lean_build_graph.py' in ' '.join(c))
        self.assertEqual(emit[emit.index('--lean-seconds') + 1], '123')
        self.assertEqual(builder[builder.index('--seconds') + 1], '123')

    def test_rebuild_requires_a_lean_executable(self):
        base = Path(tempfile.mkdtemp(prefix='ae-w12-rb-', dir='/tmp'))
        try:
            with self.assertRaises(SystemExit):
                agg.rebuild_bit_proof('Bit0',
                                      {'entry': str(base / 'E.lean'), 'roots': [str(base)],
                                       'audit_theorem': 'X.y'},
                                      base, None, [], 0, 10)
        finally:
            shutil.rmtree(base, ignore_errors=True)


@unittest.skipUnless(E2E, 'set AE_M4_W12_E2E=1 for the certified relabel replay')
class RelabelWithOriginalOleansTest(unittest.TestCase):
    """B1 e2e: the genuine signed word audits; the olean-preserving relabel does not."""

    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix='ae-w12-e2e-', dir='/tmp'))
        cls.lean = _lean()
        if cls.lean is None:
            raise unittest.SkipTest('no lean executable available')
        cls.runs = cls.base / 'runs'
        proc = subprocess.run(
            [sys.executable, str(SEARCH / 'run_word.py'), str(WORD_AIG), str(WORD_SPEC),
             '--out', str(cls.runs), '--model', 'simple', '--jobs', '1', '--cpus', '2',
             '--solver-seconds', '30', '--lean-seconds', '400', '--aggregate',
             '--lean', str(cls.lean)],
            cwd=str(REPO), capture_output=True, text=True, timeout=3600)
        cls.proc = proc
        cls.report = json.loads((cls.runs / 'word-report.json').read_text())

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, 'base', ''), ignore_errors=True)

    def test_genuine_full_word_is_audited(self):
        self.assertEqual(self.report['aggregate']['status'], 'audited',
                         self.proc.stdout[-1500:] + self.proc.stderr[-1500:])
        self.assertEqual(self.report['aggregate']['theorem'],
                         'AffinityEngine.Word.End2End.wordMac')

    def test_relabelled_sources_with_original_oleans_are_rejected(self):
        # Reproduce the fourth audit's B1/C: request a one-bit conjunction with
        # b:0 tied to 0, regenerate the spec-dependent sources with the
        # repository's own emitters, synchronise every status/manifest/index
        # hash, and keep every original olean.  The source/olean separation must
        # be closed by the rebuild from the verified sources.
        from aigio import read
        from booth_splice import make_rows
        from emit_booth_math import gates_builder
        from word_spec import WordSpec

        copy = self.base / 'runs-relabel'
        shutil.copytree(self.runs, copy)
        for p in copy.rglob('*'):
            if p.suffix in ('.json', '.lean'):
                text = p.read_text(errors='replace')
                if str(self.runs) in text:
                    p.write_text(text.replace(str(self.runs), str(copy)))
        raw = json.loads(WORD_SPEC.read_text())
        raw['base']['b']['bits'][0] = {'kind': 'const', 'value': 0}
        raw['po_map'] = [{'output_index': 0, 'result_bit': 0}]
        new_spec = WordSpec.from_json(json.dumps(raw))
        new_path = self.base / 'relabel.spec.json'
        new_path.write_text(new_spec.canonical_json() + '\n')
        import module_prefix as mp
        e = new_spec.po_map[0]
        prefix = f'Bit{e.result_bit}'
        run_dir = copy / prefix
        per = new_spec.per_bit(e.result_bit)
        summary = json.loads((run_dir / 'search' / 'frontier' / 'summary.json').read_text())
        model = summary['model']
        swap = bool(summary.get('swap_operands', False))
        mrows = [int(x) for x in summary.get('math_sign_rows', [])]
        ar = run_dir / 'search' / 'frontier' / 'augmented.aig'
        n, G, _ = read(ar)
        b = gates_builder(n, G)
        rows = make_rows(b, per, swap, mrows, model)
        (run_dir / 'proof-source' / prefix / 'arithmetic-rows.json').write_text(
            json.dumps([{'row': i, 'sign': s, 'aliases': [], 'reference_bits': r}
                        for i, (s, r) in enumerate(rows)]))
        tmp = Path(tempfile.mkdtemp(prefix='ae-w12-regen-', dir='/tmp'))
        d = mp.prefixed_dir(tmp, prefix)
        spec_file = d / 'input-spec.json'
        spec_file.write_text(per.canonical_json() + '\n')
        for cmd in (
            [sys.executable, str(SEARCH / 'emit_booth_math.py'), str(ar),
             str(run_dir / 'proof-source' / prefix / 'arithmetic-rows.json'), str(d),
             '--input-spec', str(spec_file), '--base-module', 'FreshRawInput',
             '--base-field', 'F', '--model', model, '--math-sign-rows', *map(str, mrows),
             '--module-prefix', prefix],
            [sys.executable, str(SEARCH / 'emit_math_join.py'), str(d / 'InputSpec.lean'),
             '--input-spec', str(spec_file), '--fresh-input-module', 'FreshRawInput',
             '--product-bit', str(per.result_bit), '--model', model,
             '--module-prefix', prefix]):
            subprocess.run(cmd, check=True, cwd=str(REPO))
        on_disk = mp.prefixed_dir(run_dir / 'proof-source' / 'rows', prefix)
        index_path = run_dir / 'lean-audit' / 'index.json'
        index = json.loads(index_path.read_text())
        for name in (['FreshWord'] + [p.stem for p in sorted(d.glob('FreshRow*.lean'))]
                     + ['InputSpec']):
            gen = d / f'{name}.lean'
            (on_disk / f'{name}.lean').write_bytes(gen.read_bytes())
            key = f'{prefix}.{name}'
            if key in index['proof_artifacts']:
                index['proof_artifacts'][key]['source_sha256'] = \
                    hashlib.sha256(gen.read_bytes()).hexdigest()
        index_path.write_text(json.dumps(index, indent=2) + '\n')
        st = json.loads((run_dir / 'status.json').read_text())
        st.update(spec=per.obj(), spec_sha256=per.spec_sha256(), spec_version=per.spec_version)
        (run_dir / 'status.json').write_text(json.dumps(st))
        mpath = run_dir / 'proof-source' / prefix / 'build-manifest.json'
        m = json.loads(mpath.read_text())
        m.update(spec=per.obj(), spec_sha256=per.spec_sha256(), spec_version=per.spec_version)
        mpath.write_text(json.dumps(m))
        shutil.rmtree(tmp, ignore_errors=True)

        cmd = [sys.executable, str(SEARCH / 'emit_word_aggregate.py'), str(WORD_AIG),
               str(new_path), '--runs', str(copy), '--out', str(self.base / 'relabel-agg'),
               '--lean', str(self.lean), '--cpus', '2', '--lean-seconds', '400']
        for path in run_word.foundation_paths():
            cmd += ['--lean-path', str(path)]
        proc = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True,
                              timeout=1200)
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn('did not audit', proc.stdout + proc.stderr)


if __name__ == '__main__':
    unittest.main()
