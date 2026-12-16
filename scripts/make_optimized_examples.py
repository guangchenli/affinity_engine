#!/usr/bin/env python3
"""Rewrite fixed-bit example AIGs with a synthesis-friendly ABC flow.

The raw ``examples/fixed_bits/`` cases are built directly by the project's
reference constructor, so they retain the partial-product structure the search
relies on. This script applies a real ABC rewrite flow to them to produce
*synthesized* fixtures whose partial products are reassociated, stressing the
compressor recovery. It preserves the primary inputs and outputs, so the
canonical ``InputSpec`` next to the raw AIG still applies.

Run with ``PYTHONPATH=search``::

    PYTHONPATH=search python3 scripts/make_optimized_examples.py \
        examples/fixed_bits examples/fixed_bits/optimized \
        --abc "$ABC" --tag multi-ab-16x16 a0fixed-16x16
"""
import argparse
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

from aigio import read

DEFAULT_FLOW = 'strash; balance; rewrite; refactor; balance'


def optimize(src, dst, abc, flow):
    subprocess.run([str(abc), '-c',
                    f'read_aiger {src}; {flow}; write_aiger {dst}'], check=True)
    sn, _, so = read(src)
    dn, _, do = read(dst)
    if sn != dn or len(so) != len(do):
        raise ValueError(f'{src}: the ABC flow changed the interface')
    return len(read(dst)[1])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--abc', type=Path, required=True)
    p.add_argument('--flow', default=DEFAULT_FLOW)
    p.add_argument('--tag', nargs='+', required=True)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    manifest = []
    for tag in a.tag:
        srcs = sorted(a.source.glob(f'and-*-{tag}.aig'))
        if len(srcs) != 1:
            raise ValueError(f'{tag}: expected one source AIG, found {len(srcs)}')
        src = srcs[0]
        opt = a.out / f'{src.stem}-opt.aig'
        gates = optimize(src, opt, a.abc, a.flow)
        out_spec = a.out / f'spec-{tag}-opt.json'
        shutil.copyfile(a.source / f'spec-{tag}.json', out_spec)
        manifest.append(dict(tag=tag, aig=opt.name, spec=out_spec.name, source=src.name,
                             source_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
                             optimized_sha256=hashlib.sha256(opt.read_bytes()).hexdigest(),
                             flow=a.flow, and_gates=gates))
        print(f'{opt.name}: {gates} ANDs')
    (a.out / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')


if __name__ == '__main__':
    main()
