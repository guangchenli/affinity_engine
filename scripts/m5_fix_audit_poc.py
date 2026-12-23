#!/usr/bin/env python3
"""D6 auditor POC for the out-of-library auditor ae-audit (interface v3).

Runs a small, real-trusted-support bundle (the same helpers the auditor test
suite uses) and checks the M5 fix-line-D6 bindings:

  * the positive control audits (entry proves exactly ``AEAudit.Claim R``);
  * a swapped raw circuit changes the generated request constant, so the
    delivered entry no longer proves the closed goal and is refused;
  * a delivered entry with the wrong kernel type is refused;
  * a generated module that shadows a trusted module (``PacSat.lean`` /
    ``AEAudit/Semantics.lean``) is refused by the closed-namespace check;
  * a generated declaration under a trusted namespace is refused;
  * a replaced trusted semantics module is refused by content hash.

``AE_AUDIT`` may point at a baseline binary to reproduce the *before* behaviour.
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'tests' / 'schema'))
sys.path.insert(0, str(REPO / 'search'))

import test_cpp_audit as T  # noqa: E402


class Runner:
    def __init__(self):
        self.inst = T.AuditTest()
        self.inst.ae_audit = T.find_binary(
            'AE_AUDIT', os.environ,
            [REPO / 'audit' / 'build' / 'ae-audit', REPO / 'build' / 'audit' / 'ae-audit'])
        self.inst.lean = shutil.which('lean') or os.environ.get('LEAN')
        self.inst.lean_paths = T.lean_toolchain_paths()
        if not self.inst.ae_audit or not self.inst.lean or not self.inst.lean_paths:
            raise SystemExit('ae-audit, lean or the PacSat toolchain is not available')

    def fresh(self):
        self.inst.tmp = Path(tempfile.mkdtemp(prefix='m5d6-poc-'))
        self.inst.policy = T.POLICY
        self.inst.trusted_lean = T.AUDIT_LEAN

    def run(self):
        return self.inst.run_audit()


def main():
    runner = Runner()
    results = []

    def case(name, expect_audited, build, check=None):
        runner.fresh()
        try:
            build(runner.inst)
            rc, index = runner.run()
        finally:
            shutil.rmtree(runner.inst.tmp, ignore_errors=True)
        got = bool(index.get('independently_audited'))
        ok = (got == expect_audited) and (check is None or check(index))
        reasons = index.get('blocked', {}).get('reasons', [])
        viol = index.get('axiom_violations', [])
        print(f'[{"PASS" if ok else "FAIL"}] {name}: rc={rc} audited={got} '
              f'expected={expect_audited} violations={viol} blocked={reasons}')
        results.append(ok)

    case('positive', True, lambda t: t.build_bundle())

    def swapped_raw(t):
        t.build_bundle()
        (t.tmp / 'raw.aig').write_bytes(T.raw_bytes(False))
        m = dict(source_sha256=t.sha(t.tmp / 'raw.aig'),
                 raw_sha256=t.sha(t.tmp / 'raw.aig'),
                 spec_sha256=t.sha(t.tmp / 'spec.json'), spec_version=1,
                 input_widths=[1, 1], product_bit=0, output_index=0,
                 entry=str(t.tmp / 'root' / 'End2End.lean'), roots=[str(t.tmp / 'root')],
                 audit_theorem='AffinityEngine.End2End.mult', proof_interface_version=3,
                 status='sources_generated_not_audited')
        import json
        (t.tmp / 'build-manifest.json').write_text(json.dumps(m))

    def wrong_type(t):
        t.build_bundle(entry=(
            'import AEAudit.Request\nnamespace AffinityEngine.End2End\n'
            'theorem mult : True := trivial\nend AffinityEngine.End2End\n'))

    def shadow_module(t):
        t.build_bundle(extra_sources={'PacSat.lean': '-- shadow\n'})

    def shadow_decl(t):
        t.build_bundle(extra_sources={
            'Evil.lean': 'namespace AEAudit\ndef evilLean : Nat := 0\nend AEAudit\n'})

    def replaced_semantics(t):
        tdir = t.tmp / 'trusted'
        shutil.copytree(T.AUDIT_LEAN, tdir)
        (tdir / 'AEAudit' / 'Semantics.lean').write_text('-- replaced\n')
        t.build_bundle(trusted_lean=tdir)

    case('swapped raw circuit', False, swapped_raw)
    case('entry wrong kernel type', False, wrong_type,
         check=lambda i: any('kernel type' in r or 'type-check' in r
                             for r in i['blocked'].get('reasons', [])))
    case('module shadows PacSat', False, shadow_module,
         check=lambda i: any('shadows a trusted module' in r
                             for r in i['blocked'].get('reasons', [])))
    case('declaration under AEAudit', False, shadow_decl,
         check=lambda i: any('closed-namespace violation' in r
                             for r in i['blocked'].get('reasons', [])))
    case('replaced trusted semantics', False, replaced_semantics,
         check=lambda i: any('replaced' in r for r in i['blocked'].get('reasons', [])))

    print('ALL PASS' if all(results) else 'SOME FAILED')
    return 0 if all(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
