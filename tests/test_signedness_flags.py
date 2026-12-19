"""M4 W1 / B2: signedness CLI flags must never be silently ignored.

The reported blocker was that ``--signed-c`` could be dropped on three paths:

* a *fresh* search honours A/B/C, but an explicit ``--input-spec`` fixes every
  operand's signedness and the pre-M4 code accepted a conflicting ``--signed-c``
  and then ran the unsigned construction;
* ``--resume-lean`` only compared ``--signed-a``/``--signed-b`` and missed
  ``--signed-c``.

These tests pin the unified request-resolution guard on the fresh, input-spec
and resume paths, plus the ``request_signedness`` / ``signedness_flags_conflict``
predicate it is built on.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SEARCH = REPO / 'search'
AIG = REPO / 'examples' / 'mac' / 'mac-u-2x3-c4.aig'

sys.path.insert(0, str(SEARCH))
from input_spec import mac_signed, mac_unsigned, signed_mult   # noqa: E402
from run_with_lean import (request_signedness,                   # noqa: E402
                           signedness_flags_conflict)


def _cadical():
    if os.environ.get('CADICAL'):
        return Path(os.environ['CADICAL'])
    found = shutil.which('cadical')
    return Path(found) if found else None


def _run_cli(args, timeout=600):
    return subprocess.run([sys.executable, str(SEARCH / 'run_with_lean.py'), *map(str, args)],
                          cwd=str(REPO), capture_output=True, text=True, timeout=timeout)


class FlagPredicateTest(unittest.TestCase):
    """The predicate that every path shares."""

    def test_unsigned_triple(self):
        spec = mac_unsigned(2, 3, 4, 0, 0)
        self.assertEqual(request_signedness(spec), (False, False, False))
        self.assertFalse(signedness_flags_conflict(spec, False, False, False))
        self.assertTrue(signedness_flags_conflict(spec, False, False, True))
        self.assertTrue(signedness_flags_conflict(spec, True, False, False))

    def test_signed_c_triple(self):
        spec = mac_signed(2, 3, 4, False, False, 0, 0, signed_c=True)
        self.assertEqual(request_signedness(spec), (False, False, True))
        # Supplying no flag leaves the (signed-C) request authoritative; a
        # matching --signed-c is fine, an unsigned --signed-c is a contradiction.
        self.assertFalse(signedness_flags_conflict(spec, False, False, False))
        self.assertFalse(signedness_flags_conflict(spec, False, False, True))
        self.assertTrue(signedness_flags_conflict(spec, True, False, True))

    def test_absent_addend_is_unsigned(self):
        spec = signed_mult(2, 2, True, False, 0, 0)
        self.assertEqual(request_signedness(spec), (True, False, False))
        self.assertFalse(signedness_flags_conflict(spec, True, False, False))
        # A signed-C flag on a multiplier with no addend is a contradiction.
        self.assertTrue(signedness_flags_conflict(spec, True, False, True))

    def test_every_set_flag_must_match_the_whole_triple(self):
        # Once a flag is given it must describe the full operand triple exactly:
        # a partial flag set on a fully signed receipt is a contradiction.
        spec = mac_signed(2, 2, 2, True, True, 0, 0, signed_c=True)
        self.assertFalse(signedness_flags_conflict(spec, True, True, True))
        self.assertTrue(signedness_flags_conflict(spec, True, False, False))
        self.assertTrue(signedness_flags_conflict(spec, False, False, True))


@unittest.skipUnless(_cadical() is not None, 'cadical is not available')
class CliSignednessGuardTest(unittest.TestCase):
    """The fresh / input-spec / resume paths end to end."""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix='ae-sflags-', dir='/tmp'))
        self.unsigned = self.base / 'u.spec.json'
        self.unsigned.write_text(mac_unsigned(2, 3, 4, 0, 0).canonical_json() + '\n')

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def test_fresh_signed_c_is_honoured(self):
        # B2 fresh path: the request must be built as signed C, never silently
        # unsigned.  The search may counterexample (the AIG is an unsigned MAC),
        # but the resolved specification carried into the search must say so.
        import json
        out = self.base / 'fresh'
        _run_cli([AIG, '--a-width', '2', '--b-width', '3', '--c-width', '4',
                  '--signed-c', '--product-bit', '0', '--model', 'simple', '--no-cert',
                  '--out', out, '--solver-seconds', '16'])
        summary = json.loads((out / 'search' / 'frontier' / 'summary.json').read_text())
        self.assertEqual(summary['spec']['c']['signed'], True)

    def test_input_spec_conflicting_signed_c_is_rejected(self):
        proc = _run_cli([AIG, '--input-spec', self.unsigned, '--signed-c',
                         '--model', 'simple', '--no-cert', '--out', self.base / 'o'])
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn('conflict with --input-spec', proc.stderr)

    def test_input_spec_conflicting_signed_a_is_rejected(self):
        proc = _run_cli([AIG, '--input-spec', self.unsigned, '--signed-a',
                         '--model', 'simple', '--no-cert', '--out', self.base / 'o'])
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn('conflict with --input-spec', proc.stderr)

    def test_matching_input_spec_still_runs(self):
        proc = _run_cli([AIG, '--input-spec', self.unsigned, '--model', 'simple',
                         '--no-cert', '--out', self.base / 'ok', '--solver-seconds', '16'])
        self.assertEqual(proc.returncode, 0, proc.stderr[-1200:])

    def test_resume_with_signed_c_is_rejected(self):
        # No Lean is needed: the guard fires before any rebuild directory.  The
        # conflicting flag is caught even on a --no-cert receipt.
        first = self.base / 'r'
        _run_cli([AIG, '--a-width', '2', '--b-width', '3', '--c-width', '4',
                  '--product-bit', '0', '--model', 'simple', '--no-cert',
                  '--out', first, '--solver-seconds', '16'])
        before = sorted(first.glob('lean-rebuild-*'))
        proc = _run_cli([AIG, '--resume-lean', '--no-cert', '--signed-c', '--c-width', '4',
                         '--a-width', '2', '--b-width', '3', '--product-bit', '0',
                         '--model', 'simple', '--out', first])
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn('do not match the saved search specification', proc.stderr)
        self.assertEqual(sorted(first.glob('lean-rebuild-*')), before)


if __name__ == '__main__':
    unittest.main()
