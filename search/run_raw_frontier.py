#!/usr/bin/env python3
"""Discover a weighted multiplier frontier from a combinational AIG, without hints.

The artifact is an intermediate discovery result. NOT a Lean checked proof.
"""
import argparse
from collections import Counter
import hashlib
import itertools
import json
from pathlib import Path
import platform
import subprocess
import sys
from time import monotonic

from aigio import Builder, read
from booth_candidates import samples, signed_eval
from booth_splice import make_rows, parity_vector, apply_repairs
from peel_miter import verify_step
import recover_compressors
from sign_tail import modular_signature, normalize_weighted_frontier
from partial_product_model import MODELS, STRIDE, row_layout
from input_spec import (legacy_unsigned, mac_unsigned, proof_identity, load_input_spec,
                        result_bit_value, sample_assignments, signed_addend_terms)

HERE = Path(__file__).resolve().parent

def load(path):
    return json.loads(path.read_text())

def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')

# The canonical affine rule banks, in order. The search (carry_edges,
# carry_refine, final_edges) and the Lean emission must all read the same two
# aggregate banks so a receipt's positional rule IDs resolve identically; a
# `affine*.jsonl` glob would also pick up the `affine-aug*`/`affine-repair`
# component files that are already folded into these aggregates, shifting IDs.
AFFINE_BANKS = ('affine.jsonl', 'affine-four.jsonl')

def affine_rule_files(front):
    return [front / name for name in AFFINE_BANKS]

def load_affine_rules(front):
    return [json.loads(l) for p in affine_rule_files(front) for l in p.read_text().splitlines() if l]

def peel_is_weak(trace):
    """Report whether structural peeling fired at all for the frontier."""
    slots = max(1, int(trace.get('booth_group_count', 0) or 0))
    return int(trace.get('applications', 0) or 0) < max(1, slots // 4)

def stage(out, name, *args, timeout=360, env=None):
    with (out / f'{name}.log').open('w') as log:
        t = monotonic()
        subprocess.run([str(x) for x in args], check=True, timeout=timeout, stdout=log,
                       stderr=subprocess.STDOUT, cwd=HERE, env=env)
        return round(monotonic()-t, 3)

def make_frontier(raw, splice, repairs, rules_path, trace, out, spec, po, target, extra_rules=()):
    n, gates, outputs = read(raw)
    b = Builder(n)
    b.gates = gates[:]
    b.canon = {g: 2*(n+i+1) for i,g in enumerate(gates)}
    model = splice.get('model','radix8')
    physical = {(j,k):l for gr in splice['group_records'] if gr['status']=='exact_RUP' for j,k,l,_ in gr['group']}
    # Certified repairs are built before the synthesized reference rows so the
    # repaired literals share the ids column_peel and the Lean emitter use.
    repaired = apply_repairs(b, repairs)
    rows = make_rows(b,spec,splice['swap_operands'],splice['math_sign_rows'],model)
    width = target+1
    before = Counter()
    mat = []
    shifts = row_layout(model,spec,splice['swap_operands'])
    for j,(neg,row) in enumerate(rows):
        shift=shifts[j]
        if shift >= width:
            continue
        sign=physical.get((j,-1),neg)
        if sign:
            before[shift,sign]+=1
        aliases = []
        for k in range(len(row)):
            dst=physical.get((j,k),repaired.get((j,k),row[k]))
            if row[k]!=dst:
                aliases.append([row[k],dst])
        # Apply the (LRAT-checked) row aliases *positionally-globally* by raw
        # literal, exactly as the Lean emitters reinterpret them through
        # ``dict(aliases)``. A raw literal can recur at several slots with
        # different conditions in fixed/sparse layouts (const-folded gates), so
        # a per-slot substitution would disagree with the emitted start tokens.
        amap=dict(aliases)
        for col in range(shift,width):
            k=col-shift
            lit=sign if k >= len(row) else amap.get(row[k],row[k])
            if lit:
                before[col,lit]+=1
        mat.append({'row':j,'sign':sign,'reference_sign':neg,'reference_bits':row,'aliases':aliases})
    rules = [json.loads(line) for line in rules_path.read_text().splitlines() if line.strip()]
    for path in extra_rules:
        rules.extend(json.loads(line) for line in path.read_text().splitlines() if line.strip())
    for step in trace['steps']:
        verify_step(b.gates,n,step,rules[step['source_rule']])
        col=step['column']
        for lit in step['consumed']:
            if before[col,lit]<=0:
                raise ValueError('Compressor consumes unavailable token')
            before[col,lit]-=1
        before[col,step['sum']]+=1
        if col+1<width:
            for c in step['carry_terms']:
                before[col+1,c]+=1
    before=+before
    # The standalone addend C joins the frontier after compression and before
    # modular normalization. Unsigned C is one column term per bit (weight 2**k);
    # signed C is S_c = U_c - 2^nc s_c, whose negative sign weight is folded into
    # a complemented literal token plus its constant offset by the shared helper
    # (the same tokens the Lean start list consumes).
    for col,lit in signed_addend_terms(spec, width):
        before[col,lit]+=1
    after=normalize_weighted_frontier(before,width)
    if modular_signature(after,width)!=modular_signature(before,width):
        raise ValueError('Non-preserving modular rewrite')
    def serial(t):
        return [[c,l,m] for (c,l),m in sorted(t.items())]
    save(out / 'weighted-frontiers.json',{'width':width,'before':serial(before),'after':serial(after)})
    save(out / 'row-aliases.json',mat)
    heap=[[] for _ in range(width+1)]
    for (col,lit),m in sorted(after.items()):
        heap[col].extend(itertools.repeat(lit,m))
    for col in range(width):
        while len(heap[col])>2:
            q=heap[col]
            s,c=b.full_adder(q.pop(),q.pop(),q.pop())
            if s:
                q.append(s)
            if c:
                heap[col+1].append(c)
    spliced=b.ripple(tuple((h+[0,0])[:2]) for h in heap[:width])[-1]
    orig=outputs[po]
    reference_spec=spec
    cases=samples(spec,900,287386,n)
    assignments=sample_assignments(reference_spec,900,287386,pi_count=n)
    mask=(1<<len(cases))-1
    vals=signed_eval(n,b.gates,parity_vector(reference_spec,cases,n),mask)
    predicted=vals[spliced//2]^(mask if spliced&1 else 0)
    expected=sum(result_bit_value(reference_spec,a)<<i for i,a in enumerate(assignments))
    if predicted!=expected:
        raise ValueError('Arithmetic reconstruction failed independent simulation')
    (out / 'augmented.aig').write_bytes(b.encode([orig,spliced,b.lxor(orig,spliced)]))
    return {'physical_slots':sum(k>=0 for _,k in physical),'repaired_slots':len(repaired),
            'compressor_steps':len(trace['steps']), 'total_before':sum(before.values()),
            'total_after':sum(after.values()),'original_output_literal':orig,
            'reference_output_literal':spliced,'independent_simulations':len(cases)}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('raw',type=Path); p.add_argument('--input-spec',type=Path)
    p.add_argument('--a-width',type=int); p.add_argument('--b-width',type=int)
    p.add_argument('--c-width',type=int,
                     help='addend width for R = A*B + C (default: none)')
    p.add_argument('--product-bit',type=int)
    p.add_argument('--output-index',type=int)
    p.add_argument('--solver',type=Path,required=True); p.add_argument('--affine-extractor',type=Path,required=True)
    p.add_argument('--checker',type=Path,default=HERE/'screen_rup.py')
    p.add_argument('--model',choices=('auto',*MODELS),default='auto')
    p.add_argument('--conflicts',type=int,default=5000000,
                   help='cap CaDiCaL conflicts per query instead of time (0 = use AFFINITY_ENGINE_CONFLICTS; else time); default 5000000')
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    for prop in ('raw','solver','affine_extractor','checker','out'):
        setattr(a,prop,getattr(a,prop).resolve())
    n,_,po=read(a.raw)
    if a.input_spec:
        spec=load_input_spec(a.input_spec).validate(pi_count=n)
    else:
        if a.a_width is None or a.b_width is None or a.product_bit is None:
            p.error('pass --input-spec or --a-width, --b-width and --product-bit')
        nc_w=a.c_width or 0
        if a.a_width<=0 or a.b_width<=0 or nc_w<0 or a.a_width+a.b_width+nc_w!=n:
            p.error('operand widths disagree with the AIG input count')
        order=0 if a.output_index is None else a.output_index
        spec=(mac_unsigned(a.a_width,a.b_width,nc_w,a.product_bit,order) if nc_w
              else legacy_unsigned(a.a_width,a.b_width,a.product_bit,order))
    target=spec.result_bit; order=spec.output_index
    if not 0<=target<spec.result_width:
        p.error('result bit is outside the declared arithmetic width')
    if not 0<=order<len(po):
        p.error('output selection disagrees with AIG')
    out=a.out
    out.mkdir(parents=True,exist_ok=False)
    spec_path=out/'input-spec.json'
    spec_path.write_text(spec.canonical_json()+'\n')
    spec_flags=['--input-spec',str(spec_path)]
    t={}
    t['signatures']=stage(out,'signatures',sys.executable,HERE/'booth_candidates.py',a.raw,
                         *spec_flags,'--model',a.model,'--conflicts',a.conflicts,'--out',out/'candidates')
    t['splice']=stage(out,'splice',sys.executable,HERE/'booth_splice.py',a.raw,out/'candidates/results.json',
                     *spec_flags,'--solver',a.solver,'--rup-checker',a.checker,'--top-budget',0,
                     '--conflicts',a.conflicts,'--out',out/'splice')
    t['repair']=stage(out,'repair',sys.executable,HERE/'row_pairs.py',a.raw,out/'splice/summary.json',
                      '--solver',a.solver,'--check',a.checker,'--conflicts',a.conflicts,'--out',out/'repairs')
    aff=out/'affine.jsonl'
    with aff.open('w') as candidates,(out/'affine.log').open('w') as log:
        subprocess.run([str(a.affine_extractor),str(a.raw)],check=True,timeout=120,stdout=candidates,stderr=log)
    # P0-3: expose the certified repairs to the compressor peel. Build the
    # raw+repair graph (repairs right after the raw gates) and mine its affine
    # rule bank, then hand both to column_peel so repaired slots are named and
    # their local identities are available.
    repairs=load(out/'repairs/summary.json')
    nraw,graw,_=read(a.raw)
    rb=Builder(nraw);rb.gates=graw[:];rb.canon={g:2*(nraw+i+1) for i,g in enumerate(graw)}
    apply_repairs(rb,repairs)
    repgraph=out/'repair-graph.aig';repgraph.write_bytes(rb.encode([]))
    affrep=out/'affine-repair.jsonl'
    with affrep.open('w') as candidates,(out/'affine-repair.log').open('w') as log:
        subprocess.run([str(a.affine_extractor),str(repgraph)],check=True,timeout=180,stdout=candidates,stderr=log)
    trace=out/'compressors.json'
    t['compressors']=stage(out,'compressors',sys.executable,HERE/'column_peel.py',a.raw,
                           out/'splice/summary.json',aff,'--out',trace,
                           '--repairs',out/'repairs/summary.json','--extra-affine',affrep)
    splice=load(out/'splice/summary.json')
    C=load(trace)
    peel_extra=[affrep]
    recovered=0
    # P1/P3: aggressive AIG rewriting reassociates partial products, so the
    # extractor's structural half/full-adder cuts vanish and peeling stalls even
    # though the arithmetic identities stay valid. For the simple model, report
    # the peel effectiveness and recover those identities (verified by the
    # shared truth-table checker) before any expensive carry discovery.
    if splice.get('model')=='simple' and peel_is_weak(C):
        rules=recover_compressors.recover(spec,n,graw)
        if rules:
            affrec=out/'affine-recover.jsonl'
            recover_compressors.write_rules(rules,affrec)
            recovered=len(rules)
            t['compressors-recover']=stage(out,'compressors',sys.executable,HERE/'column_peel.py',a.raw,
                    out/'splice/summary.json',aff,'--out',trace,
                    '--repairs',out/'repairs/summary.json','--extra-affine',affrep,affrec)
            C=load(trace)
            peel_extra=[affrep,affrec]
    raw_sha = hashlib.sha256(a.raw.read_bytes()).hexdigest()
    s=make_frontier(a.raw,splice,repairs,aff,
                    load(trace),out,spec,order,target,
                    extra_rules=peel_extra)
    s.update(original_sha256=raw_sha, output_index=order,
             input_widths=[spec.a.width,spec.b.width],**({'c_width':spec.c.width} if spec.c else {}),
             product_bit=target, stage_wall_seconds=t,
             swap_operands=splice['swap_operands'],math_sign_rows=splice['math_sign_rows'],
             model=splice['model'],model_coverage=splice['model_coverage'],
             peel_applications=C.get('applications',0), peel_slots=C.get('booth_group_count',0),
             peel_recovered_identities=recovered,
             spec=spec.obj(), **proof_identity(raw_sha, spec),
             status='frontier_rebuilt_not_end_to_end_proved', python=platform.python_version())
    save(out/'summary.json',s)
    print(json.dumps(s,indent=2))

if __name__=='__main__':
    main()
