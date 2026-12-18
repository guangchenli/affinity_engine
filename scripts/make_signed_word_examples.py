#!/usr/bin/env python3
"""Generate the signed whole-word corpus under ``examples/word/``.

Each case is a small combinational signed multiplier (optionally with a signed
addend) whose retained result bits are exposed as several AIG outputs, together
with a canonical ``WordSpec``.  The corpus is consumed by the signed whole-word
aggregation (``run_word --aggregate``): the per-bit searches and the aggregate
theorem are independently audited, so the corpus only has to be a netlist the
pipeline can close.

The netlist is built by the reference construction (``booth_splice``) so the
result bits line up exactly with the ``InputSpec`` semantics; the *value* of
every output is nevertheless checked against an independent integer oracle over
**all** primary-input assignments using ``input_spec.result_value`` (the
two's-complement interpretation), never the search/reference machinery under
test.

Usage:  python3 scripts/make_signed_word_examples.py [--out examples/word]
"""
import argparse
import hashlib
import json
import sys
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / 'search'))
from aigio import Builder, read  # noqa: E402
from booth_splice import make_rows, reference  # noqa: E402
from input_spec import (fixed_signed, mac_signed, result_value, signed_addend_terms,  # noqa: E402
                        signed_mult)
from word_spec import POEntry, WordSpec  # noqa: E402

# (case, a_width, b_width, c_width, signed_a, signed_b, signed_c, fixed)
# NB: keep a_width <= b_width.  For a_width > b_width the signed ``simple``
# row shifts (data 0..na-1, corr_recoder at na, corr_data at nb < na, cross at
# na+nb) are non-monotone, and ``prepare_lean.py`` currently reconstructs the
# rows above the selected bit by appending ``range(len(row-aliases), len(rows))``
# -- which duplicates the last row when a *middle* row is skipped (the
# corr_recoder row for result bits in [nb, na)).  That is a line-A emitter gap,
# not a word-aggregation one; the corpus stays inside the monotone regime.
# ``fixed`` ties operand bits to constants (scenario A); the tied primary inputs
# stay in the AIG but the spec reads them as constants.
CONFIGS = [
    ('word-s-2x2', 2, 2, 0, True, True, False, ()),
    ('word-s-2x3', 2, 3, 0, True, True, False, ()),
    ('word-s-2x2-c2', 2, 2, 2, True, True, True, ()),
    ('word-s-2x3-c2', 2, 3, 2, True, True, False, ()),
    ('word-s-fixed-2x3', 2, 3, 0, True, True, False, ('a:1=0',)),
    ('word-s-fixed-c5', 3, 3, 5, True, True, False, ('a:1=0',)),
]


def base_spec(na, nb, nc, sa, sb, sc, fixed=()):
    if fixed:
        return fixed_signed(na, nb, fixed, sa, sb, c_width=(nc or None), signed_c=sc,
                            result_bit=(max(na + nb, nc) + 1 if nc else na + nb) - 1,
                            layout='keep')
    if nc:
        return mac_signed(na, nb, nc, sa, sb, 0, 0, signed_c=sc)
    return signed_mult(na, nb, sa, sb, 0, 0)


def build(n, spec, model='simple'):
    b = Builder(n)
    rows = make_rows(b, spec, False, (), model)
    extra = signed_addend_terms(spec, spec.result_width) if spec.c is not None else ()
    outputs = reference(b, spec, rows, spec.result_width, {}, model, False, extra_terms=extra)
    return b.gates, outputs


def oracle_check(n, gates, outputs, spec):
    """Every output equals the InputSpec result bit over all 2^n assignments."""
    indices = list(range(n))
    for bits in product((0, 1), repeat=n):
        assignment = dict(zip(indices, bits))
        live = [False] + [b == 1 for b in bits]

        def value(lit):
            return live[lit // 2] ^ bool(lit & 1)

        for x, y in gates:
            live.append(value(x) and value(y))
        for output_index, result_bit in enumerate(range(spec.result_width)):
            want = (result_value(spec, assignment) >> result_bit) & 1
            if int(value(outputs[output_index])) != want:
                raise ValueError(f'oracle mismatch at output {output_index} '
                                 f'= bit {result_bit} for assignment {bits}')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out', type=Path, default=REPO / 'examples' / 'word')
    a = ap.parse_args()
    out = a.out
    out.mkdir(parents=True, exist_ok=True)
    cases = []
    for name, na, nb, nc, sa, sb, sc, fixed in CONFIGS:
        spec = base_spec(na, nb, nc, sa, sb, sc, fixed)
        n = na + nb + (nc or 0)
        if n > 14:
            raise ValueError('the exhaustive oracle check needs a small input count')
        gates, outputs = build(n, spec)
        if len(outputs) != spec.result_width:
            raise ValueError(f'{name}: reference produced {len(outputs)} outputs, '
                             f'expected {spec.result_width}')
        aig = out / f'{name}-full.aig'
        b = Builder(n)
        b.gates = gates
        aig.write_bytes(b.encode(outputs))
        oracle_check(n, gates, outputs, spec)
        ws = WordSpec(spec, tuple(POEntry(i, i) for i in range(spec.result_width)))
        ws.validate()
        (out / f'{name}-full.spec.json').write_text(ws.canonical_json() + '\n')
        partial = tuple(POEntry(i, i) for i in range(spec.result_width - 1))
        ws_partial = WordSpec(spec, partial)
        ws_partial.validate()
        (out / f'{name}-partial.spec.json').write_text(ws_partial.canonical_json() + '\n')
        cases.append({'name': f'{name}-full', 'aig': aig.name,
                      'spec': f'{name}-full.spec.json', 'claim': ws.claim(),
                      'full_word': ws.is_full_word(), 'result_width': spec.result_width,
                      'signed': [sa, sb, sc], 'c_width': nc, 'fixed': list(fixed),
                      'input_sha256': hashlib.sha256(aig.read_bytes()).hexdigest()})
        cases.append({'name': f'{name}-partial', 'aig': aig.name,
                      'spec': f'{name}-partial.spec.json', 'claim': ws_partial.claim(),
                      'full_word': ws_partial.is_full_word(),
                      'result_width': spec.result_width, 'signed': [sa, sb, sc], 'c_width': nc,
                      'input_sha256': hashlib.sha256(aig.read_bytes()).hexdigest()})
        print(f'{name}: na={na} nb={nb} nc={nc} signed={sa,sb,sc} '
              f'W={spec.result_width} gates={len(gates)}')
    (out / 'signed-cases.json').write_text(json.dumps(
        {'version': 1, 'note': 'generated by scripts/make_signed_word_examples.py',
         'cases': cases}, indent=2) + '\n')
    print(f'wrote {out / "signed-cases.json"} ({len(cases)} cases)')


if __name__ == '__main__':
    main()
