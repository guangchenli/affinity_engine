import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from emit_edge_bound import resolve_rule_table


class RuleBankOrder(unittest.TestCase):
    def test_replay_recovers_legacy_tail_order_but_rejects_bad_trace(self):
        with TemporaryDirectory() as base:
            a, b = Path(base) / 'a', Path(base) / 'b'
            a.write_text(json.dumps({'row': [[4, 1], [6, -1]]}) + '\n')
            b.write_text(json.dumps({'row': [[4, 1], [8, -1]]}) + '\n')
            table = resolve_rule_table([a, b], [[4, 1]], [[8, 1]], [[0, -1]])
            self.assertEqual(table[0]['row'], [[4, 1], [8, -1]])
            with self.assertRaises(ValueError):
                resolve_rule_table([a, b], [[4, 1]], [[10, 1]], [[0, -1]])

    def test_replay_applies_scaling_to_both_ends(self):
        with TemporaryDirectory() as base:
            bank = Path(base) / 'affine.jsonl'
            row = {'row': [[4, 2], [6, -2]]}
            bank.write_text(json.dumps(row) + '\n')
            self.assertEqual(resolve_rule_table([bank], [[4, 1]], [[6, 1]], [[0, -1]], 2), [row])
            with self.assertRaises(ValueError):
                resolve_rule_table([bank], [[4, 1]], [[6, 1]], [[0, -1]])
