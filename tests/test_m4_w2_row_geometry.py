"""M4 W2 regressions: signed MAC rows whose shifts are not monotone.

A signed ``simple`` MAC appends ``corr_recoder`` (shift ``na``) *before*
``corr_data`` (shift ``nd``), and a Booth MAC appends its ``corr_data`` (shift
``nd``) after the Booth data rows (shifts ``stride*j``).  When a middle row
vanishes modulo ``2^(bit+1)`` the recorded alias set is therefore *not* a
contiguous prefix of the reference rows.  ``prepare_lean.reconstruct_rows`` must
rebuild the complete list by the real row ID (the old
``range(len(row-aliases), len(references))`` duplicated the last row and dropped
a middle one, making ``emit_booth_math`` assert and ``emit_frontier_bound`` read
the wrong shift).

The first tests are pure geometry + reconstruction and always run.  The
certified end-to-end replays (which exercise ``emit_booth_math`` and
``emit_frontier_bound`` on a closed signed MAC) are opt-in:

    AE_M4_ROW_AUDIT=1 PAC_SAT_LEAN_DIR=... LEAN=... \
        python3 -m unittest tests.test_m4_w2_row_geometry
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
sys.path.insert(0, str(SEARCH))
sys.path.insert(0, str(REPO))

from input_spec import mac_signed  # noqa: E402
from partial_product_model import row_geometry, row_kinds  # noqa: E402
import prepare_lean  # noqa: E402

# The audit's single-bit signed MAC: simple, gap at row 3 (corr_recoder shift 3).
SIMPLE_SPEC = mac_signed(3, 2, 2, True, True, 2, 0, signed_c=True)
SIMPLE_MODEL = 'simple'
# A Booth MAC whose corr_data (shift 2) follows a skipped data row (shift 4).
BOOTH_SPEC = mac_signed(4, 2, 2, True, True, 2, 0, signed_c=True)
BOOTH_MODEL = 'radix4'

ENABLED = os.environ.get('AE_M4_ROW_AUDIT') == '1'


def contributing_row_ids(model, spec, target):
    """The row IDs whose shift can matter below ``target`` (the recorded set)."""
    width = target + 1
    return [j for j, (shift, _) in enumerate(row_geometry(model, spec, False))
            if shift < width]


class SignedMacRowGeometryTest(unittest.TestCase):
    def test_simple_signed_mac_aliases_are_not_a_prefix(self):
        ids = contributing_row_ids(SIMPLE_MODEL, SIMPLE_SPEC, SIMPLE_SPEC.result_bit)
        self.assertEqual(ids, [0, 1, 2, 4])
        self.assertEqual(row_kinds(SIMPLE_MODEL, SIMPLE_SPEC, False),
                         ['data', 'data', 'data', 'corr_recoder', 'corr_data', 'cross'])
        self.assertNotEqual(ids, list(range(len(ids))))

    def test_booth_signed_mac_correction_row_is_non_monotone(self):
        ids = contributing_row_ids(BOOTH_MODEL, BOOTH_SPEC, BOOTH_SPEC.result_bit)
        self.assertEqual(ids, [0, 1, 3])
        self.assertEqual(row_kinds(BOOTH_MODEL, BOOTH_SPEC, False),
                         ['data', 'data', 'data', 'corr_data', 'cross'])
        self.assertNotEqual(ids, list(range(len(ids))))

    def test_reconstruct_rows_fills_the_gap_in_order(self):
        for model, spec in ((SIMPLE_MODEL, SIMPLE_SPEC), (BOOTH_MODEL, BOOTH_SPEC)):
            with self.subTest(model=model):
                geometry = row_geometry(model, spec, False)
                references = [(0, [2 * j, 2 * j + 1]) for j in range(len(geometry))]
                recorded = [dict(row=j, sign=0, reference_sign=0,
                                 reference_bits=references[j][1], aliases=[[2 * j, 2 * j + 1]])
                            for j in contributing_row_ids(model, spec, spec.result_bit)]
                rebuilt = prepare_lean.reconstruct_rows(recorded, references)
                self.assertEqual([row['row'] for row in rebuilt], list(range(len(geometry))))
                # Every recorded row keeps its aliases; filled rows carry an empty list.
                for j, row in enumerate(rebuilt):
                    if j in {r['row'] for r in recorded}:
                        self.assertTrue(row['aliases'])
                    else:
                        self.assertEqual(row['aliases'], [])

    def test_reconstruct_rows_rejects_duplicate_and_out_of_range_ids(self):
        references = [(0, [0])]
        with self.assertRaises(ValueError):
            prepare_lean.reconstruct_rows(
                [dict(row=0, sign=0, reference_bits=[0], aliases=[]),
                 dict(row=0, sign=0, reference_bits=[0], aliases=[])], references)
        with self.assertRaises(ValueError):
            prepare_lean.reconstruct_rows(
                [dict(row=5, sign=0, reference_bits=[0], aliases=[])], references)


def _tool(name, env):
    if os.environ.get(env):
        return Path(os.environ[env])
    found = shutil.which(name)
    return Path(found) if found else None


@unittest.skipUnless(ENABLED, 'set AE_M4_ROW_AUDIT=1 to run the signed MAC row audit')
class SignedMacNonMonotoneAuditTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cadical = _tool('cadical', 'CADICAL')
        if cls.cadical is None:
            raise unittest.SkipTest('cadical is not available')
        extractor = REPO / 'affine-extract'
        if not extractor.exists() and (REPO / 'scripts' / 'build_affine.sh').exists():
            subprocess.run([str(REPO / 'scripts' / 'build_affine.sh')], cwd=str(REPO), check=True)
        core = Path(os.environ.get('PAC_SAT_LEAN_DIR', REPO / 'toolchain')) / '.lake' / 'build' / 'lib' / 'lean'
        if not (core / 'PacSat.olean').is_file():
            raise unittest.SkipTest('the Lean toolchain is not built')

    def _audit(self, spec, model):
        from tests.test_signed_mac import _synthetic_aig
        directory = Path(tempfile.mkdtemp(prefix='ae-m4-row-', dir='/tmp'))
        try:
            aig, specfile = _synthetic_aig(spec, model, False, directory)
            out = directory / 'out'
            env = dict(os.environ, PYTHONPATH=str(SEARCH) + os.pathsep + str(REPO),
                       LEAN=os.environ.get('LEAN', 'lean'))
            proc = subprocess.run(
                [sys.executable, str(SEARCH / 'run_with_lean.py'), str(aig),
                 '--input-spec', str(specfile), '--model', model, '--jobs', '1', '--cpus', '1',
                 '--solver-seconds', '30', '--out', str(out)],
                cwd=str(REPO), env=env, capture_output=True, text=True, timeout=1800)
            status = out / 'status.json'
            if not status.is_file():
                raise AssertionError(f'rc={proc.returncode}\n{proc.stdout[-1500:]}\n{proc.stderr[-1500:]}')
            st = json.loads(status.read_text())
            # The recorded rows must still show the gap (the fix must not mask it).
            frontier = json.loads((out / 'search' / 'frontier' / 'row-aliases.json').read_text())
            rebuilt = json.loads((out / 'proof-source' / 'arithmetic-rows.json').read_text())
            self.assertEqual([r['row'] for r in rebuilt], list(range(len(rebuilt))))
            self.assertEqual(st['lean_end_to_end'], 'audited')
            self.assertTrue(st['audit_theorem'].endswith('End2End.mac'), st['audit_theorem'])
            self.assertEqual([r['row'] for r in frontier],
                             contributing_row_ids(model, spec, spec.result_bit))
        finally:
            shutil.rmtree(directory, ignore_errors=True)

    def test_single_bit_signed_mac_audits(self):
        self._audit(SIMPLE_SPEC, SIMPLE_MODEL)

    def test_booth_non_monotone_correction_geometry_audits(self):
        self._audit(BOOTH_SPEC, BOOTH_MODEL)


if __name__ == '__main__':
    unittest.main()
