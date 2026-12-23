#!/usr/bin/env python3
"""M5 line I: the pure C++ chain (end-to-end de-Python).

Runs the whole search and proof-generation chain through the C++ tools with no
Python, no Lean and no in-process helper invoked by any of them, then hands the
generated bundle to the *independent out-of-library* Lean auditor:

    ae-frontier   (weighted frontier / row geometry, replaces run_raw_frontier's
                   deterministic reconstruction)
      -> ae-discover   (candidate fitting, replaces run_carry_discovery)
      -> ae-carry      (carry edges + tail + terminal, in-process RUP screen)
      -> ae-emit prepare-lean  (proof source, replaces Python prepare_lean.py)
      -> ae-audit      (independent audit; links nothing from the generation lib)

The model-dependent SAT-screened record sets (the frozen upstream of M5 P2.1) are
consumed as committed ``--splice``/``--repairs`` summaries (``--records``); every
step after that is recomputed in C++.  Nothing in this chain reads ``search/``.

The generation end (``ae-emit prepare-lean`` and ``ae-audit``) invokes no Python
and no Lean: it is a pure function of the raw AIG, the specification and the
committed evidence.  The search end forks only the declared third-party CaDiCaL
program (``--solver``), exactly as M5 P5 records.

CPU budget is fixed to one core throughout (``--jobs 1``, ``--cpus 1``,
``AFFINITY_ENGINE_CPUS=1``, no ``taskset``).
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SEARCH = REPO / 'search'


def call(command, **kwargs):
    subprocess.run([str(x) for x in command], check=True, **kwargs)


def module_dir(out: Path, prefix: str) -> Path:
    return out / Path(*prefix.split('.')) if prefix else out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('raw', type=Path)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--records', type=Path, required=True,
                   help='directory with the frozen front-end records: '
                        'input-spec.json, splice.json, repairs.json')
    p.add_argument('--model', default=None, help='override the splice model (auto|simple|radix*)')
    p.add_argument('--solver', type=Path, default=Path('/usr/bin/cadical'),
                   help='declared CaDiCaL program for the search end')
    p.add_argument('--seconds', type=int, default=16)
    p.add_argument('--conflicts', type=int, default=5000000)
    p.add_argument('--module-prefix', default='')
    p.add_argument('--bin-dir', type=Path, default=REPO / 'build' / 'cpp',
                   help='directory holding the installed ae-* tools')
    p.add_argument('--ae-audit', type=Path, default=None,
                   help='path to ae-audit (default: <bin-dir>/../audit/ae-audit)')
    p.add_argument('--support-dir', type=Path, default=SEARCH,
                   help='fixed Lean support modules (BoothMathSign etc.)')
    p.add_argument('--lean', type=Path, default=None, help='Lean executable (audit)')
    p.add_argument('--lean-path', type=Path, action='append', default=[],
                   help='LEAN_PATH entries for the audit (foundation + PacSat)')
    p.add_argument('--trusted-lean', type=Path, default=REPO / 'audit' / 'lean',
                   help='trusted AEAudit canonical-semantics source root (interface v3)')
    p.add_argument('--policy', type=Path, default=REPO / 'schemas' / 'axiom-policy.json')
    p.add_argument('--schema', type=Path, default=REPO / 'audit' / 'statement-schema.json')
    p.add_argument('--no-audit', action='store_true', help='stop after the proof source')
    a = p.parse_args()
    os.environ.setdefault('AFFINITY_ENGINE_CPUS', '1')

    raw = a.raw.resolve()
    out = a.out.resolve()
    records = a.records.resolve()
    spec = records / 'input-spec.json'
    splice = records / 'splice.json'
    repairs = records / 'repairs.json'
    for need in (spec, splice):
        if not need.exists():
            p.error(f'missing front-end record {need}')

    bin_dir = a.bin_dir.resolve()
    ae_frontier = bin_dir / 'ae-frontier'
    ae_discover = bin_dir / 'ae-discover'
    ae_carry = bin_dir / 'ae-carry'
    ae_emit = bin_dir / 'ae-emit'
    ae_audit = (a.ae_audit or (bin_dir.parent / 'audit' / 'ae-audit')).resolve()
    for need in (ae_frontier, ae_discover, ae_carry, ae_emit):
        if not need.exists():
            p.error(f'missing chain tool {need}; build with cmake --build build -j1')

    out.mkdir(parents=True, exist_ok=False)
    frontier = out / 'frontier'
    candidates = out / 'candidates'
    roster = candidates / 'candidate-roster.json'
    proof = out / 'proof'
    prefix = a.module_prefix

    model_args = ['--model', a.model] if a.model else []

    # 1. Weighted frontier / row geometry (replaces run_raw_frontier).
    frontier_args = [ae_frontier, raw, '--input-spec', spec, '--splice', splice,
                     '--out', frontier, *model_args]
    if repairs.exists():
        frontier_args += ['--repairs', repairs]
    call(frontier_args)

    # 2. Candidate fitting (replaces run_carry_discovery).
    call([ae_discover, raw, frontier, '--out', candidates, '--jobs', '1'])

    # 3. Carry edges + tail + terminal, in-process C++ RUP screen.
    rc = subprocess.run([str(ae_carry), str(raw), '--frontier', str(frontier),
                         '--roster', str(roster), '--out', str(out),
                         '--solver', str(a.solver), '--checker', '',
                         '--seconds', str(a.seconds), '--conflicts', str(a.conflicts),
                         '--jobs', '1'], check=False)
    print(f'ae-carry exit {rc.returncode}', file=sys.stderr)
    if rc.returncode != 0:
        return 2

    # 4. Proof source (replaces Python prepare_lean.py).  Pure C++: no Python.
    emit = [ae_emit, 'prepare-lean', raw, out, proof, '--solver', a.solver,
            '--support-dir', a.support_dir]
    if prefix:
        emit += ['--module-prefix', prefix]
    call(emit)
    manifest = module_dir(proof, prefix) / 'build-manifest.json'
    doc = json.loads(manifest.read_text())

    if a.no_audit:
        print('proof source generated (audit skipped)')
        return 0

    # 5. Independent audit (ae-audit links nothing from the generation library).
    if not ae_audit.exists():
        p.error(f'missing ae-audit at {ae_audit}')
    lean = a.lean or Path(shutil.which('lean') or 'lean')
    lean_path = [str(q) for q in a.lean_path]
    audit = out / 'audit'
    audit_args = [ae_audit, '--manifest', manifest, '--raw', raw, '--spec', spec,
                  '--policy', a.policy, '--schema', a.schema, '--out', audit,
                  '--trusted-lean', a.trusted_lean,
                  '--lean', lean, '--jobs', '1', '--cpus', '1']
    if prefix:
        audit_args += ['--module-prefix', prefix]
    for q in lean_path:
        audit_args += ['--lean-path', q]
    call(audit_args)
    verified = json.loads((audit / 'index.json').read_text())
    if not verified.get('independently_audited'):
        print('the independent audit did not confirm the bundle', file=sys.stderr)
        return 2
    print(f'pure C++ chain independently audited: {verified["audit_theorem"]}')
    print(f'producer audit target: {doc["audit_theorem"]}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
