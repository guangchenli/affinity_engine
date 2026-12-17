#!/usr/bin/env python3
"""Generate the multi-output word corpus under ``examples/word/`` (M3 line C).

Each case is a small combinational netlist whose retained result bits are
exposed as several AIG outputs.  Three variants are produced from one
synthesis:

  full     every result bit, output index equal to the bit position;
  order    every result bit, but the output list is permuted so the PO order is
           decoupled from the bit position (an out-of-order ``po_map``);
  partial  the top result bit is dropped, so only a per-bit conjunction (never
           a whole-word equality) can be declared.

A ``<case>.spec.json`` canonical ``WordSpec`` is written beside each netlist and
summarised in ``cases.json``.  Every netlist is checked against an integer
oracle.

Usage:  python3 scripts/make_word_examples.py [--out examples/word]
"""
import argparse
import csv
import hashlib
import json
import random
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / 'search'))
from aigio import Builder, read  # noqa: E402
from input_spec import legacy_unsigned, mac_unsigned  # noqa: E402
from word_spec import POEntry, WordSpec  # noqa: E402

# (case, a_width, b_width, c_width) -- c_width 0 means a plain multiplier.
CONFIGS = [
    ('word-u-2x3', 2, 3, 0),
    ('word-u-2x2-c3', 2, 2, 3),   # C narrower than A*B
    ('word-u-2x2-c4', 2, 2, 4),   # C as wide as A*B
    ('word-u-2x2-c5', 2, 2, 5),   # C wider than A*B (result width grows)
]


def result_width(na, nb, nc):
    return (max(na + nb, nc) + 1) if nc else na + nb


def base_spec(na, nb, nc):
    return mac_unsigned(na, nb, nc, 0, 0) if nc else legacy_unsigned(na, nb, 0, 0)


def verilog(na, nb, nc, w):
    if nc:
        return (f"module word(input [{na-1}:0] A, input [{nb-1}:0] B, "
                f"input [{nc-1}:0] C, output [{w-1}:0] R);\n"
                f"  assign R = A*B + C;\nendmodule\n")
    return (f"module word(input [{na-1}:0] A, input [{nb-1}:0] B, "
            f"output [{w-1}:0] R);\n  assign R = A*B;\nendmodule\n")


def synthesize(verilog_path, aig_path):
    subprocess.run(['yosys', '-q', '-p',
                    f'read_verilog {verilog_path}; synth -flatten -noabc; aigmap; '
                    f'write_aiger {aig_path}'], check=True)


def oracle_check(n, gates, outputs, po_map, na, nb, nc, w, vectors=4096, seed=0x5EED):
    rng = random.Random(seed)
    for _ in range(vectors):
        a = rng.getrandbits(na)
        b = rng.getrandbits(nb)
        c = rng.getrandbits(nc) if nc else 0
        words = []
        for value, width in ((a, na), (b, nb), (c, nc) if nc else (0, 0)):
            words.extend((value >> k) & 1 for k in range(width))
        live = [0] + words

        def value(lit):
            return live[lit // 2] ^ (lit & 1)

        for x, y in gates:
            live.append(value(x) & value(y))
        total = (a * b + c) % (1 << w)
        for output_index, result_bit in po_map:
            if value(outputs[output_index]) != ((total >> result_bit) & 1):
                raise ValueError(f'oracle mismatch for output {output_index} = bit {result_bit}')


def encode_outputs(n, gates, outputs):
    b = Builder(n)
    b.gates = gates[:]
    return b.encode(outputs)


def write_variant(out, name, n, gates, outputs, base, po_map, na, nb, nc, w):
    # po_map is listed in output-index order; new output i holds the literal of
    # the result bit it maps to, so the PO order is decoupled from bit position.
    assert [i for i, _ in po_map] == list(range(len(po_map)))
    subset = [outputs[b] for _, b in po_map]
    aig = out / f'{name}.aig'
    aig.write_bytes(encode_outputs(n, gates, subset))
    oracle_check(n, gates, subset, [(i, b) for i, (_, b) in enumerate(po_map)],
                 na, nb, nc, w)
    spec = WordSpec(base, tuple(POEntry(i, b) for i, b in po_map))
    spec.validate()
    (out / f'{name}.spec.json').write_text(spec.canonical_json() + '\n')
    return {'name': name, 'aig': aig.name, 'spec': f'{name}.spec.json',
            'claim': spec.claim(), 'full_word': spec.is_full_word(),
            'result_width': spec.base.result_width,
            'po_map': [{'output_index': e.output_index, 'result_bit': e.result_bit}
                       for e in spec.po_map],
            'input_sha256': hashlib.sha256(aig.read_bytes()).hexdigest()}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out', type=Path, default=REPO / 'examples' / 'word')
    a = ap.parse_args()
    out = a.out
    out.mkdir(parents=True, exist_ok=True)
    cases = []
    for name, na, nb, nc in CONFIGS:
        w = result_width(na, nb, nc)
        v = out / f'{name}.v'
        src = out / f'{name}-full.aig'
        v.write_text(verilog(na, nb, nc, w))
        synthesize(v, src)
        n, gates, outputs = read(src)
        if n != na + nb + nc or len(outputs) != w:
            raise ValueError(f'{src}: header disagrees with ({na},{nb},{nc},{w})')
        base = base_spec(na, nb, nc)
        identity = [(i, i) for i in range(w)]
        perm = list(range(w))
        perm[0], perm[-1] = perm[-1], perm[0]           # swap the endpoints
        ordered = [(i, perm[i]) for i in range(w)]
        partial = [(i, i) for i in range(w - 1)]        # drop the top result bit
        cases.append(write_variant(out, f'{name}-full', n, gates, outputs, base, identity, na, nb, nc, w))
        cases.append(write_variant(out, f'{name}-order', n, gates, outputs, base, ordered, na, nb, nc, w))
        cases.append(write_variant(out, f'{name}-partial', n, gates, outputs, base, partial, na, nb, nc, w))
        print(f'{name}: na={na} nb={nb} nc={nc} w={w} gates={len(gates)} variants=3')
    (out / 'cases.json').write_text(json.dumps(
        {'version': 1, 'note': 'generated by scripts/make_word_examples.py', 'cases': cases},
        indent=2) + '\n')
    print(f'wrote {out / "cases.json"} ({len(cases)} cases)')


if __name__ == '__main__':
    main()
