#!/usr/bin/env python3
"""Generate the small unsigned MAC cases in the shared examples/mac/ corpus.

Each case is the combinational netlist ``R = A*B + C`` synthesized with Yosys
into binary AIGER (LSB-first, ports ``A | B | C -> R``). Result width is the
no-overflow width ``max(na+nb, nc) + 1``. The generator merges one row per
retained result bit into ``outputs.csv`` (keeping rows from other MAC sources)
and checks every netlist against an integer oracle.

Usage:  python3 scripts/make_mac_examples.py [--out examples/mac]
"""
import argparse
import csv
import hashlib
import random
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / 'search'))
from aigio import read  # noqa: E402

# (case, a_width, b_width, c_width)
CONFIGS = [
    ('mac-u-2x3-c4', 2, 3, 4),
    ('mac-u-4x3-c6', 4, 3, 6),
    ('mac-u-4x4-c2', 4, 4, 2),
    ('mac-u-4x4-c8', 4, 4, 8),
    ('mac-u-4x4-c10', 4, 4, 10),
    ('mac-u-8x8-c16', 8, 8, 16),
]


def result_width(na, nb, nc):
    return max(na + nb, nc) + 1


def verilog(na, nb, nc, w):
    return (f"module mac(input [{na-1}:0] A, input [{nb-1}:0] B, "
            f"input [{nc-1}:0] C, output [{w-1}:0] R);\n"
            f"  assign R = A*B + C;\nendmodule\n")


def synthesize(verilog_path, aig_path):
    subprocess.run(['yosys', '-q', '-p',
                    f'read_verilog {verilog_path}; synth -flatten -noabc; aigmap; '
                    f'write_aiger -symbols {aig_path}'], check=True)


def oracle_check(aig_path, na, nb, nc, w, vectors=4096, seed=0x5EED):
    n, gates, outputs = read(aig_path)
    if n != na + nb + nc or len(outputs) != w:
        raise ValueError(f'{aig_path}: header disagrees with ({na},{nb},{nc},{w})')
    rng = random.Random(seed)
    for _ in range(vectors):
        a, b, c = rng.getrandbits(na), rng.getrandbits(nb), rng.getrandbits(nc)
        words = []
        for value, width in ((a, na), (b, nb), (c, nc)):
            words.extend((value >> k) & 1 for k in range(width))
        live = [0] + words

        def value(lit):
            return live[lit // 2] ^ (lit & 1)

        for x, y in gates:
            live.append(value(x) & value(y))
        got = sum(value(outputs[k]) << k for k in range(w))
        if got != (a * b + c) % (1 << w):
            raise ValueError(f'{aig_path}: oracle mismatch on {(a, b, c)}')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out', type=Path, default=REPO / 'examples' / 'mac')
    a = ap.parse_args()
    out = a.out
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, na, nb, nc in CONFIGS:
        w = result_width(na, nb, nc)
        v = out / f'{name}.v'
        aig = out / f'{name}.aig'
        v.write_text(verilog(na, nb, nc, w))
        synthesize(v, aig)
        oracle_check(aig, na, nb, nc, w)
        n, _, outputs = read(aig)
        sha = hashlib.sha256(aig.read_bytes()).hexdigest()
        for bit in range(w):
            rows.append({
                'case': name, 'aig': aig.name, 'projection': 'full',
                'po_index_0_based': bit, 'product_bit_0_based': bit,
                'aiger_output_literal': outputs[bit], 'a_width': na, 'b_width': nb,
                'c_width': nc, 'signed_a': 'False', 'signed_b': 'False',
                'signed_c': 'False', 'input_sha256': sha,
            })
        print(f'{name}: na={na} nb={nb} nc={nc} w={w} gates={len(read(aig)[1])}')
    fields = ['case', 'aig', 'projection', 'po_index_0_based', 'product_bit_0_based',
              'aiger_output_literal', 'a_width', 'b_width', 'c_width',
              'signed_a', 'signed_b', 'signed_c', 'input_sha256']
    # Merge into the shared corpus: keep rows from other MAC sources, replace
    # only this generator's own case rows.
    manifest = out / 'outputs.csv'
    kept = []
    if manifest.is_file():
        with manifest.open() as f:
            kept = [r for r in csv.DictReader(f) if r['case'] not in {c[0] for c in CONFIGS}]
    with manifest.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in kept:
            w.writerow({k: r.get(k, '') for k in fields})
        w.writerows(rows)
    print(f'wrote {manifest} ({len(kept)} kept + {len(rows)} generated rows)')


if __name__ == '__main__':
    main()
