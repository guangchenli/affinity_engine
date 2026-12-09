from itertools import product
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aigio import Builder
from cold_booth_candidates import signed_eval
from carry_recovery import recover, relax_exact_candidates
from probe_terminal_split import split_carry


class TerminalSplitTest(unittest.TestCase):
    def test_recovery_keeps_screening_when_an_interval_reaches_the_output(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            cand = root / 'candidates'
            cand.mkdir()
            (cand / 'candidate-roster.json').write_text('{"exact": [], "interval": []}')
            endpoint = root / 'endpoint'
            endpoint.mkdir()
            index = endpoint / 'index.json'
            attempts = []
            labels = []

            def run(label, program, *_args, **_kwargs):
                if program == 'carry_refine.py':
                    labels.append(label)
                    if len(attempts) < 2:
                        attempts.append({'status': 'unclosed'})
                        index.write_text(json.dumps({'attempts': attempts}))

            settings = SimpleNamespace(product_bit=63, recovery_rounds=4, seconds=1,
                                       jobs=1, refine_attempts=1)
            states = [{'cut': 63, 'width': 1, 'offset': 0, 'terms': []}]
            with patch('carry_recovery.merge_receipts', return_value=states), \
                    patch('carry_recovery.relax_exact_candidates', return_value=[]):
                recover(settings, root, root / 'raw.aig', root / 'frontier', cand,
                        root / 'edges', root / 'tail', endpoint, None, None, run, None)

            self.assertEqual(labels, ['recovery-1-refine', 'recovery-2-refine',
                                      'recovery-3-refine'])

    def test_relaxation_accounts_for_the_sign_of_the_removed_term(self):
        builder = Builder(3)
        shallow = builder.land(2, 4)
        deep = builder.land(shallow, 6)
        with TemporaryDirectory() as folder:
            raw = Path(folder) / 'raw.aig'
            raw.write_bytes(builder.encode([deep]))
            for coefficient in (-1, 1):
                with self.subTest(coefficient=coefficient):
                    states = [dict(cut=8)]
                    exact = [dict(cut=24, offset=3, terms=[[shallow, -1], [deep, coefficient]])]
                    relaxed, = relax_exact_candidates(raw, exact, states)
                    self.assertEqual(relaxed['relaxed_from_exact'], deep)
                    self.assertEqual(relaxed['terms'], [[shallow, -1]])
                    self.assertEqual(relaxed['offset'], 3 + min(0, coefficient))
                    self.assertTrue(relaxed['bracket_only'])

    def test_complemented_cut_preserves_both_mismatch_branches(self):
        builder = Builder(3)
        carry = builder.land(2, 4)
        raw = builder.lxor(builder.land(carry ^ 1, 6), 4)
        expected = builder.lxor(builder.land(carry, 6), 2)

        _, (masked, active), propagates = split_carry(builder, raw, expected, carry ^ 1)
        for inputs in product((0, 1), repeat=3):
            with self.subTest(inputs=inputs):
                values = signed_eval(3, builder.gates, list(inputs), 1)

                def value(lit):
                    return values[lit // 2] ^ (lit & 1)

                mismatch = value(raw) ^ value(expected)
                self.assertEqual(value(propagates), inputs[2])
                self.assertEqual(value(masked), mismatch & (1 ^ inputs[2]))
                self.assertEqual(value(active), mismatch & inputs[2])
