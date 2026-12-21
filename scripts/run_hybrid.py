#!/usr/bin/env python3
"""M5 P2 hybrid search: Python frontier + Python candidates + C++ carry edges.

The first cut of the hybrid chain keeps the model-dependent front end (AIG
signature/compressor discovery and LP/MILP candidate fitting) in Python, where
the numeric solver dependencies (SciPy/HiGHS) already live, and runs the
*carry-edge search and terminal check* in C++ (``ae-carry``).  The C++ evidence
bundle is then handed to the unchanged Python ``prepare_lean.py`` and audited by
the independent Lean checker.

    raw AIG
      -> run_raw_frontier.py            (Python: weighted frontier + affine banks)
      -> run_carry_discovery.py         (Python: candidate roster)
      -> ae-carry                       (C++: edges + tail + terminal, integer replay)
      -> prepare_lean.py                (Python: Lean source from receipts)
      -> lean_build_graph.py            (independent Lean kernel audit)

For a two-operand unsigned multiplier the geometry mirrors run_with_lean.py, so a
Python run and this hybrid run can be paired on the same frozen inputs for the
P2.1 differential.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SEARCH = REPO / 'search'


def call(command, **kwargs):
    subprocess.run([str(x) for x in command], check=True, **kwargs)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('raw', type=Path)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--cpp', type=Path, default=None, help='path to the ae-carry binary')
    p.add_argument('--solver', type=Path, required=True)
    p.add_argument('--checker', type=Path, default=SEARCH / 'screen_rup.py')
    p.add_argument('--input-spec', type=Path, default=None,
                   help='canonical InputSpec JSON (fixed/sparse layouts); replaces the width flags')
    p.add_argument('--a-width', type=int)
    p.add_argument('--b-width', type=int)
    p.add_argument('--product-bit', type=int)
    p.add_argument('--output-index', type=int, default=0)
    p.add_argument('--model', choices=('auto', 'simple', 'radix2', 'radix4', 'radix8'), default='auto')
    p.add_argument('--seconds', type=int, default=16)
    p.add_argument('--conflicts', type=int, default=5000000)
    p.add_argument('--lean', type=Path, default=None)
    p.add_argument('--lean-path', type=Path, action='append', default=[])
    p.add_argument('--no-lean', action='store_true', help='stop after preparing the Lean sources')
    a = p.parse_args()
    # The pinned single-core worktree: never fan out.
    os.environ.setdefault('AFFINITY_ENGINE_CPUS', '1')

    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    raw = a.raw.resolve()
    frontier = out / 'frontier'
    candidates = out / 'candidates'
    roster = candidates / 'candidate-roster.json'

    cpp = a.cpp or (REPO / 'build' / 'cpp' / 'ae-carry')
    extractor = REPO / 'affine-extract'
    if not extractor.exists():
        build = REPO / 'scripts' / 'build_affine.sh'
        if build.exists():
            call(['bash', build], cwd=REPO)
    if not Path(cpp).exists():
        p.error(f'build the C++ driver first: cmake --build build -j1 (expected {cpp})')

    env = dict(os.environ)
    env['PYTHONPATH'] = str(SEARCH) + os.pathsep + env.get('PYTHONPATH', '')
    if a.input_spec:
        layout = ['--input-spec', str(a.input_spec.resolve())]
    else:
        if a.a_width is None or a.b_width is None or a.product_bit is None:
            p.error('pass --input-spec or --a-width, --b-width and --product-bit')
        layout = ['--a-width', a.a_width, '--b-width', a.b_width,
                  '--product-bit', a.product_bit, '--output-index', a.output_index]

    # 1. Python frontier + affine rule bank.
    call([sys.executable, SEARCH / 'run_raw_frontier.py', raw, *layout, '--solver', a.solver,
          '--affine-extractor', extractor, '--model', a.model, '--conflicts', a.conflicts,
          '--out', frontier], env=env, cwd=SEARCH)

    # 2. Aggregate the affine banks exactly as run_search.py does, so a receipt's
    #    positional rule ids resolve against the same two banks the C++ search read.
    wide = frontier / 'affine-four.jsonl'
    with wide.open('w') as f:
        call([extractor, raw, '--four'], stdout=f)
    aug = frontier / 'augmented.aig'
    augfour = frontier / 'affine-aug-four.jsonl'
    with augfour.open('w') as f:
        call([extractor, aug, '--four'], stdout=f)
    with wide.open('a') as f:
        f.write(augfour.read_text())
    augbase = frontier / 'affine-aug.jsonl'
    with augbase.open('w') as f:
        call([extractor, aug], stdout=f)
    with (frontier / 'affine.jsonl').open('a') as f:
        f.write(augbase.read_text())

    # 3. Python candidate fitting (LP/MILP over the shared frontier).
    call([sys.executable, SEARCH / 'run_carry_discovery.py', raw, frontier, '--out', candidates,
          '--jobs', '1'], env=env, cwd=SEARCH)

    # 4. C++ carry search + terminal over the Python frontier.
    rc = subprocess.run([str(cpp), str(raw), '--frontier', str(frontier), '--roster', str(roster),
                         '--out', str(out), '--solver', str(a.solver), '--checker', str(a.checker),
                         '--seconds', str(a.seconds), '--conflicts', str(a.conflicts)], check=False)
    print(f'ae-carry exit {rc.returncode}', file=sys.stderr)
    result = json.loads((out / 'terminal' / 'result.json').read_text())
    if not result.get('closed_by_external_screen'):
        print('the C++ search did not close the terminal', file=sys.stderr)
        return 2

    # 5. Python Lean source generation reads the mixed bundle in place.
    proof = out / 'proof-source'
    call([sys.executable, SEARCH / 'prepare_lean.py', raw, out, proof, '--solver', a.solver],
         env=env, cwd=SEARCH)
    if a.no_lean:
        print('Lean sources prepared (audit skipped)')
        return 0

    if a.lean is None:
        found = shutil_which('lean')
        if not found:
            p.error('pass --lean or --no-lean')
        a.lean = Path(found)

    # 6. Independent Lean audit of the generated sources.
    manifest = json.loads((proof / 'build-manifest.json').read_text())
    audit = proof / 'lean-audit'
    call([sys.executable, SEARCH / 'lean_build_graph.py', manifest['entry'],
          '--roots', *manifest['roots'], '--lean', a.lean,
          '--oleans', out / 'oleans', '--logs', audit,
          '--audit', manifest['audit_theorem'], '--jobs', '1', '--cpus', '1',
          '--seconds', '225', '--memory-mib', '4160',
          *[x for q in a.lean_path for x in ('--lean-path', q)]], env=env, cwd=SEARCH)
    verified = json.loads((audit / 'index.json').read_text())
    if not verified.get('independently_audited'):
        print('the Lean audit did not complete', file=sys.stderr)
        return 2
    print(f'hybrid chain audited: {manifest["audit_theorem"]}')
    return 0


def shutil_which(name):
    import shutil
    return shutil.which(name)


if __name__ == '__main__':
    raise SystemExit(main())
