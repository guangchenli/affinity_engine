#!/usr/bin/env python3
"""Build scenario-A fixed-bit example netlists (unsigned simple model, compact PIs).

Each case is an unsigned ``A*B`` whose operand bits are tied to constants that are
already effective in the circuit: the tied primary inputs are removed and the
remaining free inputs are renumbered LSB-first over A|B. The product bits are the
AIG outputs; the matching canonical InputSpec is written next to the AIG.

Run with ``PYTHONPATH=search``::

    PYTHONPATH=search python3 scripts/make_fixed_examples.py examples/fixed_bits
"""
import argparse
import hashlib
import json
from pathlib import Path

from aigio import Builder
from booth_splice import make_rows, reference
from input_spec import fixed_unsigned

CASES = [
    # tag, a_width, b_width, fixed bits, product bit
    ('a0fixed', 4, 3, ['a:0=0'], 5),
    ('a3set', 4, 3, ['a:3=1'], 5),
    ('b0-a3', 4, 3, ['b:0=0', 'a:3=1'], 6),
    ('a-const', 4, 3, ['a:0=0', 'a:1=1', 'a:2=0', 'a:3=1'], 5),
    # Larger / higher-bit cases (slow tier): wider operands and the top retained bit.
    ('a0fixed-8x8', 8, 8, ['a:0=0'], 15),
    ('a7set-8x8', 8, 8, ['a:7=1'], 15),
    ('a0fixed-16x16', 16, 16, ['a:0=0'], 31),
    ('b0-a15-16x16', 16, 16, ['b:0=0', 'a:15=1'], 31),
]


def build(out, tag, a_width, b_width, fixed, result_bit):
    spec = fixed_unsigned(a_width, b_width, fixed, result_bit=result_bit,
                          output_index=result_bit, layout='compact')
    n = len(spec.pi_indices())
    builder = Builder(n)
    rows = make_rows(builder, spec, False, (), 'simple')
    bits = reference(builder, spec, rows, spec.result_width, {}, 'simple')
    aig = out / f'and-{a_width}x{b_width}-{tag}.aig'
    aig.write_bytes(builder.encode(bits))
    specfile = out / f'spec-{tag}.json'
    specfile.write_text(spec.canonical_json() + '\n')
    return dict(tag=tag, aig=aig.name, spec=specfile.name, a_width=a_width,
                b_width=b_width, fixed=fixed, product_bit=result_bit,
                result_width=spec.result_width, inputs=n,
                spec_sha256=spec.spec_sha256(),
                input_sha256=hashlib.sha256(aig.read_bytes()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    manifest = [build(out, tag, a, b, fixed, bit) for tag, a, b, fixed, bit in CASES]
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    for row in manifest:
        print(f"{row['aig']}: PO{row['product_bit']} = product[{row['product_bit']}] "
              f"fixed={row['fixed']} n={row['inputs']}")


if __name__ == '__main__':
    main()
