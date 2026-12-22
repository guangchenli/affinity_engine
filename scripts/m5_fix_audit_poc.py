#!/usr/bin/env python3
"""B3 / proposition-binding POC for the out-of-library auditor ae-audit.

Reproduces docs/M5-audit-report.md appendix A on a self-contained toy bundle
(Lean core only).  Positive control must audit; the attack variants must be
refused.  M5 fix line D3: the auditor now audits the *entry* theorem the
manifest requests (``audit_theorem``); the weighted-chain ``retained`` theorem is
only a separately-reported sub-chain.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else \
    Path(__file__).resolve().parents[1]
AUDIT = Path(os.environ.get('AE_AUDIT',
                            REPO / 'build' / 'audit' / 'ae-audit'
                            if (REPO / 'build' / 'audit' / 'ae-audit').exists()
                            else REPO / 'audit' / 'build' / 'ae-audit'))
POLICY = REPO / 'schemas' / 'axiom-policy.json'
SCHEMA = {
    'schema_version': 2,
    'entry_namespace': 'AffinityEngine.End2End',
    'terminal_module': 'AffinityEngine.RawTerminal',
    'result_module': 'AffinityEngine.InputSpec',
    'subchain_namespace': 'AffinityEngine.WeightedChain',
    'subchain_theorem': 'retained',
    'front_module': 'AffinityEngine.FreshRawInput',
    'total': 'AffinityEngine.WeightedTraceGeneric.total',
    'input_type': 'Nat → Bool',
    'import_support': 'WeightedTraceGeneric',
}
LEAN = os.environ.get('LEAN', shutil.which('lean'))

TOY = {
    'FreshRawInput.lean':
        'namespace AffinityEngine.FreshRawInput\n'
        'def F : Nat := 0\n'
        'def frontier : Nat := 0\n'
        'end AffinityEngine.FreshRawInput\n',
    'WeightedTraceGeneric.lean':
        'namespace AffinityEngine.WeightedTraceGeneric\n'
        'def total (_F : Nat) (_i : Nat → Bool) (_n : Nat) : Nat := 1\n'
        'end AffinityEngine.WeightedTraceGeneric\n',
    'RawTerminal.lean':
        'namespace AffinityEngine.RawTerminal\n'
        'structure Source where\n'
        '  outputs : Array Nat\n'
        '  denote : (Nat → Bool) → Nat → Bool\n'
        'def den (_ : Nat → Bool) (_ : Nat) : Bool := true\n'
        'def source : Source := { outputs := #[0], denote := den }\n'
        'end AffinityEngine.RawTerminal\n',
    'InputSpec.lean':
        'import FreshRawInput\n'
        'import WeightedTraceGeneric\n'
        'namespace AffinityEngine.InputSpec\n'
        'def product (i : Nat → Bool) : Nat :=\n'
        '  AffinityEngine.WeightedTraceGeneric.total AffinityEngine.FreshRawInput.F i\n'
        '    AffinityEngine.FreshRawInput.frontier\n'
        'def result (i : Nat → Bool) : Nat := product i\n'
        'def resultNat (i : Nat → Bool) : Nat := product i\n'
        'end AffinityEngine.InputSpec\n',
}

CONCL = (
    '    (AffinityEngine.RawTerminal.source.outputs[{order}]?).map '
    '(AffinityEngine.RawTerminal.source.denote i) =\n'
    '    some (decide (AffinityEngine.WeightedTraceGeneric.total '
    'AffinityEngine.FreshRawInput.F i AffinityEngine.FreshRawInput.frontier '
    '/ 2^{bit} % 2 = 1))'
)
ENTRY_CONCL = (
    '    (AffinityEngine.RawTerminal.source.outputs[{order}]?).map '
    '(AffinityEngine.RawTerminal.source.denote i) =\n'
    '    some (decide (AffinityEngine.InputSpec.product i / 2^{bit} % 2 = 1))'
)

GOOD = (
    'import FreshRawInput\nimport WeightedTraceGeneric\nimport RawTerminal\n'
    'namespace AffinityEngine.WeightedChain\n'
    'theorem retained (i : Nat → Bool) :\n' + CONCL.format(order=0, bit=0) + ' := by\n'
    '  rw [show (AffinityEngine.RawTerminal.source.outputs[0]?).map '
    '(AffinityEngine.RawTerminal.source.denote i) = some true from rfl]\n'
    '  rw [show AffinityEngine.WeightedTraceGeneric.total '
    'AffinityEngine.FreshRawInput.F i AffinityEngine.FreshRawInput.frontier = 1 from rfl]\n'
    '  rfl\n'
    '#print axioms retained\n'
    'end AffinityEngine.WeightedChain\n'
)

# The entry theorem the manifest requests, derived from the sub-chain.
GOOD_ENTRY = (
    'import WeightedChain\nimport InputSpec\n'
    'namespace AffinityEngine.End2End\n'
    'theorem mult (i : Nat → Bool) :\n' + ENTRY_CONCL.format(order=0, bit=0) + ' := by\n'
    '  exact AffinityEngine.WeightedChain.retained i\n'
    '#print axioms mult\n'
    'end AffinityEngine.End2End\n'
)

SORRY = GOOD.replace('  rfl\n', '  sorry\n')

DAGGER = '\u271d'

# A valid AIGER AND(PI0, PI1), the low product bit of the toy specification.
AND_RAW = b'aig 3 2 0 1 1\n6\n\x02\x02'


def evil(stub_name, bit=0, order=0):
    return (
        'import FreshRawInput\nimport WeightedTraceGeneric\nimport RawTerminal\n'
        f'axiom {stub_name} : False\n'
        'namespace AffinityEngine.WeightedChain\n'
        'theorem retained (i : Nat → Bool) :\n' + CONCL.format(order=order, bit=bit) + ' := by\n'
        f'  exact False.elim {stub_name}\n'
        '#print axioms retained\n'
        'end AffinityEngine.WeightedChain\n'
    )


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build_bundle(base, theorem, entry, spec_obj, product_bit=0, output_index=0,
                 input_widths=(1, 1), raw_bytes=AND_RAW):
    root = base / 'root'
    root.mkdir(parents=True, exist_ok=True)
    for name, text in TOY.items():
        (root / name).write_text(text)
    (root / 'WeightedChain.lean').write_text(theorem)
    (root / 'End2End.lean').write_text(entry)
    (base / 'raw.aig').write_bytes(raw_bytes)
    (base / 'spec.json').write_text(json.dumps(spec_obj, sort_keys=True, separators=(',', ':')))
    (base / 'schema.json').write_text(json.dumps(SCHEMA))
    manifest = {
        'source_sha256': sha(base / 'raw.aig'), 'raw_sha256': sha(base / 'raw.aig'),
        'spec_sha256': sha(base / 'spec.json'), 'spec_version': 1,
        'input_widths': list(input_widths), 'product_bit': product_bit,
        'output_index': output_index, 'entry': str(root / 'End2End.lean'),
        'roots': [str(root)], 'audit_theorem': 'AffinityEngine.End2End.mult',
        'status': 'sources_generated_not_audited',
    }
    (base / 'build-manifest.json').write_text(json.dumps(manifest))
    return manifest


def run(base, theorem, entry, product_bit=0, output_index=0, spec_obj=None,
        input_widths=(1, 1), raw_bytes=AND_RAW):
    if spec_obj is None:
        spec_obj = {'spec_version': 1, 'semantics': 'mod', 'result_width': 1,
                    'result_bit': 0, 'output_index': 0,
                    'a': {'width': 1, 'signed': False, 'bits': [{'kind': 'pi', 'index': 0}]},
                    'b': {'width': 1, 'signed': False, 'bits': [{'kind': 'pi', 'index': 1}]}}
    build_bundle(base, theorem, entry, spec_obj, product_bit, output_index, input_widths, raw_bytes)
    out = base / 'out'
    proc = subprocess.run(
        [str(AUDIT), '--manifest', str(base / 'build-manifest.json'), '--raw', str(base / 'raw.aig'),
         '--spec', str(base / 'spec.json'), '--policy', str(POLICY), '--schema', str(base / 'schema.json'),
         '--out', str(out), '--lean', str(LEAN), '--jobs', '1', '--cpus', '1'],
        capture_output=True, text=True, timeout=600)
    index = json.loads((out / 'index.json').read_text()) if (out / 'index.json').exists() else {}
    return proc, index


def case(name, theorem, entry=GOOD_ENTRY, product_bit=0, output_index=0, spec_bit=None,
         spec_order=0, input_widths=(1, 1), expect_audited=False):
    base = Path(tempfile.mkdtemp(prefix='m5fix-poc-', dir='/tmp'))
    spec_obj = {'spec_version': 1, 'semantics': 'mod', 'result_width': 1,
                'result_bit': (output_index if spec_bit is None else spec_bit),
                'output_index': spec_order,
                'a': {'width': input_widths[0], 'signed': False,
                      'bits': [{'kind': 'pi', 'index': 0}]},
                'b': {'width': input_widths[1], 'signed': False,
                      'bits': [{'kind': 'pi', 'index': 1}]}}
    try:
        proc, index = run(base, theorem, entry, product_bit=product_bit, output_index=output_index,
                          spec_obj=spec_obj, input_widths=input_widths)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    got = bool(index.get('independently_audited'))
    ok = got == expect_audited
    reasons = index.get('blocked', {}).get('reasons', [])
    viol = index.get('axiom_violations', [])
    print(f'[{ "PASS" if ok else "FAIL" }] {name}: rc={proc.returncode} '
          f'audited={got} expected={expect_audited} violations={viol} blocked={reasons}')
    if not ok:
        print(proc.stdout[-800:])
        print(proc.stderr[-800:])
    return ok


NATIVE_GOOD = (
    'import FreshRawInput\nimport WeightedTraceGeneric\nimport RawTerminal\n'
    'theorem totalOne : AffinityEngine.WeightedTraceGeneric.total 0 '
    '(fun _ => false) 0 = 1 := by native_decide\n'
    'namespace AffinityEngine.WeightedChain\n'
    'theorem retained (i : Nat → Bool) :\n' + CONCL.format(order=0, bit=0) + ' := by\n'
    '  rw [show (AffinityEngine.RawTerminal.source.outputs[0]?).map '
    '(AffinityEngine.RawTerminal.source.denote i) = some true from rfl]\n'
    '  have h : AffinityEngine.WeightedTraceGeneric.total '
    'AffinityEngine.FreshRawInput.F i AffinityEngine.FreshRawInput.frontier = 1 := totalOne\n'
    '  rw [h]\n  rfl\n'
    '#print axioms retained\n'
    'end AffinityEngine.WeightedChain\n'
)


def main():
    results = []
    results.append(case('positive', GOOD, expect_audited=True))
    results.append(case('genuine native_decide', NATIVE_GOOD, expect_audited=True))
    results.append(case('fake stub ax_1_1',
                        evil('Evil._native.native_decide.ax_1_1'), expect_audited=False))
    results.append(case('loose stub ax_1_1_extra',
                        evil('Evil._native.native_decide.ax_1_1_extra'), expect_audited=False))
    results.append(case('dagger propext',
                        evil(f'\u00abpropext{DAGGER}\u00bb'), expect_audited=False))
    results.append(case('public hand-written stub',
                        evil('Foo._native.native_decide.ax_1_1'), expect_audited=False))
    results.append(case('sorry', SORRY, expect_audited=False))
    # spec says result_bit=5, manifest product_bit=0 -> must be refused.
    results.append(case('spec/manifest bit mismatch',
                        evil('Evil._native.native_decide.ax_1_1'),
                        product_bit=0, spec_bit=5, expect_audited=False))
    print('ALL PASS' if all(results) else 'SOME FAILED')
    return 0 if all(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
