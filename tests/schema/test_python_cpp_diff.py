"""Python/C++ semantic difference golden (M4 P6).

M5 ports the Python reference to C++.  This pins the behaviours where the two
languages diverge (floor vs truncating division, non-negative modulo, shifts
wider than 64 bits, overflow, JSON integer precision) so the port fixes them
deliberately, and the behaviours that must simply agree (arbitrary-precision
coefficients).
"""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / 'golden'
sys.path.insert(0, str(HERE))


class PythonCppDiffTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads((GOLDEN / 'python_cpp_diff.json').read_text())
        cls.by_id = {item['id']: item for item in cls.doc['items']}

    def test_python_expectations_are_frozen(self):
        for item in self.doc['items']:
            for example in item['examples']:
                got = eval(example['expr'], {'__builtins__': {}})  # noqa: S307 - trusted golden
                self.assertEqual(got, example['python'], f'{item["id"]}: {example["expr"]}')

    def test_divergent_items_actually_diverge(self):
        for item in self.doc['items']:
            if item['agree']:
                continue
            for example in item['examples']:
                if 'cpp' not in example:
                    continue
                self.assertNotEqual(example['python'], example['cpp'],
                                    f'{item["id"]}: {example["expr"]} unexpectedly agrees')

    def test_must_agree_items_pin_equality(self):
        for item_id in self.doc['must_agree']:
            item = self.by_id[item_id]
            self.assertTrue(item['agree'], f'{item_id} is listed as must_agree but not agree')
            for example in item['examples']:
                self.assertEqual(example['python'], example['cpp'], example['expr'])

    def test_every_diff_has_a_topics_and_note(self):
        for item in self.doc['items']:
            self.assertTrue(item.get('topic'))
            self.assertTrue(item.get('note'))
            self.assertIn(item['agree'], (True, False))


if __name__ == '__main__':
    unittest.main()
