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
(``next_acc = A*B + acc_current``) and a partial map (conjunction only).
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

    def run_word(self, aig, spec, name, aggregate=True, timeout=3600):
        out = self.base / name
        cmd = [sys.executable, str(SEARCH / 'run_word.py'), str(aig), str(spec),
               '--out', str(out), '--solver-seconds', '16', '--lean-seconds', '225',
               '--jobs', '1', '--cpus', str(cpus())]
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
        for name, theorem in (('word-u-2x2-c3', 'AffinityEngine.Word.End2End.wordMac'),
                              ('word-u-2x2-c4', 'AffinityEngine.Word.End2End.wordMac'),
                              ('word-u-2x2-c5', 'AffinityEngine.Word.End2End.wordMac')):
            with self.subTest(case=name):
                proc, report = self.run_word(WORD / f'{name}-full.aig', WORD / f'{name}-full.spec.json', name)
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


if __name__ == '__main__':
    unittest.main()
