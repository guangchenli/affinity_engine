#!/usr/bin/env python3
"""Prove a selected output of an example from the bundled corpus."""
import argparse
import csv
import hashlib
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CORPORA = ('unsigned_mult_partial_out', 'simple_pp')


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
    selection.add_argument('--product-bit', type=int, choices=range(64), metavar='0..63',
                           help='select the retained port for this product bit')
    parser.add_argument('--sat-seconds', type=positive_int, default=16,
                        help='SAT time limit in seconds for edges, tail and terminal (default: 16)')
    parser.add_argument('--jobs', type=positive_int, default=4, help='parallel jobs (default: 4)')
    parser.add_argument('--model', choices=('auto', 'radix8', 'radix4', 'simple'), default='auto',
                        help='partial product model (default: detect from the AIG)')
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
    env.update(SAT_SECONDS=str(args.sat_seconds), JOBS=str(args.jobs))
    script = ROOT / 'prove_p63.sh'
    bit = row['product_bit_0_based']
    print(f'{name}: PO{index} = product[{bit}]', flush=True)
    os.execve(script, [str(script), str(aig), '--output-index', str(index), '--product-bit', bit,
                      '--model', args.model], env)


if __name__ == '__main__':
    main()
