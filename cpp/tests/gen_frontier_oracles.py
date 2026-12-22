#!/usr/bin/env python3
"""Regenerate the golden oracle for the C++ frontier front end (M5 line F).

The oracle is the *Python* reference for the deterministic parts of the weighted
frontier / row geometry port: the row geometry and ``make_rows`` rows, the signed
addend token list, ``normalize_weighted_frontier`` + ``modular_signature``, the
``orient`` rule orientations, and two frozen end-to-end pipelines (a simple fixed
4x3 multiplier with a compressor trace, and an unsigned MAC with a signed-free
C addend).  The pipeline cases embed the raw AIG, the frozen candidate/repair
records their affine banks and the expected artefacts, so the C++ golden binary
replays them without Python, CaDiCaL or the affine extractor.

Run:  PYTHONPATH=search python3 cpp/tests/gen_frontier_oracles.py OUT.json
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / 'search'))

from aigio import Builder, read  # noqa: E402
from input_spec import InputSpec, fixed_unsigned, legacy_unsigned, mac_signed, mac_unsigned  # noqa: E402
from partial_product_model import row_geometry, row_kinds, row_layout  # noqa: E402
from booth_splice import make_rows  # noqa: E402
from sign_tail import modular_signature, normalize_weighted_frontier  # noqa: E402
from column_peel import orient  # noqa: E402
from input_spec import signed_addend_terms  # noqa: E402


def spec_of(obj):
    return InputSpec.from_obj(obj)


def geometry_case(model, swap, math_sign_rows, spec_obj, gates=()):
    spec = spec_of(spec_obj)
    n = sum(op.width for op in spec.operands())
    b = Builder(n)
    b.gates = [tuple(g) for g in gates]
    b.canon = {g: 2 * (n + i + 1) for i, g in enumerate(b.gates)}
    rows = make_rows(b, spec, swap, math_sign_rows, model)
    return {
        'model': model,
        'swap': swap,
        'math_sign_rows': list(math_sign_rows),
        'spec': spec_obj,
        'gates': [list(g) for g in gates],
        'kinds': row_kinds(model, spec, swap),
        'geometry': [[s, w] for s, w in row_geometry(model, spec, swap)],
        'layout': row_layout(model, spec, swap),
        'rows': [[int(sign), [int(l) for l in bits]] for sign, bits in rows],
    }


def addend_case(spec_obj, width):
    spec = spec_of(spec_obj)
    return {'spec': spec_obj, 'width': width,
            'terms': [[int(c), int(l)] for c, l in signed_addend_terms(spec, width)]}


def normalize_case(before, width):
    before_t = {(c, l): m for c, l, m in before}
    after = normalize_weighted_frontier(before_t, width)
    const, coeff = modular_signature(after, width)
    const_b, coeff_b = modular_signature(before_t, width)
    return {
        'before': before,
        'width': width,
        'after': [[int(c), int(l), int(m)] for (c, l), m in sorted(after.items())],
        'signature': [int(const), [[int(k), int(v)] for k, v in coeff]],
        'signature_before': [int(const_b), [[int(k), int(v)] for k, v in coeff_b]],
        'preserves': const == const_b and coeff == coeff_b,
    }


def orient_case(bank):
    rules = []
    for i, rule in enumerate(bank):
        rules.append({
            'rule': i,
            'row': rule['row'],
            'leaves': rule['leaves'],
            'orientations': [{'ins': [int(x) for x in ins], 'sum': int(s),
                              'carries': [int(k) for k in ks]}
                             for ins, (s, *ks) in orient(rule)],
        })
    return {'bank': bank, 'rules': rules}


PIPELINE_CASES = [
    {'name': 'fixed-simple-4x3-a0-b5',
     'raw': 'examples/fixed_bits/and-4x3-a0fixed.aig',
     'spec': 'examples/fixed_bits/spec-a0fixed.json',
     'model': 'simple'},
    {'name': 'mac-u-2x3-c4',
     'raw': 'examples/mac/mac-u-2x3-c4.aig',
     'spec': None,
     'model': 'auto', 'a_width': 2, 'b_width': 3, 'c_width': 4, 'product_bit': 5},
    {'name': 'signed-mac-2x2-c2',
     'raw': 'examples/signed_mac/signed-mac-2x2-c2.aig',
     'spec': 'examples/signed_mac/spec-signed-mac-2x2-c2.json',
     'model': 'simple'},
]


def bank_rows(path):
    rows = []
    for line in Path(path).read_text().splitlines():
        if line.strip():
            r = json.loads(line)
            rows.append({'row': r['row'], 'leaves': r['leaves']})
    return rows


def run_pipeline(case, work):
    extractor = REPO / 'affine-extract'
    if not extractor.exists():
        subprocess.run(['bash', str(REPO / 'scripts' / 'build_affine.sh')], cwd=str(REPO), check=True)
    solver = os.environ.get('CADICAL') or shutil.which('cadical')
    if solver is None:
        raise SystemExit('cadical is required to regenerate the frontier golden pipeline cases')
    out = work / case['name']
    env = dict(os.environ, PYTHONPATH=str(REPO / 'search') + os.pathsep + os.environ.get('PYTHONPATH', ''),
               AFFINITY_ENGINE_CPUS='1')
    cmd = [sys.executable, str(REPO / 'search' / 'run_raw_frontier.py'), str(REPO / case['raw'])]
    if case['spec']:
        cmd += ['--input-spec', str(REPO / case['spec'])]
    else:
        cmd += ['--a-width', str(case['a_width']), '--b-width', str(case['b_width']),
                '--c-width', str(case['c_width']), '--product-bit', str(case['product_bit'])]
    cmd += [solver and '--solver', str(solver), '--affine-extractor', str(extractor),
            '--checker', str(REPO / 'search' / 'screen_rup.py'), '--model', case['model'],
            '--conflicts', '5000000', '--out', str(out)]
    subprocess.run(cmd, check=True, env=env, cwd=str(REPO / 'search'))

    floor = json.loads((out / 'summary.json').read_text())
    spec = InputSpec.from_obj(floor['spec'])
    splice = json.loads((out / 'splice' / 'summary.json').read_text())
    repairs = json.loads((out / 'repairs' / 'summary.json').read_text())
    connected = [g for g in splice['group_records'] if g['status'] == 'exact_RUP']
    repair_groups = [g for g in repairs['group_records'] if g['status'] == 'exact_RUP']
    banks = bank_rows(out / 'affine.jsonl') + bank_rows(out / 'affine-repair.jsonl')
    raw_hex = (REPO / case['raw']).read_bytes().hex()
    return {
        'name': case['name'],
        'raw_hex': raw_hex,
        'spec': spec.obj(),
        'model': floor['model'],
        'swap_operands': floor['swap_operands'],
        'math_sign_rows': floor['math_sign_rows'],
        'splice_group_records': connected,
        'repair_group_records': repair_groups,
        'repair_candidates': repairs['candidates'],
        'banks': banks,
        'weighted': json.loads((out / 'weighted-frontiers.json').read_text()),
        'row_aliases': json.loads((out / 'row-aliases.json').read_text()),
        'augmented_hex': (out / 'augmented.aig').read_bytes().hex(),
        'compressors': json.loads((out / 'compressors.json').read_text()),
    }


def main():
    argv = sys.argv[1:]
    out = None
    keep = None
    i = 0
    while i < len(argv):
        if argv[i] == '--keep-pipelines-from':
            keep = Path(argv[i + 1])
            i += 2
        else:
            out = Path(argv[i])
            i += 1
    if out is None:
        out = REPO / 'tests' / 'schema' / 'golden' / 'frontier.json'
    geometry = []
    # signed 2x2 product, result width 4 (no cross) and width 5 (cross).
    from input_spec import Operand
    s22 = InputSpec(Operand.contiguous(2, True, 0), Operand.contiguous(2, True, 2), None, 4, 0, 0)
    s22w = InputSpec(Operand.contiguous(2, True, 0), Operand.contiguous(2, True, 2), None, 5, 0, 0)
    sc = mac_signed(2, 2, 2, True, True, 0, 0, signed_c=True)
    fix = fixed_unsigned(4, 3, ['a:0=0'], None, 5, 5, 'keep')
    spec_pool = {'u43': legacy_unsigned(4, 3, 0, 0).obj(), 'mac': mac_unsigned(2, 3, 4, 0, 0).obj(),
                 's22': s22.obj(), 's22w': s22w.obj(), 'sc': sc.obj(), 'fix': fix.obj()}
    for model in ('simple', 'radix2', 'radix4', 'radix8'):
        for name, obj in spec_pool.items():
            for swap in (False, True):
                geometry.append(geometry_case(model, swap, (), obj))
    # Booth math-sign-row variant.
    geometry.append(geometry_case('radix8', False, (0, 1), spec_pool['u43']))
    geometry.append(geometry_case('radix4', False, (2,), spec_pool['mac']))

    addend = [addend_case(spec_pool['mac'], 6), addend_case(spec_pool['sc'], 5),
              addend_case(spec_pool['u43'], 7)]

    normalize = [
        normalize_case([[0, 6, 1]], 1),
        normalize_case([[0, 6, 1], [0, 14, 2], [1, 8, 3]], 3),
        normalize_case([[0, 12, 1], [1, 8, 1], [2, 6, 2], [0, 1, 1]], 4),
        normalize_case([[3, 5, 2], [0, 2, 1], [1, 1, 1]], 5),
    ]

    bank = [
        {'row': [[6, 1], [2, -1], [4, -1], [8, 1]], 'leaves': [2, 4]},
        {'row': [[2, 1], [4, 1], [6, -2], [8, -1]], 'leaves': [2, 4]},
        {'row': [[2, 2], [4, 2], [10, -2]], 'leaves': [2, 4, 6]},
        {'row': [[12, 1], [8, 1], [10, 1], [14, -1]], 'leaves': [8, 10]},
    ]
    orient_doc = orient_case(bank)

    work = Path(tempfile.mkdtemp(prefix='ae-frontier-golden-', dir='/tmp'))
    try:
        if keep is not None:
            # Reuse the committed end-to-end pipelines so the deterministic
            # sections can be re-derived without CaDiCaL.
            pipelines = json.loads(Path(keep).read_text())['pipelines']
        else:
            pipelines = [run_pipeline(case, work) for case in PIPELINE_CASES]
    finally:
        shutil.rmtree(work, ignore_errors=True)

    doc = {'geometry': geometry, 'addend': addend, 'normalize': normalize,
           'orient': orient_doc, 'pipelines': pipelines}
    out.write_text(json.dumps(doc, indent=2, sort_keys=True) + '\n')
    print(f'wrote {out}')


if __name__ == '__main__':
    main()
