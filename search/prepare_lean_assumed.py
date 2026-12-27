#!/usr/bin/env python3
"""Independent wrapper: assemble the scenario-B conditional theorem.

This composes, without touching ``prepare_lean.py`` internals:

1. the cofactor's unconditional ``End2End.mult`` (via ``prepare_lean.py``);
2. the one transfer query ``good ∧ (origPO ⊕ cofPO)`` (``transfer_check.py``),
   discharged with the ordinary carry-edge screen;
3. the Lean ``cofactorTransfer`` and ``multAssuming`` modules.

The whole condition is handled once, at the transfer boundary; nothing is
threaded into the unconditional cofactor proof.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

from assumed_spec import load_assumed_spec, forced_pi_values
from input_spec import apply_fixed_bits
import transfer_check
from emit_screened_lrat import check_artifact, leaf_name
from emit_cofactor_transfer import emit_transfer, emit_top
import module_prefix as mp

HERE = Path(__file__).resolve().parent


def invoke(name, *arguments):
    subprocess.run([sys.executable, str(HERE / name), *map(str, arguments)], check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('raw', type=Path, help='the original (free) AIG')
    p.add_argument('cofactor', type=Path, help='the cofactor AIG')
    p.add_argument('evidence', type=Path, help='the cofactor search directory')
    p.add_argument('out', type=Path, help='the proof-source directory')
    p.add_argument('--assumption', type=Path, required=True, help='canonical AssumedSpec JSON')
    p.add_argument('--solver', type=Path, required=True)
    p.add_argument('--checker', type=Path, required=True)
    p.add_argument('--output-index', type=int, default=0)
    p.add_argument('--conflicts', type=int, default=5000000)
    mp.add_argument(p)
    a = p.parse_args()
    P = mp.validated(p, a.module_prefix)
    raw, cofactor, out = a.raw.resolve(), a.cofactor.resolve(), a.out.resolve()
    assumed = load_assumed_spec(a.assumption)
    order = a.output_index
    values = forced_pi_values(assumed.base, assumed.picks)
    prefix_args = ['--module-prefix', P] if P else []

    # 1. Unconditional certificate for the cofactor graph (untouched pipeline).
    invoke('prepare_lean.py', cofactor, a.evidence, out, '--solver', a.solver.resolve(),
           *prefix_args)

    # 2. One transfer query good ∧ (origPO ⊕ cofPO), on the generated cofactor graph.
    orig_hex = out / 'assumed-original.hex'
    orig_hex.write_text(raw.read_bytes().hex())
    transfer_dir = out / 'transfer'
    receipt = transfer_check.transfer(raw, cofactor, order, values, transfer_dir,
                                     a.solver.resolve(), a.checker.resolve(),
                                     conflicts=a.conflicts,
                                     identity=dict(raw_sha256=assumed.raw_sha256,
                                                   spec_sha256=assumed.base.spec_sha256(),
                                                   spec_version=assumed.base.spec_version,
                                                   assumption_sha256=assumed.assumption_sha256(),
                                                   cofactor_sha256=assumed.cofactor_sha256))
    if receipt['status'] != 'rup_checked':
        raise SystemExit(f'the transfer query for PO{order} did not discharge '
                         f'({receipt["status"]}); refusing to emit a conditional theorem')

    # 3. Lean transfer + conditional top.
    core = check_artifact(transfer_dir, out, orig_hex, P)
    core_name = leaf_name(transfer_dir)
    core_ns = mp.namespace(core_name, P)
    transfer_ns = mp.namespace('Assumed', P)
    emit_transfer(out, receipt, core_name, core_ns, transfer_ns, P)
    bit = assumed.base.result_bit
    cofactor_spec = apply_fixed_bits(assumed.base, assumed.picks)
    with_c = assumed.base.c is not None
    assuming = 'macAssuming' if with_c else 'multAssuming'
    summary = json.loads((a.evidence.resolve() / 'frontier' / 'summary.json').read_text())
    emit_top(out, order, bit, receipt['orig_po'], receipt['cof_po'],
             mp.namespace('End2EndAssuming', P), transfer_ns, P,
             assumed.base, cofactor_spec, summary.get('model', 'radix8'),
             bool(summary.get('swap_operands', False)))

    manifest = dict(source_sha256=assumed.raw_sha256,
                    input_widths=[assumed.base.a.width, assumed.base.b.width],
                    product_bit=bit, output_index=order,
                    raw_sha256=assumed.raw_sha256,
                    spec_sha256=assumed.base.spec_sha256(),
                    spec_version=assumed.base.spec_version,
                    assumption_sha256=assumed.assumption_sha256(),
                    cofactor_sha256=assumed.cofactor_sha256,
                    entry=str(mp.dest(out, 'End2EndAssuming', P)),
                    roots=[str(out), str(out / 'rows')],
                    audit_theorem=f'{mp.namespace("End2EndAssuming", P)}.{assuming}',
                    proof_interface_version=3,
                    transfer_root=receipt['root'], status='sources_generated_not_audited')
    (mp.prefixed_dir(out, P) / 'build-manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()
