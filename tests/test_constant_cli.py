import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from aigio import Builder
from booth_splice import make_rows, reference
from input_spec import fixed_unsigned

REPO = Path(__file__).resolve().parents[1]
RUNNER = REPO / 'search' / 'run_with_lean.py'


def build_fixed(folder, fixed, bit=5, a_width=4, b_width=3):
    """A compact scenario-A netlist implementing A*B with the listed bits tied."""
    spec = fixed_unsigned(a_width, b_width, fixed, result_bit=bit, output_index=bit,
                          layout='compact')
    n = len(spec.pi_indices())
    builder = Builder(n)
    rows = make_rows(builder, spec, False, (), 'simple')
    bits = reference(builder, spec, rows, spec.result_width, {}, 'simple')
    aig = Path(folder) / 'fixed.aig'
    aig.write_bytes(builder.encode(bits))
    spec_path = Path(folder) / 'spec.json'
    spec_path.write_text(spec.canonical_json() + '\n')
    return aig, spec_path, spec


def run(args):
    return subprocess.run([sys.executable, str(RUNNER), *args], cwd=str(REPO),
                          capture_output=True, text=True)


class FixedCliTest(unittest.TestCase):
    def test_fixed_input_spec_run_closes(self):
        with TemporaryDirectory() as d:
            aig, spec, _ = build_fixed(d, ['a:0=0'])
            out = Path(d) / 'out'
            p = run([str(aig), '--input-spec', str(spec), '--out', str(out), '--no-cert', '--jobs', '4'])
            self.assertEqual(p.returncode, 0, p.stderr[-2000:])
            status = json.loads((out / 'status.json').read_text())
            self.assertEqual(status['external_terminal'], 'screened')
            self.assertIn('spec_sha256', status)

    def test_wrong_fixed_spec_is_unprovable(self):
        with TemporaryDirectory() as d:
            aig, _, _ = build_fixed(d, ['a:0=0'])
            wrong = Path(d) / 'wrong.json'
            wrong.write_text(fixed_unsigned(4, 3, ['a:0=1'], result_bit=5, output_index=5,
                                            layout='compact').canonical_json() + '\n')
            out = Path(d) / 'out'
            p = run([str(aig), '--input-spec', str(wrong), '--out', str(out), '--no-cert', '--jobs', '4'])
            self.assertEqual(p.returncode, 2, p.stderr[-2000:])
            search_status = json.loads((out / 'search' / 'status.json').read_text())
            self.assertEqual(search_status['external_terminal'], 'unclosed')

    def test_resume_rejects_spec_mismatch(self):
        with TemporaryDirectory() as d:
            aig, spec, _ = build_fixed(d, ['a:0=0'])
            out = Path(d) / 'out'
            self.assertEqual(run([str(aig), '--input-spec', str(spec), '--out', str(out),
                                  '--no-cert', '--jobs', '4']).returncode, 0)
            wrong = Path(d) / 'wrong.json'
            wrong.write_text(fixed_unsigned(4, 3, ['a:0=1'], result_bit=5, output_index=5,
                                            layout='compact').canonical_json() + '\n')
            p = run([str(aig), '--input-spec', str(wrong), '--out', str(out), '--resume-lean', '--no-cert'])
            self.assertNotEqual(p.returncode, 0)
            self.assertIn('does not match the saved search', p.stderr)

    def test_contradictory_fixed_is_rejected(self):
        with TemporaryDirectory() as d:
            aig, _, _ = build_fixed(d, ['a:0=0'])
            out = Path(d) / 'out'
            p = run([str(aig), '--a-width', '4', '--b-width', '3', '--product-bit', '5',
                     '--fixed', 'a:0=0', '--fixed', 'a:0=1', '--out', str(out), '--no-cert'])
            self.assertNotEqual(p.returncode, 0)
            self.assertIn('duplicate fixed assignment', p.stderr)

    def test_input_spec_and_widths_conflict(self):
        with TemporaryDirectory() as d:
            aig, spec, _ = build_fixed(d, ['a:0=0'])
            out = Path(d) / 'out'
            p = run([str(aig), '--input-spec', str(spec), '--a-width', '4', '--out', str(out), '--no-cert'])
            self.assertNotEqual(p.returncode, 0)
            self.assertIn('cannot be combined', p.stderr)

    def test_fixed_requires_widths(self):
        with TemporaryDirectory() as d:
            aig, _, _ = build_fixed(d, ['a:0=0'])
            out = Path(d) / 'out'
            p = run([str(aig), '--fixed', 'a:0=0', '--out', str(out), '--no-cert'])
            self.assertNotEqual(p.returncode, 0)
            self.assertIn('requires explicit', p.stderr)


if __name__ == '__main__':
    unittest.main()
