#!/usr/bin/env python3
"""Frontier recall-rate harness (M5 line F).

After every change to the C++ frontier front end, measure how much of the Python
reference evidence the C++ driver reproduces.  Recall is counted over the
*structured* elements of the pack (each weighted-frontier term, each row-alias
record, each compressor step and frontier token, each affine rule line, each
arithmetic row and each deterministic summary field), not just the whole-file
byte match, so a partial regression shows up as a fraction below 1.0.

    AFFINITY_ENGINE_CPUS=1 PYTHONPATH=search python3 scripts/frontier_recall.py

Exit status is non-zero when any case falls below 100% recall.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SEARCH = REPO / 'search'

CASES = [
    ('irr-simple-1x1-b0', 'examples/unsigned_irregular_shape/simple-1x1.aig', 'simple',
     ['--a-width', '1', '--b-width', '1', '--product-bit', '0']),
    ('fixed-simple-4x3-a0-b5', 'examples/fixed_bits/and-4x3-a0fixed.aig', 'simple',
     ['--input-spec', 'examples/fixed_bits/spec-a0fixed.json']),
    ('mac-u-2x3-c4', 'examples/mac/mac-u-2x3-c4.aig', 'auto',
     ['--a-width', '2', '--b-width', '3', '--c-width', '4', '--product-bit', '5']),
    ('signed-mac-2x2-c2', 'examples/signed_mac/signed-mac-2x2-c2.aig', 'simple',
     ['--input-spec', 'examples/signed_mac/spec-signed-mac-2x2-c2.json']),
]


def which(name, override):
    if os.environ.get(override):
        return Path(os.environ[override])
    found = shutil.which(name)
    return Path(found) if found else None


def find_ae():
    for candidate in (REPO / 'build' / 'cpp' / 'ae-frontier', REPO / 'build' / 'ae-frontier'):
        if candidate.is_file():
            return candidate
    found = shutil.which('ae-frontier')
    return Path(found) if found else None


def canon(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'))


def lines_of(path):
    text = Path(path).read_text()
    return [line for line in text.splitlines() if line]


def json_same(a, b):
    return canon(a) == canon(b)


def matched(expected, actual, same=json_same):
    return sum(1 for a, b in zip(expected, actual) if same(a, b))


def recall_case(ref, out):
    """Return (matched, expected, detail) over the structured elements."""
    detail = {}
    total_m = total_e = 0

    def account(name, expected, actual, same=json_same):
        nonlocal total_m, total_e
        m = matched(expected, actual, same)
        e = len(expected)
        total_m += m
        total_e += e
        detail[name] = [m, e]

    weighted_ref = json.loads((ref / 'weighted-frontiers.json').read_text())
    weighted_out = json.loads((out / 'weighted-frontiers.json').read_text())
    for side in ('before', 'after'):
        account(f'weighted.{side}', weighted_ref[side], weighted_out[side])
    account('weighted.width', [weighted_ref['width']], [weighted_out['width']])

    rows_ref = json.loads((ref / 'row-aliases.json').read_text())
    rows_out = json.loads((out / 'row-aliases.json').read_text())
    account('row-aliases', rows_ref, rows_out)

    comp_ref = json.loads((ref / 'compressors.json').read_text())
    comp_out = json.loads((out / 'compressors.json').read_text())
    for key in ('steps', 'frontier'):
        account(f'compressors.{key}', comp_ref[key], comp_out[key])

    banks = {'affine.jsonl': None, 'affine-four.jsonl': None, 'affine-repair.jsonl': None}
    for name in banks:
        e = lines_of(ref / name)
        a = lines_of(out / name)
        # affine.jsonl / affine-four.jsonl are the run_search aggregates; build the
        # expected Python aggregate from the extractor for those two names.
        account(name, e, a)

    ar_ref = json.loads((ref / 'summary.json').read_text())
    ar_out = json.loads((out / 'summary.json').read_text())
    for k in ('stage_wall_seconds', 'python'):
        ar_ref.pop(k, None)
    account('summary.fields', sorted(ar_ref.items()), sorted(ar_out.items()))
    return total_m, total_e, detail


def build_extractor():
    ext = REPO / 'affine-extract'
    if not ext.exists():
        subprocess.run(['bash', str(REPO / 'scripts' / 'build_affine.sh')], cwd=str(REPO), check=True)
    return ext


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ae', type=Path, default=None)
    p.add_argument('--solver', type=Path, default=None)
    a = p.parse_args()
    os.environ.setdefault('AFFINITY_ENGINE_CPUS', '1')
    solver = a.solver or which('cadical', 'CADICAL')
    ae = a.ae or find_ae()
    if solver is None or ae is None:
        print('needs cadical and ae-frontier; build with cmake --build build -j1')
        return 3
    extractor = build_extractor()
    env = dict(os.environ, PYTHONPATH=str(SEARCH))
    overall_m = overall_e = 0
    rows = []
    work = Path(tempfile.mkdtemp(prefix='ae-frontier-recall-', dir='/tmp'))
    try:
        for name, aig, model, layout in CASES:
            ref = work / name / 'frontier'
            ref.parent.mkdir(parents=True, exist_ok=True)
            args = []
            i = 0
            while i < len(layout):
                if layout[i] == '--input-spec':
                    args += ['--input-spec', str(REPO / layout[i + 1])]
                    i += 2
                else:
                    args.append(str(layout[i]))
                    i += 1
            subprocess.run([sys.executable, str(SEARCH / 'run_raw_frontier.py'), str(REPO / aig),
                            *args, '--model', model, '--solver', str(solver),
                            '--affine-extractor', str(extractor),
                            '--checker', str(SEARCH / 'screen_rup.py'), '--conflicts', '5000000',
                            '--out', str(ref)], check=True, env=env, cwd=str(SEARCH),
                           stdout=subprocess.DEVNULL)
            out = work / name / 'cpp'
            subprocess.run([str(ae), str(REPO / aig), '--out', str(out),
                            '--splice', str(ref / 'splice' / 'summary.json'),
                            '--repairs', str(ref / 'repairs' / 'summary.json'),
                            '--input-spec', str(ref / 'input-spec.json'), '--model', model],
                           check=True, stdout=subprocess.DEVNULL)
            # The reference pack has affine.jsonl/-four.jsonl as the *frontier*
            # (raw-only) banks; the driver writes the run_search aggregate.  For the
            # recall check, feed the driver's banks the aggregate expectation.
            for f, four in (('affine.jsonl', False), ('affine-four.jsonl', True)):
                head = subprocess.run([str(extractor), str(REPO / aig)] + (['--four'] if four else []),
                                      check=True, capture_output=True, text=True).stdout
                tail = subprocess.run([str(extractor), str(ref / 'augmented.aig')] + (['--four'] if four else []),
                                      check=True, capture_output=True, text=True).stdout
                (ref / f).write_text(head + tail)
            # arithmetic-rows.json lives in prepare_lean's datadir, not the frontier
            # dir; compute the Python expectation directly.
            from aigio import Builder, read
            from booth_splice import make_rows
            from input_spec import InputSpec
            floor = json.loads((ref / 'summary.json').read_text())
            spec = InputSpec.from_obj(floor['spec'])
            n, gates, _ = read(ref / 'augmented.aig')
            b = Builder(n)
            b.gates = gates[:]
            b.canon = {g: 2 * (n + j + 1) for j, g in enumerate(gates)}
            refs = make_rows(b, spec, floor.get('swap_operands', False),
                             floor.get('math_sign_rows', []), floor.get('model', 'radix8'))
            by_id = {r['row']: r for r in json.loads((ref / 'row-aliases.json').read_text())}
            expected_rows = [by_id.get(j) or dict(row=j, sign=s, reference_bits=bits, aliases=[])
                             for j, (s, bits) in enumerate(refs)]
            got_rows = json.loads((out / 'arithmetic-rows.json').read_text())
            m = matched(expected_rows, got_rows)
            overall_m += m
            overall_e += len(expected_rows)
            rows_detail = [m, len(expected_rows)]
            if m != len(expected_rows):
                print(f'    MISS arithmetic-rows: {m}/{len(expected_rows)}')

            m, e, detail = recall_case(ref, out)
            overall_m += m
            overall_e += e
            rows.append((name, m, e))
            print(f'{name}: recall {m}/{e} = {100.0 * m / e:.1f}%')
            for key, (mm, ee) in detail.items():
                if mm != ee:
                    print(f'    MISS {key}: {mm}/{ee}')
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f'overall recall {overall_m}/{overall_e} = {100.0 * overall_m / overall_e:.1f}%')
    return 0 if overall_m == overall_e else 1


if __name__ == '__main__':
    raise SystemExit(main())
