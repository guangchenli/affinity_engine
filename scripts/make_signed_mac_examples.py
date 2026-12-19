#!/usr/bin/env python3
"""Generate the M4 signed-MAC regression corpus (line D / P9).

A small signed ``A*B + C`` netlist (both A and B signed; the addend sign and the
Booth/simple model are selectable) with a single retained output.  The reference
rows are the production construction under test; the corpus is what the search
and the independent Lean audit consume.  Files are written under
``examples/signed_mac/`` together with a ``manifest.csv``.
"""
import argparse
import csv
from pathlib import Path

from aigio import Builder
from booth_splice import make_rows, reference
from input_spec import apply_fixed_bits, mac_signed, signed_addend_terms

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / 'examples' / 'signed_mac'

CASES = [
    # name, a_width, b_width, c_width, signed_c, model, result_bit, fixed
    ('signed-mac-2x2-c2', 2, 2, 2, True, 'simple', 4, []),
    ('signed-mac-3x2-c2', 3, 2, 2, True, 'simple', 5, []),
    ('signed-mac-2x2-c2-radix4', 2, 2, 2, True, 'radix4', 4, []),
    ('signed-mac-fixed-3x2-c2', 3, 2, 2, True, 'simple', 5, ['a:0=0']),
]


def build(name, a_width, b_width, c_width, signed_c, model, bit, fixed):
    spec = mac_signed(a_width, b_width, c_width, True, True, bit, 0, signed_c=signed_c)
    if fixed:
        spec = apply_fixed_bits(spec, fixed)
    n = spec.pi_indices()[-1] + 1
    builder = Builder(n)
    rows = make_rows(builder, spec, False, (), model)
    terms = signed_addend_terms(spec, spec.result_width)
    outputs = reference(builder, spec, rows, spec.result_width, {}, model, False,
                        extra_terms=terms)
    aig = OUT / f'{name}.aig'
    aig.write_bytes(builder.encode([outputs[bit]]))
    specfile = OUT / f'spec-{name}.json'
    specfile.write_text(spec.canonical_json() + '\n')
    return spec, aig, specfile


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path, default=OUT)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    rows = []
    for case in CASES:
        name, a_width, b_width, c_width, signed_c, model, bit, fixed = case
        spec, aig, specfile = build(*case)
        rows.append({'case': name, 'aig': aig.name, 'input_spec': specfile.name,
                     'a_width': a_width, 'b_width': b_width, 'c_width': c_width,
                     'signed_a': True, 'signed_b': True, 'signed_c': signed_c,
                     'model': model, 'product_bit_0_based': bit, 'po_index_0_based': 0,
                     'fixed': ';'.join(fixed), 'result_width': spec.result_width})
    # An explicit ``\n`` line terminator: the default CSV dialect writes CRLF,
    # which git flags as trailing whitespace on the checked-in manifest
    # (``git diff --check``).  Keep the corpus file LF-clean and regenerable.
    with (a.out / 'manifest.csv').open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    print(f'wrote {len(rows)} cases to {a.out}')


if __name__ == '__main__':
    main()
