"""C-PR3/C-PR4: whole-word aggregation end-to-end, plus the mapping guard.

Each case runs ``run_word --aggregate`` in certified mode, so every result bit
is proved and independently audited and the aggregate ``AffinityEngine.Word.
End2End.{word,wordMac,conjunction}`` is compiled and axiom-audited in its own
right.  This is slow on one core and therefore opt-in:

    AE_WORD_E2E=1 taskset -c 5 env AFFINITY_ENGINE_CPUS=1 \
        PAC_SAT_LEAN_DIR=... LEAN=... \
        python3 -m unittest tests.test_word_end_to_end

Covered: an unsigned whole word, MAC words with C narrower / equal / wider than
A*B (including the top carry bit), the ``acc-next`` accumulation word
(``next_acc = A*B + acc_current``), a partial map (conjunction only), and a
wrong result-bit mapping whose bit produces a counterexample and blocks the
aggregate (the correct mapping above is the positive control).
"""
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
WORD = REPO / 'examples' / 'word'
ACC = REPO / 'examples' / 'mac' / 'acc-next-u-4x4-a8.aig'
ENABLED = os.environ.get('AE_WORD_E2E') == '1'


def cpus():
    try:
        return max(1, int(os.environ.get('AFFINITY_ENGINE_CPUS', '1') or 1))
    except ValueError:
        return 1


@unittest.skipUnless(ENABLED, 'set AE_WORD_E2E=1 to run the whole-word end-to-end suite')
class WordEndToEndTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(SEARCH))
        from input_spec import mac_unsigned
        from word_spec import POEntry, WordSpec
        cls.base = Path(tempfile.mkdtemp(prefix='ae-word-e2e-', dir='/tmp'))
        cls.WordSpec, cls.POEntry = WordSpec, POEntry
        # The 4x4 + 8-bit accumulator full word (W = 9).
        acc = mac_unsigned(4, 4, 8, 0, 0)
        cls.acc_spec = cls.base / 'acc-next.spec.json'
        cls.acc_spec.write_text(WordSpec(acc, tuple(POEntry(i, i) for i in range(acc.result_width)))
                                .canonical_json() + '\n')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, 'base', ''), ignore_errors=True)

    def run_word(self, aig, spec, name, aggregate=True, timeout=3600, model=None):
        out = self.base / name
        cmd = [sys.executable, str(SEARCH / 'run_word.py'), str(aig), str(spec),
               '--out', str(out), '--solver-seconds', '16', '--lean-seconds', '225',
               '--jobs', '1', '--cpus', str(cpus())]
        if model:
            cmd += ['--model', model]
        if aggregate:
            cmd.append('--aggregate')
        proc = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True, timeout=timeout)
        report = json.loads((out / 'word-report.json').read_text()) if (out / 'word-report.json').is_file() else None
        return proc, report

    def assert_aggregate(self, report, theorem):
        self.assertEqual(report['aggregate']['status'], 'audited', report['aggregate'])
        self.assertEqual(report['aggregate']['theorem'], theorem)

    def test_unsigned_whole_word(self):
        proc, report = self.run_word(WORD / 'word-u-2x3-full.aig', WORD / 'word-u-2x3-full.spec.json', 'u-full')
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + proc.stderr[-1500:])
        self.assertEqual(report['summary']['audited'], report['bit_count'])
        self.assert_aggregate(report, 'AffinityEngine.Word.End2End.word')

    def test_mac_words_narrow_equal_wide_c(self):
        # These three cases are pinned to model=simple in the frozen catalog
        # (tests/regression_cases.json); a uniform search model is required for
        # the whole-word transport (W17), so an explicit model is passed exactly
        # as the signed word cases below do.
        for name, theorem in (('word-u-2x2-c3', 'AffinityEngine.Word.End2End.wordMac'),
                              ('word-u-2x2-c4', 'AffinityEngine.Word.End2End.wordMac'),
                              ('word-u-2x2-c5', 'AffinityEngine.Word.End2End.wordMac')):
            with self.subTest(case=name):
                proc, report = self.run_word(WORD / f'{name}-full.aig', WORD / f'{name}-full.spec.json',
                                             name, model='simple')
                self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + proc.stderr[-1500:])
                self.assertEqual(report['summary']['audited'], report['bit_count'])
                self.assert_aggregate(report, theorem)

    def test_acc_next_whole_word(self):
        proc, report = self.run_word(ACC, self.acc_spec, 'acc-next')
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + proc.stderr[-1500:])
        self.assertEqual(report['summary']['audited'], 9)
        self.assert_aggregate(report, 'AffinityEngine.Word.End2End.wordMac')

    def test_partial_map_is_a_conjunction(self):
        proc, report = self.run_word(WORD / 'word-u-2x3-partial.aig', WORD / 'word-u-2x3-partial.spec.json', 'u-partial')
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + proc.stderr[-1500:])
        self.assertEqual(report['claim'], 'conjunction')
        self.assertFalse(report['full_word'])
        self.assert_aggregate(report, 'AffinityEngine.Word.End2End.conjunction')

    def test_signed_whole_words_and_mac(self):
        # Signed / mixed signedness, with and without an addend.  The signed
        # aggregate picks the canonical resultNat RHS and proves it equal across
        # the independently generated per-bit modules; a uniform search model is
        # required for that transport.
        cases = (('word-s-2x2', 'AffinityEngine.Word.End2End.word'),
                 ('word-s-2x3', 'AffinityEngine.Word.End2End.word'),
                 ('word-s-2x2-c2', 'AffinityEngine.Word.End2End.wordMac'),
                 ('word-s-2x3-c2', 'AffinityEngine.Word.End2End.wordMac'),
                 ('word-s-fixed-2x3', 'AffinityEngine.Word.End2End.word'),
                 ('word-s-fixed-c5', 'AffinityEngine.Word.End2End.wordMac'))
        for name, theorem in cases:
            with self.subTest(case=name):
                proc, report = self.run_word(WORD / f'{name}-full.aig',
                                             WORD / f'{name}-full.spec.json', name, model='simple')
                self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + proc.stderr[-1500:])
                self.assertEqual(report['summary']['audited'], report['bit_count'])
                self.assert_aggregate(report, theorem)

    def test_signed_partial_is_a_conjunction(self):
        proc, report = self.run_word(WORD / 'word-s-2x2-c2-full.aig',
                                     WORD / 'word-s-2x2-c2-partial.spec.json', 's-partial',
                                     model='simple')
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + proc.stderr[-1500:])
        self.assertEqual(report['claim'], 'conjunction')
        self.assertFalse(report['full_word'])
        self.assert_aggregate(report, 'AffinityEngine.Word.End2End.conjunction')

    def test_wrong_result_bit_mapping_blocks_the_aggregate(self):
        from input_spec import legacy_unsigned
        base = legacy_unsigned(2, 3, 0, 0)
        # Output 2 holds result bit 2; claiming it is bit 3 is false, so the
        # per-bit search must return a counterexample and the aggregate must be
        # refused.  (test_unsigned_whole_word is the correct-mapping control.)
        wrong = self.WordSpec(base, (self.POEntry(0, 0), self.POEntry(1, 1),
                                     self.POEntry(2, 3), self.POEntry(3, 2), self.POEntry(4, 4)))
        spec = self.base / 'wrong.spec.json'
        spec.write_text(wrong.canonical_json() + '\n')
        proc, report = self.run_word(WORD / 'word-u-2x3-full.aig', spec, 'wrong')
        self.assertNotEqual(proc.returncode, 0, proc.stdout[-1500:])
        self.assertNotEqual(report['aggregate']['status'], 'audited')
        self.assertTrue(any(b['status'] in ('failed', 'unclosed', 'skipped') for b in report['bits']),
                        report['bits'])


if __name__ == '__main__':
    unittest.main()
