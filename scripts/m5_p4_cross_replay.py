#!/usr/bin/env python3
"""M5 P4.8 cross-replay: Python/C++ generation over the ported branches.

For each requested case this runs the frozen Python reference pipeline
(``run_with_lean.py``: search + Python proof generation + independent Lean
audit), regenerates the *ported* proof-source modules with the C++ ``ae-emit``
driver, checks the C++ modules match the reference byte for byte (modulo the
output directory) and independently compiles the C++-generated sub-chain.

The four named cases of the plan are enumerated so the report records, for every
``search x generation`` combination, whether it ran and where it diverged.  The
C++ generation backend currently covers the 4.1/4.2 branches (screen_rup,
emit_screened_lrat, emit_frontier_bound, emit_weighted_chain,
emit_terminal_bound, emit_edge_composition); the remaining rows (4.3 edge
bounds, 4.4 guard/bridge, 4.5 row/booth/math-join, 4.6 cofactor/word) are
reported as deferred with their blocking row instead of being silently skipped.

Usage:
    PAC_SAT_LEAN_DIR=... LEAN=/usr/bin/lean \
        python3 scripts/m5_p4_cross_replay.py --all --out /tmp/opencode/p4-xreplay
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'search'))

CASES = {
    'irr-simple-1x1-b0': dict(
        aig='examples/unsigned_irregular_shape/simple-1x1.aig',
        args=['--a-width', '1', '--b-width', '1', '--product-bit', '0',
              '--output-index', '0', '--model', 'simple', '--solver-seconds', '4'],
        ported=True),
    'fixed-simple-4x3-a0-b5': dict(
        aig='examples/fixed_bits/and-4x3-a0fixed.aig',
        args=['--input-spec', 'examples/fixed_bits/spec-a0fixed.json', '--model', 'simple',
              '--solver-seconds', '8'],
        ported=True),
    'bridge-radix8-area-high-b63': dict(
        aig='examples/unsigned_mult_partial_out/radix8-area-high.aig',
        args=['--a-width', '32', '--b-width', '32', '--product-bit', '63',
              '--output-index', '0', '--model', 'auto', '--module-prefix', 'Bit0'],
        ported=False, blocked_by='4.4 emit_guard_bridge/emit_guard_selectors'),
    'm4-signed-assumed-2x2-c2': dict(
        aig='examples/signed_mac/signed-mac-2x2-c2.aig',
        args=['--a-width', '2', '--b-width', '2', '--c-width', '2', '--product-bit', '4',
              '--output-index', '0', '--model', 'simple', '--signed-a', '--signed-b',
              '--signed-c', '--assume', 'a:0=0'],
        ported=False, blocked_by='4.6 emit_cofactor_transfer/prepare_lean_assumed'),
    'word-u-2x2-c3-order': dict(
        aig='examples/word/word-u-2x2-c3-order.aig',
        kind='word', ported=False,
        blocked_by='4.6 emit_word_aggregate/run_word'),
}


def ae_emit():
    p = os.environ.get('AE_EMIT')
    if p and Path(p).exists():
        return Path(p)
    cand = REPO / 'build' / 'cpp' / 'ae-emit'
    return cand if cand.exists() else None


def lean_ok():
    base = Path(os.environ.get('PAC_SAT_LEAN_DIR', REPO / 'toolchain'))
    return (base / '.lake' / 'build' / 'lib' / 'lean' / 'PacSat.olean').exists()


def lean_path():
    base = Path(os.environ.get('PAC_SAT_LEAN_DIR', REPO / 'toolchain'))
    entries = [str(REPO / 'lean-foundation'), str(base / '.lake' / 'build' / 'lib' / 'lean')]
    entries += sorted(str(p) for p in (base / '.lake' / 'packages').glob('*/.lake/build/lib/lean'))
    return ':'.join(entries)


def run_reference(case, work):
    run_dir = work / 'reference'
    env = {**os.environ, 'AFFINITY_ENGINE_CPUS': '1'}
    proc = subprocess.run([sys.executable, str(REPO / 'search' / 'run_with_lean.py'),
                           str(REPO / case['aig']), *case['args'], '--out', str(run_dir),
                           '--jobs', '1', '--cpus', '1'], env=env, capture_output=True, text=True,
                          timeout=1800)
    return run_dir, proc.returncode == 0, proc.stderr[-400:]


def cpp_generate(case, run_dir, work):
    """Regenerate the ported modules with ae-emit; return (out_dir, modules, audit)."""
    ae = ae_emit()
    out = work / 'cpp-source'
    out.mkdir()
    evidence = run_dir / 'search'
    reference = run_dir / 'proof-source'
    leaf = next(reference.glob('Run_*.lean')).stem
    subprocess.run([str(ae), 'screened-lrat', str(evidence / 'terminal' / 'candidate-0'), str(out),
                    str(reference / 'original-source.hex')], check=True, capture_output=True)
    subprocess.run([str(ae), 'frontier-bound', str(REPO / case['aig']), str(evidence / 'frontier'),
                    str(out / 'FreshRawInput.lean')], check=True, capture_output=True)
    subprocess.run([str(ae), 'terminal-bound', str(evidence / 'terminal' / 'candidate-0'),
                    str(evidence / 'frontier' / 'weighted-frontiers.json'), leaf,
                    str(out / 'RawTerminal.lean')], check=True, capture_output=True)
    subprocess.run([str(ae), 'weighted-chain', str(evidence), str(out / 'WeightedChain.lean')],
                   check=True, capture_output=True)
    modules = [leaf + '.lean', 'FreshRawInput.lean', 'RawTerminal.lean', 'WeightedChain.lean']
    mismatches = []
    for name in modules:
        cpp = (out / name).read_text()
        for a, b in ((str(out), str(reference)),
                     (str(out.parent / 'fresh-source.hex'),
                      str(reference.parent / 'fresh-source.hex')),
                     (str(out.parent / 'fresh-augmented.hex'),
                      str(reference.parent / 'fresh-augmented.hex'))):
            cpp = cpp.replace(a, b)
        if cpp != (reference / name).read_text():
            mismatches.append(name)
    audit = None
    if lean_ok():
        env = {**os.environ, 'LEAN_PATH': f'{out}:{lean_path()}'}
        lean = os.environ.get('LEAN') or shutil.which('lean')
        compiled = []
        for module in (leaf, 'FreshRawInput', 'RawTerminal', 'WeightedChain'):
            r = subprocess.run([lean, '-R', str(out), '-o', str(out / (module + '.olean')),
                                str(out / (module + '.lean'))], env=env, capture_output=True,
                               text=True, timeout=600)
            if r.returncode == 0:
                compiled.append(module)
            elif module == 'WeightedChain':
                # WeightedChain imports the per-edge CheckedEdge_* modules, which
                # the C++ edge-bound emitter (4.3) does not yet produce; that is
                # the only expected gap.
                break
            else:
                break
        audit = dict(compiled_modules=compiled)
    return out, modules, mismatches, audit


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--case', action='append', default=[])
    p.add_argument('--all', action='store_true')
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    names = list(CASES) if a.all or not a.case else a.case
    if ae_emit() is None:
        p.error('build ae-emit first (cmake --build build -j1)')
    a.out.mkdir(parents=True, exist_ok=True)
    report = []
    for name in names:
        case = CASES[name]
        entry = {'case': name, 'ported': case['ported'],
                 'blocked_by': case.get('blocked_by')}
        if not case['ported']:
            report.append(entry)
            print(f'{name}: DEFERRED ({case["blocked_by"]})')
            continue
        work = a.out / name
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True)
        run_dir, ok, err = run_reference(case, work)
        entry['python_search_and_generation'] = bool(ok)
        if ok:
            audit = json.loads((run_dir / 'lean-audit' / 'index.json').read_text())
            entry['python_audited'] = bool(audit.get('independently_audited'))
            _, modules, mismatches, cpp_audit = cpp_generate(case, run_dir, work)
            entry['cpp_modules'] = modules
            entry['cpp_first_divergence'] = mismatches[0] if mismatches else None
            entry['cpp_chain_matches_reference'] = not mismatches
            entry['cpp_chain_compiled_modules'] = (cpp_audit or {}).get('compiled_modules', [])
            entry['cpp_chain_audited'] = bool(
                cpp_audit and 'WeightedChain' in cpp_audit.get('compiled_modules', []))
        else:
            entry['error'] = err
        report.append(entry)
        print(json.dumps(entry))
    (a.out / 'cross-replay-report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(f'report: {a.out / "cross-replay-report.json"}')


if __name__ == '__main__':
    main()
