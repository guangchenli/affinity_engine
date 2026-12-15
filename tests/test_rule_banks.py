import tempfile
import unittest
from pathlib import Path

from run_raw_frontier import AFFINE_BANKS, affine_rule_files, load_affine_rules


class RuleBanksTest(unittest.TestCase):
    def test_loads_only_the_two_aggregate_banks(self):
        # The carry search (carry_edges, carry_refine, final_edges) and the Lean
        # emission must resolve a receipt's positional rule IDs against the exact
        # same banks. The affine-aug*/affine-repair component files are already
        # folded into the two aggregates, so they must NOT be read separately:
        # a `affine*.jsonl` glob would append them again and shift every ID.
        with tempfile.TemporaryDirectory() as d:
            front = Path(d)
            extra = ('affine-aug.jsonl', 'affine-aug-four.jsonl', 'affine-repair.jsonl')
            for name in (*AFFINE_BANKS, *extra):
                (front / name).write_text('{"row": []}\n')
            self.assertEqual([p.name for p in affine_rule_files(front)], list(AFFINE_BANKS),
                             'the rule banks must be exactly the two aggregates')
            self.assertEqual(len(load_affine_rules(front)), len(AFFINE_BANKS),
                             'component files must not be loaded on top of the aggregates')


if __name__ == '__main__':
    unittest.main()
