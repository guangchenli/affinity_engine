"""Project selected outputs from a full unsigned A×B simple-PP AIG with ABC."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from aigio import read
from booth_candidates import samples, signed_eval
from booth_splice import parity_vector
from input_spec import legacy_unsigned


# `structural` keeps the compressor tree intact (`strash` only). `synthesis` runs
# a full rewrite while preserving the partial-product cut point (it deliberately
# omits ABC's `rewrite -z`, which reassociates partial products and defeats the
# structural compressor peel). `optimized` is the historical aggressive flow.
FLOWS = {'structural': 'strash',
         'synthesis': 'strash; balance; rewrite; refactor; balance',
         'optimized': 'strash; balance; rewrite; refactor; rewrite -z; balance'}
CSV_FIELDS = ('case', 'aig', 'projection', 'po_index_0_based', 'product_bit_0_based',
              'aiger_output_literal', 'a_width', 'b_width', 'signed_a', 'signed_b',
              'input_sha256')


def check_outputs(aig, mapping, points, a_width=32, b_width=32):
    n, gates, outputs = read(aig)
    if n != a_width + b_width or len(outputs) != len(mapping):
        raise ValueError(f'{aig}: expected {a_width + b_width} inputs and {len(mapping)} outputs')
    mask = (1 << len(points)) - 1
    values = signed_eval(n, gates, parity_vector((a_width, b_width), points, n), mask)
    for output, bit in zip(outputs, mapping):
        actual = values[output // 2] ^ (mask if output & 1 else 0)
        expected = sum((((a * b) >> bit) & 1) << i for i, (a, b) in enumerate(points))
        if actual != expected:
            raise ValueError(f'{aig}: output order or unsigned multiplier inputs disagree at bit {bit}')
    return len(gates), outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='full binary AIG with product bits 0 through A width + B width - 1 in order')
    parser.add_argument('--a-width', type=int, default=32, help='width of input operand A (default: 32)')
    parser.add_argument('--b-width', type=int, default=32, help='width of input operand B (default: 32)')
    parser.add_argument('--abc', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True, help='new example directory')
    parser.add_argument('--name', default='simple-area', help='example name prefix')
    parser.add_argument('--flow', choices=FLOWS, default='structural',
                        help='ABC recipe (default: preserve the compressor structure)')
    parser.add_argument('--bits', type=int, metavar='N', nargs='+', required=True)
    args = parser.parse_args()
    if args.a_width <= 0 or args.b_width <= 0:
        parser.error('operand widths must be positive')
    product_width = args.a_width + args.b_width
    if any(not 0 <= bit < product_width for bit in args.bits):
        parser.error(f'--bits must be in 0..{product_width - 1}')
    if not re.fullmatch(r'[A-Za-z0-9_-]+', args.name):
        parser.error('--name may only contain letters, digits, underscores and hyphens')
    source, abc, out = (p.expanduser().resolve() for p in (args.source, args.abc, args.out))
    if out.exists():
        parser.error('--out must be a new directory')
    points = samples(legacy_unsigned(args.a_width, args.b_width, 0, 0), 256, 128394,
                     args.a_width + args.b_width) + [
        (2**args.a_width-1, 2**args.b_width-1)]
    check_outputs(source, range(product_width), points, args.a_width, args.b_width)
    flow = FLOWS[args.flow]
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.simple-examples-', dir=out.parent) as tmp:
        work = Path(tmp)
        (work / 'input.aig').symlink_to(source)
        corpus = work / 'corpus'
        corpus.mkdir()
        cases, rows = [], []
        for bit in sorted(set(args.bits)):
            name = f'{args.name}-p{bit}'
            aig = corpus / (name + '.aig')
            subprocess.run([str(abc), '-c', f'read_aiger input.aig; cone -a -O {bit}; '
                            f'{flow}; write_aiger corpus/{aig.name}'], cwd=work, check=True)
            gates, outputs = check_outputs(aig, [bit], points, args.a_width, args.b_width)
            digest = sha256(aig.read_bytes()).hexdigest()
            cases.append(dict(name=name, aig=aig.name, input_sha256=digest, and_gates=gates,
                              output_bits=[bit], a_width=args.a_width, b_width=args.b_width,
                              signed_a=False, signed_b=False, stratum='simple'))
            rows.append((name, aig.name, f'p{bit}', 0, bit, outputs[0], args.a_width,
                         args.b_width, False, False, digest))
        manifest = dict(source=source.name, source_sha256=sha256(source.read_bytes()).hexdigest(),
                        flow=flow, cases=cases)
        (corpus / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        with (corpus / 'outputs.csv').open('w', newline='') as f:
            writer = csv.writer(f, lineterminator='\n')
            writer.writerow(CSV_FIELDS)
            writer.writerows(rows)
        corpus.rename(out)
    print(f'Wrote {len(cases)} projected examples to {out}')


if __name__ == '__main__':
    main()
