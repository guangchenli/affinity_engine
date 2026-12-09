#!/usr/bin/env python3
"""Import signed (two's-complement) multipliers as a verified regression corpus.

The source tree is the RevSCA-2.0 benchmark set: each netlist multiplies two
signed N-bit operands and exposes the full 2N-bit product with output bit j
holding product bit j. Every imported output is checked against an independent
two's-complement simulation before it is recorded.
"""
import argparse
import csv
import hashlib
import json
import random
from pathlib import Path

from aigio import read
from booth_candidates import signed_eval

SELECTION = [
    ('genmul_4x4_signed.aig', 4, 'all'),
    ('bms/signed_multipliers/16bit-BP-AR-BL.aig', 16, 'sample'),
    ('bms/signed_multipliers/16bit-SP-AR-BL.aig', 16, 'sample'),
    ('bms/signed_multipliers/16bit-SP-WT-CL.aig', 16, 'sample'),
    ('bms/signed_multipliers/16bit-BP-CT-BK.aig', 16, 'sample'),
    ('bms/signed_multipliers/32bit-BP-AR-BL.aig', 32, 'sample'),
    ('bms/signed_multipliers/32bit-SP-AR-BL.aig', 32, 'sample'),
]
CSV_FIELDS = ('case', 'aig', 'projection', 'po_index_0_based', 'product_bit_0_based',
              'aiger_output_literal', 'a_width', 'b_width', 'signed_a', 'signed_b',
              'input_sha256')

def output_bits(width, mode):
    """Bits that require signed reasoning: the low N bits of a signed product
    coincide with unsigned, so only bits N..2N-1 exercise signedness."""
    if mode == 'all':
        return list(range(width, 2 * width))
    return sorted({width, 2 * width - 2, 2 * width - 1})

def signed_cases(width, count, seed):
    rng = random.Random(seed)
    lo, hi = -(1 << (width - 1)), (1 << (width - 1)) - 1
    return [(rng.randint(lo, hi), rng.randint(lo, hi)) for _ in range(count)]

def verify(aig, width, count=200):
    n, gates, outputs = read(aig)
    if n != 2 * width:
        raise ValueError(f'{aig}: expected {2 * width} inputs, found {n}')
    cases = signed_cases(width, count, 20261209)
    mask = (1 << len(cases)) - 1
    words = [sum((((a >> i) & 1) << s) for s, (a, _) in enumerate(cases)) for i in range(width)]
    words += [sum((((b >> i) & 1) << s) for s, (_, b) in enumerate(cases)) for i in range(width)]
    values = signed_eval(n, gates, words, mask)
    expected = [sum(((((a * b) % (1 << (2 * width))) >> j) & 1) << s
                    for s, (a, b) in enumerate(cases)) for j in range(len(outputs))]
    observed = [values[lit // 2] ^ (mask if lit & 1 else 0) for lit in outputs]
    if observed != expected:
        raise ValueError(f'{aig}: outputs are not the two\'s-complement N*N product')
    return len(gates), outputs

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--src', type=Path, required=True, help='RevSCA-2.0 aigs directory')
    parser.add_argument('--out', type=Path, required=True, help='new example directory')
    parser.add_argument('--name', default='signed', help='example name prefix')
    args = parser.parse_args()
    src, out = args.src.expanduser().resolve(), args.out.expanduser().resolve()
    if out.exists():
        parser.error('--out must be a new directory')
    out.mkdir(parents=True)
    cases, rows = [], []
    for rel, width, mode in SELECTION:
        source = src / rel
        name = f'{args.name}-{rel.replace("/", "_").removesuffix(".aig")}'
        aig = out / (name + '.aig')
        gates, outputs = verify(source, width)
        aig.write_bytes(source.read_bytes())
        digest = hashlib.sha256(aig.read_bytes()).hexdigest()
        bits = output_bits(width, mode)
        for bit in bits:
            rows.append((name, aig.name, 'signed', bit, bit, outputs[bit], width, width,
                         True, True, digest))
        cases.append(dict(name=name, aig=aig.name, source=rel, input_sha256=digest,
                          and_gates=gates, a_width=width, b_width=width,
                          output_bits=bits, signed_a=True, signed_b=True,
                          stratum='signed'))
    (out / 'manifest.json').write_text(json.dumps(dict(source='revsca-aigs', cases=cases),
                                                  indent=2) + '\n')
    with (out / 'outputs.csv').open('w', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(CSV_FIELDS)
        writer.writerows(rows)
    print(f'Wrote {len(cases)} signed examples ({len(rows)} outputs) to {out}')

if __name__ == '__main__':
    main()
