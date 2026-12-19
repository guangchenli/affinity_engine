"""M4 W7: pin the fixes that close the second-round B1/B2/B3 bypasses.

These are cheap, Lean-free regressions for the parts that are pure parsing /
reconstruction; the certified whole-word and legacy replays that need Lean stay
opt-in (``AE_WORD_FIX_E2E``) or run as separate end-to-end checks:

* B3: the ``#print axioms`` parser keeps *complete* declaration names (a Unicode
  ``α`` is no longer silently dropped and ``propext'`` is no longer truncated to
  ``propext``), a hand-written ``Foo._native.native_decide.ax_1`` stub is rejected
  while the real toolchain stub shape is approved, and the approved policy is
  fixed to the repository ``schemas/axiom-policy.json`` (an env/override policy
  that widens the boundary is refused);
* B2: a legacy receipt with no embedded spec reconstructs to unsigned, so it cannot
  be resumed as signed;
* m2: the whole-word aggregate refuses missing search model metadata instead of
  defaulting to ``radix8``, and ``--fixed`` cannot be combined with ``--assume``.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SEARCH = REPO / 'search'
sys.path.insert(0, str(SEARCH))
sys.path.insert(0, str(REPO))

import lean_build_graph as lbg   # noqa: E402
import run_with_lean as rwl      # noqa: E402


class AxiomReportParsingTest(unittest.TestCase):
    def parse(self, body):
        return lbg.parse_axiom_report(f"'x' depends on axioms: [{body}]\n")

    def violations(self, body):
        _, axioms, _ = self.parse(body)
        self.assertIsNotNone(axioms, body)
        _, violations = lbg.classify_axioms(axioms, lbg.load_axiom_policy())
        return violations

    def test_complete_names_are_kept(self):
        _, axioms, _ = self.parse('propext, Classical.choice, Quot.sound')
        self.assertEqual(axioms, frozenset({'propext', 'Classical.choice', 'Quot.sound'}))
        self.assertEqual(self.violations('propext, Classical.choice, Quot.sound'), [])

    def test_unicode_name_is_not_dropped(self):
        self.assertEqual(self.violations('α'), ['α'])
        self.assertEqual(self.violations('α, propext'), ['α'])

    def test_primed_name_is_not_truncated(self):
        self.assertEqual(self.violations("propext'"), ["propext'"])

    def test_hand_written_native_stub_is_rejected(self):
        self.assertEqual(self.violations('Foo._native.native_decide.ax_1'),
                         ['Foo._native.native_decide.ax_1'])

    def test_toolchain_native_stub_is_approved(self):
        for name in ('natok._native.native_decide.ax_1_1',
                     'AffinityEngine.Bit0.End2End.x._native.native_decide.ax_1_1'):
            self.assertTrue(lbg.approved_axiom(name, lbg.load_axiom_policy()), name)

    def test_empty_axiom_body_is_unparsable(self):
        self.assertIsNone(self.parse('')[1])

    def test_printer_marker_is_stripped(self):
        # Lean appends a trailing ``✝`` to some names; it is a display annotation,
        # not part of the declaration, so the underlying stub stays approved.
        _, axioms, _ = self.parse(
            'AffinityEngine.Bit0.FreshRow0.localOK._native.native_decide.ax_1_1✝')
        self.assertEqual(axioms,
                         frozenset({'AffinityEngine.Bit0.FreshRow0.localOK.'
                                    '_native.native_decide.ax_1_1'}))
        _, violations = lbg.classify_axioms(axioms, lbg.load_axiom_policy())
        self.assertEqual(violations, [])


class PolicyIdentityTest(unittest.TestCase):
    def test_env_override_is_ignored(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
            evil = Path(tmp) / 'policy.json'
            evil.write_text(json.dumps({'core_axioms': ['extraTrust']}))
            os.environ['AE_AXIOM_POLICY'] = str(evil)
            try:
                policy = lbg.load_axiom_policy()
                self.assertIn('propext', policy['core_axioms'])
                self.assertNotIn('extraTrust', policy['core_axioms'])
            finally:
                del os.environ['AE_AXIOM_POLICY']

    def test_replaced_policy_file_is_refused(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
            evil = Path(tmp) / 'policy.json'
            evil.write_text(json.dumps({'core_axioms': ['extraTrust']}))
            with self.assertRaises(ValueError):
                lbg.load_axiom_policy(evil)

    def test_repository_policy_sha_is_recorded(self):
        policy = lbg.load_axiom_policy()
        self.assertRegex(policy['_sha256'], r'^[0-9a-f]{64}$')


class LegacyReceiptTest(unittest.TestCase):
    def test_legacy_floor_reconstructs_unsigned(self):
        from input_spec import signed_mult
        spec = rwl.proof_spec_from_floor(
            {'input_widths': [4, 3], 'product_bit': 6, 'output_index': 0})
        self.assertFalse(spec.any_signed())
        self.assertNotEqual(spec.canonical_json(), signed_mult(4, 3, True, True, 6, 0).canonical_json())

    def test_embedded_spec_floor_is_preserved(self):
        from input_spec import signed_mult
        want = signed_mult(4, 3, True, True, 6, 0)
        got = rwl.proof_spec_from_floor({'input_widths': [4, 3], 'spec': want.obj()})
        self.assertEqual(got.canonical_json(), want.canonical_json())


class LegacyResumeRejectionTest(unittest.TestCase):
    def test_helper_flags_signed_upgrade_of_legacy_receipt(self):
        legacy = {'input_widths': [2, 2], 'c_width': 2, 'product_bit': 4, 'output_index': 0}
        modern = dict(legacy, spec={'spec_version': 1})
        self.assertTrue(rwl.legacy_resume_rejects_signed(legacy, False, False, True))
        self.assertFalse(rwl.legacy_resume_rejects_signed(legacy, False, False, False))
        # A receipt that carries a spec is governed by the signedness-conflict check.
        self.assertFalse(rwl.legacy_resume_rejects_signed(modern, True, True, True))

    @unittest.skipUnless((REPO / 'affine-extract').exists(), 'needs the affine extractor built')
    def test_cli_rejects_signed_upgrade_of_legacy_receipt(self):
        aig = REPO / 'examples' / 'word' / 'word-s-2x2-full.aig'
        with tempfile.TemporaryDirectory(dir='/tmp') as d:
            d = Path(d)
            (d / 'search' / 'frontier').mkdir(parents=True)
            (d / 'search' / 'frontier' / 'summary.json').write_text(json.dumps(
                {'input_widths': [2, 2], 'product_bit': 3, 'output_index': 0, 'model': 'simple'}))
            proc = subprocess.run(
                [sys.executable, str(SEARCH / 'run_with_lean.py'), str(aig), '--out', str(d),
                 '--resume-lean', '--signed-c', '--c-width', '2', '--no-cert',
                 '--a-width', '2', '--b-width', '2'],
                cwd=str(REPO), capture_output=True, text=True, timeout=180)
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertIn('legacy unsigned receipt', proc.stderr + proc.stdout)


class ParseTimeRejectionTest(unittest.TestCase):
    AIG = REPO / 'examples' / 'word' / 'word-s-2x2-c2-full.aig'

    def _run(self, *extra):
        with tempfile.TemporaryDirectory(dir='/tmp') as d:
            cmd = [sys.executable, str(SEARCH / 'run_with_lean.py'), str(self.AIG),
                   '--out', str(Path(d) / 'o'), '--a-width', '2', '--b-width', '2',
                   '--c-width', '2', *extra]
            return subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True,
                                  timeout=180)

    def test_fixed_and_assume_is_rejected_at_parse_time(self):
        # The fixed+assumed sparse layout is deferred (docs/M4-final-result.md §6):
        # *any* --fixed+--assume combination is rejected before a tool is resolved
        # (no search runs) and is never bypassed by --no-cert.  Both the original
        # disjoint counterexample and an overlapping position are refused.
        for fixed, assume in ((('a:0=0'), ('b:0=0')), (('a:0=0'), ('a:0=0'))):
            with self.subTest(fixed=fixed, assume=assume):
                proc = self._run('--fixed', fixed, '--assume', assume, '--no-cert')
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn('cannot be combined', proc.stderr + proc.stdout)


class MissingModelMetadataTest(unittest.TestCase):
    WORD = REPO / 'examples' / 'word' / 'word-s-2x2-c2-full.spec.json'
    AIG = REPO / 'examples' / 'word' / 'word-s-2x2-c2-full.aig'

    def test_missing_search_summary_is_rejected(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as d:
            runs = Path(d) / 'runs'          # exists but carries no per-bit summary
            runs.mkdir()
            proc = subprocess.run(
                [sys.executable, str(SEARCH / 'emit_word_aggregate.py'), str(self.AIG),
                 str(self.WORD), '--runs', str(runs), '--out', str(Path(d) / 'agg')],
                cwd=str(REPO), capture_output=True, text=True, timeout=180)
            self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn('no search summary', proc.stderr + proc.stdout)


if __name__ == '__main__':
    unittest.main()
