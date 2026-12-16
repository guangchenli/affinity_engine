#!/usr/bin/env python3
"""Build scenario-A fixed-bit example netlists (unsigned, compact PI layout).

Every case is an unsigned ``A*B`` (or ``A*B + C`` MAC) whose operand bits are tied
to constants already effective in the circuit: the tied primary inputs are removed
and the remaining free inputs are renumbered LSB-first over A|B|C. The result bits
are the AIG outputs; the matching canonical InputSpec is written next to the AIG.

``model`` selects the reference structure (``simple``, ``radix4``, ``radix8``).
Only the ``simple`` model has a fixed-aware Lean certificate; the Booth/MAC cases
are search-level (``--no-cert``) and currently exercise the reference construction,
sampling and frontier search for those models.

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

# tag, a_width, b_width, c_width, fixed bits, result bit, model
CASES = [
    # Plain simple-model cases (certifiable end to end).
    ('a0fixed', 4, 3, 0, ['a:0=0'], 5, 'simple'),
    ('a3set', 4, 3, 0, ['a:3=1'], 5, 'simple'),
    ('b0-a3', 4, 3, 0, ['b:0=0', 'a:3=1'], 6, 'simple'),
    ('a-const', 4, 3, 0, ['a:0=0', 'a:1=1', 'a:2=0', 'a:3=1'], 5, 'simple'),
    ('a0fixed-8x8', 8, 8, 0, ['a:0=0'], 15, 'simple'),
    ('a7set-8x8', 8, 8, 0, ['a:7=1'], 15, 'simple'),
    ('a0fixed-16x16', 16, 16, 0, ['a:0=0'], 31, 'simple'),
    ('b0-a15-16x16', 16, 16, 0, ['b:0=0', 'a:15=1'], 31, 'simple'),
    ('a0fixed-32x32', 32, 32, 0, ['a:0=0'], 63, 'simple'),
    ('a31set-32x32', 32, 32, 0, ['a:31=1'], 63, 'simple'),
    # Several fixed bits at once, across operands (and C for MAC).
    ('multi-low-8x8', 8, 8, 0, ['a:0=0', 'b:0=0'], 15, 'simple'),
    ('multi-ab-8x8', 8, 8, 0, ['a:0=0', 'a:7=1', 'b:3=0', 'b:4=1'], 15, 'simple'),
    ('multi-ab-16x16', 16, 16, 0, ['a:0=0', 'a:15=1', 'b:0=0', 'b:15=1'], 31, 'simple'),
    ('multi-ab-32x32', 32, 32, 0, ['a:0=0', 'a:31=1', 'b:0=0', 'b:31=1'], 63, 'simple'),
    # Constant retained output: the whole A operand tied to 0 (product 0), and a
    # product bit tied to 1 by a:0=1, b:0=1; both emit constant output literals.
    ('a-zero', 4, 3, 0, ['a:0=0', 'a:1=0', 'a:2=0', 'a:3=0'], 0, 'simple'),
    ('const-one', 4, 3, 0, ['a:0=1', 'b:0=1'], 0, 'simple'),
    # Booth models (search-level fixed bits).
    ('radix4-a0-8x8', 8, 8, 0, ['a:0=0'], 15, 'radix4'),
    ('radix8-a0-8x8', 8, 8, 0, ['a:0=0'], 15, 'radix8'),
    ('radix8-a0-16x16', 16, 16, 0, ['a:0=0'], 31, 'radix8'),
    ('radix8-msb-16x16', 16, 16, 0, ['a:15=1'], 31, 'radix8'),
    # MAC (A*B + C) with a fixed A/B bit (search-level).
    ('mac-radix8-a0-8x8-c8', 8, 8, 8, ['a:0=0'], 15, 'radix8'),
    ('mac-simple-a0-16x16-c16', 16, 16, 16, ['a:0=0'], 31, 'simple'),
    ('mac-multi-c8', 8, 8, 8, ['a:0=0', 'b:0=0', 'c:0=1'], 15, 'radix8'),
]


def result_bits(builder, spec, model):
    """The retained result bits as AIG literals (adds C for a MAC)."""
    rows = make_rows(builder, spec, False, (), model)
    pref = reference(builder, spec, rows, spec.result_width, {}, model)
    if spec.c is None:
        return pref
    carry = 0
    out = []
    for k in range(spec.result_width):
        ck = spec.c.pu_literal(k) if k < spec.c.width else 0
        s, carry = builder.full_adder(pref[k] if k < len(pref) else 0, ck, carry)
        out.append(s)
    return out


def build(out, tag, a_width, b_width, c_width, fixed, result_bit, model):
    spec = fixed_unsigned(a_width, b_width, fixed, c_width=c_width or None,
                          result_bit=result_bit, output_index=result_bit, layout='compact')
    n = len(spec.pi_indices())
    builder = Builder(n)
    bits = result_bits(builder, spec, model)
    name = f'and-{a_width}x{b_width}-{tag}'
    aig = out / (name + '.aig')
    aig.write_bytes(builder.encode(bits))
    specfile = out / f'spec-{tag}.json'
    specfile.write_text(spec.canonical_json() + '\n')
    return dict(tag=tag, aig=aig.name, spec=specfile.name, a_width=a_width,
                b_width=b_width, c_width=c_width, fixed=fixed, model=model,
                product_bit=result_bit, result_width=spec.result_width, inputs=n,
                spec_sha256=spec.spec_sha256(),
                input_sha256=hashlib.sha256(aig.read_bytes()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    manifest = [build(out, *case) for case in CASES]
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    for row in manifest:
        kind = f'A*B+C c={row["c_width"]}' if row['c_width'] else 'A*B'
        print(f"{row['aig']}: {kind} PO{row['product_bit']} model={row['model']} "
              f"fixed={row['fixed']} n={row['inputs']}")


if __name__ == '__main__':
    main()
