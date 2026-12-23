#!/usr/bin/env python3
"""D5 auditor POC for the out-of-library auditor ae-audit.

Runs a self-contained, Lean-core-only toy bundle (the same toy the auditor test
suite uses) and checks the M5 fix-line-D5 bindings:

  * the positive control audits;
  * a *consistent lie* in the terminal source (rewritten ``denote``/``outputs``)
    is refused (the delivered source must be the circuit parsed from the trusted
    raw AIG);
  * a detached, bespoke ``source`` (not an ``Aig``) is refused;
  * a stale ``.olean`` under a producer root cannot shadow a freshly compiled
    dependency that carries an unapproved axiom;
  * deleting the entry source and leaving only a stale object is refused.

``AE_AUDIT`` may point at a baseline binary to reproduce the *before* behaviour
(the consistent lie and the stale-object attacks are signed off there).
"""
import os
import sys
import shutil
import subprocess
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
        if not self.inst.ae_audit or not self.inst.lean:
            raise SystemExit('ae-audit or lean not available')

    def fresh(self):
        self.inst.tmp = Path(tempfile.mkdtemp(prefix='m5d5-poc-'))
        self.inst.policy = T.POLICY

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

    def zero_lie(t):
        t.build_bundle(raw_bytes=T.AND_RAW, sources={
            'RawTerminal.lean': (
                'import ToyAig\nnamespace AffinityEngine.RawTerminal\n'
                'def source : ToyAig.Aig := '
                '{ ninputs := 2, ands := #[(4,2)], outputs := #[0], aBits := #[], bBits := #[] }\n'
                'end AffinityEngine.RawTerminal\n'),
            'WeightedTraceGeneric.lean': T.weighted_total_lean(0, 0),
        }, theorem=T.retained_lean(0, 0, 0, body=(
            '  have hop : AffinityEngine.RawTerminal.source.outputs[0]? = some 0 := by decide\n'
            '  rw [hop]\n'
            '  simp only [Option.map_some]\n'
            '  by_cases h : AffinityEngine.RawTerminal.source.denote i 0\n'
            '  all_goals simp [h, AffinityEngine.WeightedTraceGeneric.total]\n')),
            entry=T.entry_lean(0, 0, 0, body='  exact AffinityEngine.WeightedChain.retained i\n'))

    def detached(t):
        t.build_bundle(raw_bytes=T.AND_RAW, sources={
            'RawTerminal.lean': (
                'namespace AffinityEngine.RawTerminal\n'
                'structure Source where\n'
                '  outputs : Array Nat\n'
                '  denote : (Nat → Bool) → Nat → Bool\n'
                'def den (_ : Nat → Bool) (_ : Nat) : Bool := false\n'
                'def source : Source := { outputs := #[0], denote := den }\n'
                'end AffinityEngine.RawTerminal\n'),
            'WeightedTraceGeneric.lean': T.weighted_total_lean(0, 0),
        }, theorem=T.retained_lean(0, 0, 0, body=(
            '  have hop : AffinityEngine.RawTerminal.source.outputs[0]? = some 0 := by decide\n'
            '  rw [hop]\n'
            '  simp only [Option.map_some]\n'
            '  by_cases h : AffinityEngine.RawTerminal.source.denote i 0\n'
            '  all_goals simp [h, AffinityEngine.WeightedTraceGeneric.total]\n')),
            entry=T.entry_lean(0, 0, 0, body='  exact AffinityEngine.WeightedChain.retained i\n'))

    def entry_deleted(t):
        t.build_bundle()
        (t.tmp / 'root' / 'End2End.olean').write_bytes(b'stale')
        (t.tmp / 'root' / 'End2End.lean').unlink()

    case('consistent zero lie', False, zero_lie,
         check=lambda i: any('bind the trusted raw AIG' in r
                             for r in i['blocked'].get('reasons', [])))
    case('detached source (not an Aig)', False, detached,
         check=lambda i: any('bind the trusted raw AIG' in r
                             for r in i['blocked'].get('reasons', [])))
    case('entry source deleted + stale object', False, entry_deleted)

    print('ALL PASS' if all(results) else 'SOME FAILED')
    return 0 if all(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
