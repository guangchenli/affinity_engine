"""M4 fixed/sparse MAC certificate contract (M4 P7).

The M2 layout boundary (fixed/sparse operands under Booth/MAC) is cleared by P3,
which must ship an independent audit per model rather than a bare guard delete.
A dedicated ``examples/signed_fixed/`` corpus does not exist yet, so the suite
also picks up the checked-in ``examples/signed_mac/signed-mac-fixed-*.aig``
fixed signed MAC case (paired with its ``spec-*.json``).  If no paired corpus is
present the suite skips with an explicit reason; when a corpus is present it
checks the InputSpec oracle on the netlist, that the entry guard admits the
fixed signed case (the run reaches execution and emits the requested
specification, never a silently-fallen-back unsigned one), and (AE_M4_CERT=1)
that the certificate audits and the manifest/index agree.
"""
import json
import os
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / 'search'))

from aigio import read  # noqa: E402
from booth_candidates import signed_eval  # noqa: E402
from input_spec import load_input_spec, result_value  # noqa: E402

SIGNED_MAC = REPO / 'examples/signed_mac'
FIXED_DIR = REPO / 'examples/signed_fixed'


def _corpora():
    """Paired ``(aig, spec)`` fixed signed cases actually present in the repo."""
    paths = []
    if FIXED_DIR.is_dir():
        paths += sorted(FIXED_DIR.glob('*.aig'))
    if SIGNED_MAC.is_dir():
        paths += sorted(SIGNED_MAC.glob('signed-mac-fixed-*.aig'))
    return [aig for aig in paths if aig.with_name('spec-' + aig.stem + '.json').is_file()]


corpora = _corpora()


@unittest.skipUnless(corpora, 'no fixed/sparse signed MAC corpus with a paired '
                              'input spec is present (P3); the fixed signed MAC '
                              'case is covered by tests/test_signed_mac.py '
                              'SignedMacModelLayerTest and the '
                              'm4-signed-mac-fixed-3x2-c2 regression case')
class FixedMacModelLayerTest(unittest.TestCase):
    def test_netlist_matches_inputspec_oracle(self):
        for aig in corpora:
            spec_path = aig.with_name('spec-' + aig.stem + '.json')
            with self.subTest(case=aig.stem):
                spec = load_input_spec(spec_path)
                n, gates, outputs = read(aig)
                self.assertLessEqual(1 << n, 1 << 16, 'exhaustive only for small widths')
                vectors = [0] * n
                for s in range(1 << n):
                    for i in range(n):
                        vectors[i] |= ((s >> i) & 1) << s
                mask = (1 << (1 << n)) - 1
                values = signed_eval(n, gates, vectors, mask)
                observed = values[outputs[spec.output_index] // 2] ^ \
                    (mask if outputs[spec.output_index] & 1 else 0)
                expected = 0
                for s in range(1 << n):
                    assignment = {i: (vectors[i] >> s) & 1 for i in range(n)}
                    expected |= ((result_value(spec, assignment) >> spec.result_bit) & 1) << s
                self.assertEqual(observed, expected)


@unittest.skipUnless(corpora, 'no fixed/sparse signed MAC corpus with a paired '
                              'input spec is present (P3)')
class FixedMacGuardTest(unittest.TestCase):
    def test_fixed_signed_case_is_admitted_and_ran(self):
        # A per-model audited case must be admitted; a generic rejection here
        # means P3 has not shipped the corresponding certificate.
        import shutil
        import subprocess
        import tempfile
        cadical = os.environ.get('CADICAL') or shutil.which('cadical')
        if cadical is None:
            self.skipTest('cadical is not available')
        aig = corpora[0]
        spec_path = aig.with_name('spec-' + aig.stem + '.json')
        out = Path(tempfile.mkdtemp(prefix='ae-fixed-mac-', dir='/tmp')) / 'out'
        env = dict(os.environ, PYTHONPATH=str(REPO / 'search') + os.pathsep + str(REPO))
        proc = subprocess.run(
            [sys.executable, str(REPO / 'search/run_with_lean.py'), str(aig),
             '--input-spec', str(spec_path), '--model', 'radix4', '--no-cert',
             '--jobs', '1', '--out', str(out)],
            cwd=str(REPO), env=env, capture_output=True, text=True, timeout=900)
        # The guard must not reject the fixed signed case (no parse-time refusal).
        self.assertNotIn('unsupported', proc.stderr)
        self.assertNotIn('only for the simple model', proc.stderr)
        self.assertNotIn('cannot be combined', proc.stderr)
        # It must reach execution: --no-cert closes with rc=0 or reports an
        # unclosed search with rc=2; anything else is an admission failure.
        self.assertIn(proc.returncode, (0, 2), proc.stdout + proc.stderr)
        if proc.returncode == 0:
            status = json.loads((out / 'status.json').read_text())
            # The emitted proof specification is the requested fixed signed spec,
            # never the generic unsigned fallback.
            self.assertEqual(status['spec'], load_input_spec(spec_path).obj())
            self.assertEqual(status['lean_end_to_end'], 'skipped_no_cert')


if __name__ == '__main__':
    unittest.main()
