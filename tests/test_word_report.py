import unittest
from pathlib import Path

from word_spec import POEntry
from run_word import bit_report


class WordReportTest(unittest.TestCase):
    def test_bit_report_summarises_the_cost_sources(self):
        status = {'steps': {'candidates': 0.5, 'edges': 1.5, 'tail': 2.0},
                  'model': 'radix4', 'cert_mode': 'lrat', 'lean_end_to_end': 'audited',
                  'external_terminal': 'screened', 'audit_theorem': 'AffinityEngine.Bit3.End2End.mult'}
        audit = {'proof_artifacts': {'A': {'seconds': 3.0}, 'B': {'seconds': 4.0}},
                 'audit': {'seconds': 1.0}}
        rec = bit_report(Path('/tmp/out'), POEntry(output_index=4, result_bit=3), status, audit, 12.345)
        self.assertEqual(rec['result_bit'], 3)
        self.assertEqual(rec['output_index'], 4)
        self.assertEqual(rec['module_prefix'], 'Bit3')
        self.assertEqual(rec['status'], 'audited')
        self.assertEqual(rec['search_seconds'], 4.0)
        self.assertEqual(rec['lean_seconds'], 8.0)
        self.assertEqual(rec['model'], 'radix4')
        self.assertEqual(rec['cert_mode'], 'lrat')
        self.assertEqual(rec['seconds'], 12.345)

    def test_bit_report_flags_unclosed_and_failed(self):
        self.assertEqual(bit_report(Path('/tmp/o'), POEntry(0, 1), {'external_terminal': 'unclosed'}, None, 1.0)['status'],
                         'unclosed')
        self.assertEqual(bit_report(Path('/tmp/o'), POEntry(0, 1), None, None, 1.0)['status'], 'failed')


if __name__ == '__main__':
    unittest.main()
