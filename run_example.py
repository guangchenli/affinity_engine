#!/usr/bin/env python3
"""Prove a selected output of an example from the bundled corpus."""
import argparse
import csv
import hashlib
import os
import sys
from pathlib import Path
from tempfile import mkdtemp

ROOT = Path(__file__).resolve().parent
CORPORA = ('unsigned_mult_partial_out',)


def positive_int(value):
    try:
        number = int(value)
        if number > 0:
            return number
    except ValueError:
        pass
    raise argparse.ArgumentTypeError('must be a positive integer')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('example', nargs='?', help='example name, with or without .aig')
    parser.add_argument('--list', action='store_true', help='list examples and their output mappings')
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--output-index', type=int, help='select a retained AIG port (default: 0)')
    selection.add_argument('--product-bit', type=int, metavar='N',
                           help='select the retained port for this product bit')
    parser.add_argument('--sat-seconds', type=positive_int, default=16,
                        help='wall-clock hang guard in seconds for edges, tail and terminal (default: 16)')
    parser.add_argument('--conflicts', type=int, default=None,
                        help='cap CaDiCaL conflicts per query instead of a time budget (0 = time); '
                             'default: the search default (5000000), pass 0 for the time budget')
    parser.add_argument('--jobs', type=positive_int, default=4, help='parallel jobs (default: 4)')
    parser.add_argument('--model', choices=('auto', 'radix8', 'radix4', 'simple'), default='auto',
                        help='partial product model (default: detect from the AIG)')
    parser.add_argument('--no-cert', action='store_true',
                        help='speed-first: trust the SAT solver; skip LRAT proofs and the Lean certificate/kernel audit')
    args = parser.parse_args()

    cases = {}
    for corpus in CORPORA:
        folder = ROOT / 'examples' / corpus
        if not (folder / 'outputs.csv').is_file():
            continue
        with (folder / 'outputs.csv').open(encoding='utf-8-sig', newline='') as f:
            for row in csv.DictReader(f):
                row['path'] = folder / row['aig']
                cases.setdefault(row['case'], {})[int(row['po_index_0_based'])] = row
    if args.list:
        for name, outputs in sorted(cases.items()):
            ports = ', '.join(f"PO{i} = product[{row['product_bit_0_based']}]"
                              for i, row in sorted(outputs.items()))
            print(f'{name}: {ports}')
        return
    if not args.example:
        parser.error('provide an example name or --list')
    name = args.example.removesuffix('.aig')
    if name not in cases:
        parser.error(f'unknown example {args.example!r}; use --list')
    outputs = cases[name]
    geometries = {(int(row['a_width']), int(row['b_width'])) for row in outputs.values()}
    if len(geometries) != 1:
        parser.error(f'{name} has inconsistent operand widths in the corpus manifest')
    a_width, b_width = geometries.pop()
    if a_width <= 0 or b_width <= 0:
        parser.error(f'{name} has invalid operand widths in the corpus manifest')
    if any(row['signed_a'].strip().lower() != 'false' or
           row['signed_b'].strip().lower() != 'false' for row in outputs.values()):
        parser.error(f'{name} is signed; only unsigned multipliers are supported')
    if args.product_bit is not None and not 0 <= args.product_bit < a_width + b_width:
        parser.error(f'product bit must be in 0..{a_width + b_width - 1} for {name}')
    if args.product_bit is None:
        index = 0 if args.output_index is None else args.output_index
        if index not in outputs:
            parser.error(f'{name} has no PO{index}; use --list')
    else:
        indices = [i for i, row in outputs.items()
                   if int(row['product_bit_0_based']) == args.product_bit]
        if len(indices) != 1:
            parser.error(f'{name} does not have a unique output for bit {args.product_bit}; use --list')
        index = indices[0]
    row = outputs[index]
    aig = row['path']
    if hashlib.sha256(aig.read_bytes()).hexdigest() != row['input_sha256']:
        parser.error(f'{aig} does not match the corpus manifest')
    env = os.environ.copy()
    runner = ROOT / 'search' / 'run_with_lean.py'
    out = Path(mkdtemp(prefix='affinity_engine-search.')) / 'result'
    bit = row['product_bit_0_based']
    print(f'{name}: PO{index} = product[{bit}]', flush=True)
    extra = ['--no-cert'] if args.no_cert else []
    if args.conflicts is not None:
        extra += ['--conflicts', str(args.conflicts)]
    os.execve(sys.executable, [sys.executable, str(runner), str(aig), '--out', str(out),
                              '--a-width', str(a_width), '--b-width', str(b_width),
                              '--output-index', str(index), '--product-bit', bit, '--model', args.model,
                              '--jobs', str(args.jobs), '--solver-seconds', str(args.sat_seconds), *extra], env)


if __name__ == '__main__':
    main()
