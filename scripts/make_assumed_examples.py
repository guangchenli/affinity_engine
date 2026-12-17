#!/usr/bin/env python3
"""Generate the scenario-B ``examples/assumed_bits/`` corpus.

Each case is a simple multiplier whose retained output implements the product
bit only under an external assumption ``good`` (a fixed free primary input), so
the conditional ``good -> C(i) = bit_k(A(i)*B(i))`` theorem applies.  A
``manifest.csv`` lists the cases; the regression catalog entries (with the
``assume`` column) are owned by line D, so no ``outputs.csv`` is written and the
existing corpora walker does not pick these up.
"""
from pathlib import Path

from aigio import Builder
from booth_splice import make_rows, reference
from input_spec import legacy_unsigned, pi_literal

HERE = Path(__file__).resolve().parents[1]
OUT = HERE / 'examples' / 'assumed_bits'


def _product(a_width, b_width, bit):
    spec = legacy_unsigned(a_width, b_width, bit, 0)
    n = a_width + b_width
    b = Builder(n)
    rows = make_rows(b, spec, False, (), 'simple')
    return spec, n, b, reference(b, spec, rows, n, {}, 'simple')


def single_bit(folder, a_width, b_width, bit, operand, free_bit):
    """``raw = product_bit ⊕ (operand:free_bit)``."""
    spec, n, builder, outputs = _product(a_width, b_width, bit)
    free_index = {'a': 0, 'b': a_width}[operand] + free_bit
    poison = builder.lxor(outputs[bit], pi_literal(free_index))
    path = folder / f'assumed-simple-{a_width}x{b_width}-{operand}{free_bit}.aig'
    path.write_bytes(builder.encode([poison]))
    return path, f'{operand}:{free_bit}=0'


def two_bit(folder, a_width, b_width, bit):
    """``raw = product_bit ⊕ (a:0 ⊕ ¬b:0)``: needs two assumptions."""
    spec, n, builder, outputs = _product(a_width, b_width, bit)
    poison = builder.lxor(pi_literal(0), pi_literal(a_width) ^ 1)
    path = folder / f'assumed-simple-{a_width}x{b_width}-a0-b0.aig'
    path.write_bytes(builder.encode([builder.lxor(outputs[bit], poison)]))
    return path, 'a:0=0;b:0=1'


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []

    def add(name, path, a_width, b_width, bit, assume, model='simple'):
        rows.append(dict(case=name, aig=path.name, a_width=a_width, b_width=b_width,
                         c_width=0, product_bit_0_based=bit, po_index_0_based=0,
                         signed_a='False', signed_b='False', model=model, assume=assume,
                         expected='pass'))

    for operand, free_bit in (('a', 0), ('b', 0)):
        path, assume = single_bit(OUT, 4, 3, 5, operand, free_bit)
        add(f'assumed-simple-4x3-{operand}{free_bit}', path, 4, 3, 5, assume)
    path, assume = two_bit(OUT, 4, 3, 5)
    add('assumed-simple-4x3-a0-b0', path, 4, 3, 5, assume)
    for a_width, b_width, bit in ((8, 8, 15),):
        path, assume = single_bit(OUT, a_width, b_width, bit, 'a', 0)
        add(f'assumed-simple-{a_width}x{b_width}-a0', path, a_width, b_width, bit, assume)

    header = ('case,aig,a_width,b_width,c_width,product_bit_0_based,po_index_0_based,'
              'signed_a,signed_b,model,assume,expected')
    lines = [header]
    for row in rows:
        lines.append(','.join(str(row[key]) for key in header.split(',')))
    (OUT / 'manifest.csv').write_text('\n'.join(lines) + '\n')
    print(f'wrote {len(rows)} cases to {OUT}')


if __name__ == '__main__':
    main()
