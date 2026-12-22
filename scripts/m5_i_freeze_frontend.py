#!/usr/bin/env python3
"""M5 line I: freeze the model-dependent front-end records for the C++ chain.

The pure C++ chain (``scripts/run_cpp.py``) starts from the SAT-screened record
sets that M5 P2.1 fixes as the "upstream inputs" (the AIG signature/compressor
discovery of ``booth_candidates``/``booth_splice``/``row_pairs``).  This helper
runs the frozen Python reference ``run_raw_frontier.py`` once and extracts the
compact records the C++ front end consumes:

    <records>/input-spec.json   canonical InputSpec (no trailing newline, so its
                                sha256 equals the recorded ``spec_sha256``)
    <records>/splice.json       ``splice/summary.json``
    <records>/repairs.json      ``repairs/summary.json``

This is a development/differential helper only; it is not part of the generation
path (``run_cpp.py`` never invokes it).  CPU budget: single core.

Usage:
    PYTHONPATH=search python3 scripts/m5_i_freeze_frontend.py \
        examples/fixed_bits/and-4x3-a0fixed.aig \
        --input-spec examples/fixed_bits/spec-a0fixed.json --model simple \
        --out tests/fixtures/m5i/fixed-simple-4x3-a0-b5
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SEARCH = REPO / 'search'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('raw', type=Path)
    p.add_argument('--input-spec', type=Path)
    p.add_argument('--a-width', type=int)
    p.add_argument('--b-width', type=int)
    p.add_argument('--c-width', type=int)
    p.add_argument('--product-bit', type=int)
    p.add_argument('--output-index', type=int)
    p.add_argument('--solver', type=Path, default=Path('/usr/bin/cadical'))
    p.add_argument('--extractor', type=Path, default=REPO / 'build' / 'cpp' / 'affinity-extract')
    p.add_argument('--model', default='auto')
    p.add_argument('--conflicts', type=int, default=5000000)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    os.environ.setdefault('AFFINITY_ENGINE_CPUS', '1')

    raw = a.raw.resolve()
    if not a.extractor.exists():
        sys.exit(f'build the affine extractor first: {a.extractor}')

    work = Path(tempfile.mkdtemp(prefix='m5i-freeze-', dir='/tmp'))
    env = dict(os.environ)
    env['PYTHONPATH'] = str(SEARCH) + os.pathsep + env.get('PYTHONPATH', '')
    cmd = [sys.executable, SEARCH / 'run_raw_frontier.py', raw]
    if a.input_spec:
        cmd += ['--input-spec', a.input_spec.resolve()]
    else:
        if a.a_width is None or a.b_width is None or a.product_bit is None:
            p.error('pass --input-spec or --a-width, --b-width and --product-bit')
        cmd += ['--a-width', a.a_width, '--b-width', a.b_width, '--product-bit', a.product_bit]
        if a.c_width:
            cmd += ['--c-width', a.c_width]
        cmd += ['--output-index', a.output_index or 0]
    cmd += ['--solver', a.solver, '--affine-extractor', a.extractor,
            '--checker', SEARCH / 'screen_rup.py', '--model', a.model,
            '--conflicts', a.conflicts, '--out', work / 'frontier']
    subprocess.run([str(x) for x in cmd], check=True, env=env, cwd=SEARCH)

    a.out.mkdir(parents=True, exist_ok=True)
    spec_src = work / 'frontier' / 'input-spec.json'
    (a.out / 'input-spec.json').write_bytes(spec_src.read_bytes().rstrip(b'\n'))
    for name, src in (('splice.json', work / 'frontier' / 'splice' / 'summary.json'),
                      ('repairs.json', work / 'frontier' / 'repairs' / 'summary.json')):
        (a.out / name).write_text(json.dumps(json.loads(src.read_text()), indent=1,
                                             sort_keys=True) + '\n')
    summary = json.loads((work / 'frontier' / 'summary.json').read_text())
    (a.out / 'records.json').write_text(json.dumps({
        'raw': str(raw.relative_to(REPO)) if raw.is_relative_to(REPO) else str(raw),
        'model': summary.get('model'),
        'spec_sha256': summary.get('spec_sha256'),
        'product_bit': summary.get('product_bit'),
        'output_index': summary.get('output_index'),
    }, indent=2, sort_keys=True) + '\n')
    print(f'froze front-end records in {a.out}')


if __name__ == '__main__':
    main()
