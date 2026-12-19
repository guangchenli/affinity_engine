#!/usr/bin/env python3
"""Prove every result bit of a multi-output word independently (M3 line C).

Each ``(output_index, result_bit)`` entry is run in its own fresh ``/tmp``
directory through the single-bit entry point, isolated by ``--module-prefix
Bit{result_bit}`` so the per-bit Lean products can coexist in one root for the
later aggregation step.  The run collects a per-bit cost report (search and
Lean seconds, model, closure state and the deterministic budget metadata) for
the shared-frontier optimisation gate and the regression baseline.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from glob import glob
from pathlib import Path

from aigio import read as read_aig
from word_spec import load_word_spec

HERE = Path(__file__).resolve().parent
REPO = HERE.parent


def _tool(name, env):
    if os.environ.get(env):
        return Path(os.environ[env])
    import shutil
    found = shutil.which(name)
    return Path(found) if found else None


def foundation_paths():
    lake = Path(os.environ['PAC_SAT_LEAN_DIR']) if os.environ.get('PAC_SAT_LEAN_DIR') else REPO / 'toolchain'
    core = lake / '.lake' / 'build' / 'lib' / 'lean'
    return [REPO / 'lean-foundation', core] + sorted(
        Path(x) for x in glob(str(lake / '.lake' / 'packages' / '*' / '.lake' / 'build' / 'lib' / 'lean')))


def aggregate_word(a, out, aig, ok):
    """Assemble the Word.End2End theorem and audit it with lean_build_graph."""
    if a.no_cert:
        return {'status': 'skipped_no_cert'}
    if not ok:
        return {'status': 'skipped_incomplete'}
    lean = a.lean or _tool('lean', 'LEAN')
    if lean is None:
        return {'status': 'skipped_no_lean'}
    aggdir = out / 'aggregate'
    lean_paths = list(a.lean_path) + foundation_paths()
    emit_cmd = [sys.executable, str(HERE / 'emit_word_aggregate.py'), str(aig),
                str(a.word_spec), '--runs', str(out), '--out', str(aggdir),
                '--lean', str(lean.absolute()), '--cpus', str(a.cpus),
                '--lean-seconds', str(a.lean_seconds)]
    for path in lean_paths:
        emit_cmd += ['--lean-path', str(path)]
    if subprocess.run(emit_cmd).returncode != 0:
        return {'status': 'emit_failed'}
    manifest = json.loads((aggdir / 'word-aggregate-manifest.json').read_text())
    cmd = [sys.executable, str(HERE / 'lean_build_graph.py'), manifest['entry'],
           '--roots', *manifest['roots'], '--lean', str(lean.absolute()),
           '--oleans', str(out / 'aggregate-oleans'), '--logs', str(out / 'aggregate-logs'),
           '--audit', manifest['aggregate_theorem'], '--jobs', '1', '--cpus', str(a.cpus),
           '--seconds', str(a.lean_seconds)]
    paths = [Path(p) for p in manifest['olean_dirs']] + lean_paths
    for path in dict.fromkeys(map(str, paths)):
        cmd += ['--lean-path', path]
    proc = subprocess.run(cmd)
    index = out / 'aggregate-logs' / 'index.json'
    # The aggregate is audited only when *this* build succeeded and its freshly
    # written index is independently audited; a non-zero builder return code must
    # never be reported as audited (which would let a stale index be reused).
    audited = (proc.returncode == 0 and index.is_file()
               and json.loads(index.read_text()).get('independently_audited', False))
    return {'status': 'audited' if audited else 'failed',
            'theorem': manifest['aggregate_theorem'], 'claim': manifest['claim'],
            'manifest': str(aggdir / 'word-aggregate-manifest.json'),
            'returncode': proc.returncode}


def bit_report(out, entry, status, audit, seconds):
    steps = status.get('steps', {}) if status else {}
    search_seconds = round(sum(v for v in steps.values() if isinstance(v, (int, float))), 3)
    lean_seconds = None
    if audit and isinstance(audit.get('proof_artifacts'), dict):
        proofs = audit['proof_artifacts']
        lean_seconds = round(sum(v.get('seconds', 0) for v in proofs.values())
                             + audit.get('audit', {}).get('seconds', 0), 3)
    if status is None:
        state = 'failed'
    elif status.get('lean_end_to_end') == 'audited':
        state = 'audited'
    elif status.get('external_terminal') == 'screened':
        state = 'screened'
    else:
        state = 'unclosed'
    return {'result_bit': entry.result_bit, 'output_index': entry.output_index,
            'module_prefix': f'Bit{entry.result_bit}', 'status': state,
            'seconds': round(seconds, 3), 'search_seconds': search_seconds,
            'lean_seconds': lean_seconds, 'model': status.get('model') if status else None,
            'cert_mode': status.get('cert_mode') if status else None,
            'audit_theorem': status.get('audit_theorem') if status else None,
            'external_terminal': status.get('external_terminal') if status else None,
            'out': str(out)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('aig', type=Path)
    p.add_argument('word_spec', type=Path)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--solver', type=Path)
    p.add_argument('--affine-extractor', type=Path)
    p.add_argument('--lean', type=Path)
    p.add_argument('--lean-path', type=Path, action='append', default=[])
    p.add_argument('--model', default='auto')
    p.add_argument('--solver-seconds', type=int, default=16)
    p.add_argument('--lean-seconds', type=int, default=225)
    p.add_argument('--conflicts', type=int, default=5000000)
    p.add_argument('--recovery-rounds', type=int, default=4)
    p.add_argument('--jobs', type=int, default=4)
    p.add_argument('--cpus', type=int, default=0)
    p.add_argument('--no-cert', action='store_true')
    p.add_argument('--continue', dest='keep_going', action='store_true',
                   help='run every bit even after a failure (default: stop at the first)')
    p.add_argument('--aggregate', action='store_true',
                   help='assemble and independently audit the whole-word aggregate theorem')
    p.add_argument('--report', type=Path)
    a = p.parse_args()

    aig = a.aig.resolve()
    out = a.out.resolve()
    if not out.is_relative_to('/tmp'):
        p.error('use a fresh /tmp output directory')
    spec = load_word_spec(a.word_spec)
    n_pi, _, outputs = read_aig(aig)
    spec.validate(pi_count=n_pi)
    for entry in spec.po_map:
        if entry.output_index >= len(outputs):
            p.error(f'output_index {entry.output_index} exceeds the {len(outputs)} AIG outputs')
    raw_sha256 = hashlib.sha256(aig.read_bytes()).hexdigest()

    out.mkdir(parents=True, exist_ok=False)
    (out / 'word-spec.json').write_text(spec.canonical_json() + '\n')
    specs = out / 'specs'
    specs.mkdir()

    solver = a.solver or _tool('cadical', 'CADICAL')
    if solver is None:
        p.error('set CADICAL or --solver to the CaDiCaL executable')

    prefix = ['--model', a.model, '--solver-seconds', str(a.solver_seconds),
              '--lean-seconds', str(a.lean_seconds), '--conflicts', str(a.conflicts),
              '--recovery-rounds', str(a.recovery_rounds), '--jobs', str(a.jobs)]
    if a.cpus:
        prefix += ['--cpus', str(a.cpus)]
    if a.lean:
        prefix += ['--lean', str(a.lean)]
    for path in a.lean_path:
        prefix += ['--lean-path', str(path)]
    if a.affine_extractor:
        prefix += ['--affine-extractor', str(a.affine_extractor)]
    if a.no_cert:
        prefix += ['--no-cert']

    bits = []
    stopped = False
    for entry in spec.po_map:
        k = entry.result_bit
        label = f'Bit{k}'
        if stopped:
            bits.append({'result_bit': k, 'output_index': entry.output_index,
                         'module_prefix': label, 'status': 'skipped', 'out': None})
            continue
        spec_path = specs / f'{label}.json'
        spec_path.write_text(spec.per_bit(k).canonical_json() + '\n')
        bit_out = out / label
        cmd = [sys.executable, str(HERE / 'run_with_lean.py'), str(aig),
               '--input-spec', str(spec_path), '--out', str(bit_out),
               '--module-prefix', label, '--solver', str(solver), *prefix]
        start = time.monotonic()
        proc = subprocess.run(cmd)
        elapsed = time.monotonic() - start
        status_path = bit_out / 'status.json'
        status = json.loads(status_path.read_text()) if status_path.is_file() else None
        audit_path = Path(status['lean_audit']) if status and status.get('lean_audit') else None
        audit = json.loads(audit_path.read_text()) if audit_path and audit_path.is_file() else None
        rec = bit_report(bit_out, entry, status, audit, elapsed)
        rec['returncode'] = proc.returncode
        bits.append(rec)
        if proc.returncode != 0 and not a.keep_going:
            stopped = True

    if a.no_cert:
        good = {'screened'}
    else:
        good = {'audited'}
    ok = all(b.get('status') in good for b in bits)
    summary = {s: sum(1 for b in bits if b.get('status') == s)
               for s in ('audited', 'screened', 'unclosed', 'failed', 'skipped')}
    aggregate = None
    if a.aggregate:
        aggregate = aggregate_word(a, out, aig, ok)
    report = {
        'aig': str(aig), 'raw_sha256': raw_sha256, 'word_sha256': spec.word_sha256(),
        'claim': spec.claim(), 'full_word': spec.is_full_word(),
        'result_width': spec.base.result_width, 'bit_count': len(spec.po_map),
        'budget': {'solver': str(solver), 'model': a.model, 'solver_seconds': a.solver_seconds,
                   'lean_seconds': a.lean_seconds, 'conflicts': a.conflicts,
                   'recovery_rounds': a.recovery_rounds, 'cpus': a.cpus,
                   'cert_mode': 'none' if a.no_cert else 'lrat'},
        'bits': bits, 'summary': summary, 'complete': ok, 'aggregate': aggregate,
    }
    report_path = a.report or (out / 'word-report.json')
    report_path.write_text(json.dumps(report, indent=2) + '\n')
    audited = ok and (aggregate is None or aggregate.get('status') == 'audited')
    print(json.dumps({'claim': report['claim'], 'complete': ok, 'aggregate': aggregate,
                      'summary': summary, 'report': str(report_path)}, indent=2))
    return 0 if audited else 2


if __name__ == '__main__':
    raise SystemExit(main())
