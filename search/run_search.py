#!/usr/bin/env python3
"""One fresh entry point. Reports proof search separately from Lean acceptance."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from time import monotonic

from carry_edges import Carry, Rewriter, run_edge
from carry_recovery import recover
from aigio import read
from run_raw_frontier import HERE,load,save,stage,load_affine_rules
from partial_product_model import MODELS
from input_spec import legacy_unsigned, mac_unsigned, proof_identity, load_input_spec
import nocert

def encode(x,path):
    return dict(x.encode(),path=path)

def final_edges(raw,front,roster,scr,out,refine,solver,checker,seconds,beam,conflicts=0,connect_edges=True):
    n,raw_g,_=read(raw);m,g,_=read(front/'augmented.aig')
    assert n==m and g[:len(raw_g)]==raw_g
    F=load(front/'weighted-frontiers.json')
    summary=load(front/'summary.json')
    identity={k:summary[k] for k in ('raw_sha256','spec_sha256','spec_version') if k in summary}
    rules=load_affine_rules(front)
    rw=Rewriter(rules)
    ctx=load(scr)
    states={Carry.from_record(dict(x,bracket_only=x['width'])):x['path'] for x in ctx['verified_up_to_screen_only']}
    connect=[]
    out.mkdir(exist_ok=False,parents=True)
    for i,p in enumerate(refine):
        for item in load(p)['attempts']:
            if item['status']=='screened':
                x=item['dst']
                d=Carry.from_record(dict(x,bracket_only=x['width']))
                states[d]=str(p.parent/item['path'])
                connect.append(item)
    for item in load(roster)['exact']:
        if not connect_edges:
            break
        candidate=Carry.from_record(item)
        if candidate in states:
            continue
        opts=sorted((x for x in states if x.width==0 and 0<candidate.cut-x.cut<=9),
                    key=lambda x:(candidate.cut-x.cut,x.terms))
        for j,pre in enumerate(opts[:2]):
            folder=out/f'cut{candidate.cut}-via{pre.cut}-{j}'
            accepted,result=run_edge(n,g,F['after'],pre,candidate,folder,rw,solver,checker,seconds,beam,conflicts)
            connect.append(dict(path=str(folder),source=pre.encode(),dest=candidate.encode(),
                                checks=result,status='screened' if accepted else 'unclosed'))
            if accepted:
                states[candidate]=str(folder)
                break
    index={'original_sha256':sha256(raw.read_bytes()).hexdigest(),**identity,
           'refinements_and_tail_edges':connect,
           'verified_up_to_screen_only':[encode(x,p)for x,p in states.items()],
           'qualification':'externally screened carry states; not Lean proofs'}
    save(out/'index.json',index)
    return index

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('raw',type=Path);p.add_argument('--input-spec',type=Path)
    p.add_argument('--a-width',type=int)
    p.add_argument('--b-width',type=int);p.add_argument('--c-width',type=int)
    p.add_argument('--output-index',type=int)
    p.add_argument('--product-bit',type=int);p.add_argument('--solver',type=Path,required=True)
    p.add_argument('--affine-extractor',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--jobs',type=int,default=4);p.add_argument('--seconds',type=int,default=25)
    p.add_argument('--conflicts',type=int,default=5000000,
                   help='cap CaDiCaL conflicts per query instead of a time budget (0 = use AFFINITY_ENGINE_CONFLICTS or time); default 5000000')
    p.add_argument('--refine-attempts',type=int,default=2)
    p.add_argument('--recovery-rounds',type=int,default=4,help='fallback carry-search rounds (0 disables recovery)')
    p.add_argument('--early-terminal-seconds',type=int,default=300,
                   help='budget for the pre-final-edge terminal; if it does not close in time, '
                        'the deferred final edge is chased instead (default 300)')
    p.add_argument('--model',choices=('auto',*MODELS),default='auto')
    p.add_argument('--external-only',action='store_true',help='return success for the external certificate screen, not Lean')
    a=p.parse_args()
    if a.recovery_rounds<0:
        p.error('--recovery-rounds must be nonnegative')
    out=a.out.resolve();raw=a.raw.resolve();solver=a.solver.resolve()
    aff=a.affine_extractor.resolve();check=HERE/'screen_rup.py'
    out.mkdir(parents=True,exist_ok=False)
    front=out/'frontier';cand=out/'candidates';edges=out/'edges';tail=out/'tail';refine=out/'endpoint'
    raw_sha=sha256(raw.read_bytes()).hexdigest()
    if a.input_spec:
        spec=load_input_spec(a.input_spec)
        layout=['--input-spec',str(a.input_spec)]
    else:
        if a.a_width is None or a.b_width is None or a.product_bit is None:
            p.error('pass --input-spec or --a-width, --b-width and --product-bit')
        spec=(mac_unsigned(a.a_width,a.b_width,a.c_width,a.product_bit,a.output_index or 0) if a.c_width
              else legacy_unsigned(a.a_width,a.b_width,a.product_bit,a.output_index or 0))
        layout=['--a-width',a.a_width,'--b-width',a.b_width,'--product-bit',a.product_bit,
                '--output-index',a.output_index or 0]
        if a.c_width: layout += ['--c-width',a.c_width]
    a.product_bit=spec.result_bit;a.output_index=spec.output_index
    status={'sha256':raw_sha,'lean_end_to_end':'not_run',
            'external_terminal':'not_run','cert_mode':nocert.mode(),
            'input_widths':[spec.a.width,spec.b.width],'product_bit':spec.result_bit,
            'output_index':spec.output_index,'steps':{},'spec':spec.obj(),
            **({'c_width':spec.c.width} if spec.c else {}),
            **proof_identity(raw_sha,spec)}
    def run(name,path,*args,timeout=800,env=None):
        try:
            status['steps'][name]=stage(out,name,sys.executable,HERE/path,*args,timeout=timeout,env=env)
            return True
        finally:
            save(out/'status.json',status)
    run('frontier','run_raw_frontier.py',raw,*layout,'--out',front,'--solver',solver,
        '--affine-extractor',aff,'--model',a.model,'--conflicts',a.conflicts)
    frontier_summary=load(front/'summary.json')
    status['model']=frontier_summary['model']
    # Report the peel effectiveness before the expensive carry discovery: a low
    # application count relative to the named slots means the structural peel
    # stalled (raw structure reassociated), which is when the bounded recovery
    # in run_raw_frontier steps in.
    status['peel']={k:frontier_summary[k]
                    for k in ('peel_applications','peel_slots','peel_recovered_identities')
                    if k in frontier_summary}
    run('candidates','run_carry_discovery.py',raw,front,'--out',cand,'--jobs',a.jobs)
    def extract(dest,source,*flags,timeout=300):
        with dest.open('w') as f:
            subprocess.run([str(aff),str(source),*flags],check=True,timeout=timeout,stdout=f)
    wide=front/'affine-four.jsonl'
    extract(wide,raw,'--four')
    # Mine local affine identities on the *augmented* frontier graph (which also
    # carries the certified repairs and the synthesized reference rows) so the
    # carry-edge rewriter can cancel residual terms the raw extractor misses.
    # The augmented rules are appended to the same banks the Lean bound proofs
    # replay, so indices agree.
    augmented=front/'augmented.aig'
    if augmented.exists():
        augfour=front/'affine-aug-four.jsonl'
        extract(augfour,augmented,'--four')
        wide.open('a').write(augfour.read_text())
        augbase=front/'affine-aug.jsonl'
        extract(augbase,augmented)
        (front/'affine.jsonl').open('a').write(augbase.read_text())
    roster=cand/'candidate-roster.json'
    run('edges','carry_edges.py',raw,front,roster,'--out',edges,'--jobs',a.jobs,
        '--solver',solver,'--extra-affine',wide,'--seconds',a.seconds,'--conflicts',a.conflicts,
        '--exclude-cut',a.product_bit,timeout=1800)
    # A nearby terminal beats the expensive final carry edge: defer the final
    # bit to a second pass and try the terminal from the highest already-screened
    # cut inside check_terminal's window (or endpoint refinement and recovery)
    # before spending the budget on it.
    current=out/'terminal'
    early_closed=False
    try:
        run('terminal-early','check_terminal.py',raw,front,edges/'index.json','--out',current,
            '--solver',solver,'--checker',check,'--seconds',a.seconds,'--conflicts',a.conflicts,
            timeout=a.early_terminal_seconds)
        early_closed=load(current/'result.json')['closed_by_external_screen']
    except subprocess.CalledProcessError as exc:
        if exc.returncode!=2 or not (current/'result.json').is_file():
            raise
    except subprocess.TimeoutExpired:
        # The nearby terminal is expensive; fall through and chase the deferred
        # final edge (pass 2) instead of paying its full cost.
        pass
    endpoint=[]
    if early_closed:
        # The terminal closed from the highest already-screened cut. Still
        # materialize the tail index the Lean flow requires, without retrying
        # the deferred final edge (read_route walks the screened edges that
        # pass 1 already recorded in edges/index.json).
        measured=monotonic()
        final_edges(raw,front,roster,edges/'index.json',tail,[],solver,check,a.seconds,24,a.conflicts,
                    connect_edges=False)
        status['steps']['tail']=round(monotonic()-measured,3)
    else:
        verifying=any(r['cut']==a.product_bit and r['width']==0
                      for r in load(edges/'index.json')['verified_up_to_screen_only'])
        if not verifying:
            # Pass 2: chase the deferred final-bit carry with the full budget.
            run('edges-final','carry_edges.py',raw,front,roster,'--out',edges,'--jobs',a.jobs,
                '--solver',solver,'--extra-affine',wide,'--seconds',a.seconds,'--conflicts',a.conflicts,
                '--extend',timeout=1800)
            verifying=any(r['cut']==a.product_bit and r['width']==0
                          for r in load(edges/'index.json')['verified_up_to_screen_only'])
        if not verifying and a.refine_attempts:
            run('endpoint','carry_refine.py',raw,front,roster,edges/'index.json','--out',refine,
                '--solver',solver,'--checker',check,'--prefer-short-chain','--seconds',max(60,a.seconds),
                '--conflicts',a.conflicts,'--attempts',a.refine_attempts,timeout=1800)
            path=refine/'index.json'
            if path.exists(): endpoint.append(path)
        measured=monotonic()
        final_edges(raw,front,roster,edges/'index.json',tail,endpoint,solver,check,a.seconds,24,a.conflicts)
        status['steps']['tail']=round(monotonic()-measured,3)
        def terminal(name):
            current=out/'terminal'
            if current.is_dir():
                history=out/'terminal-attempts'
                history.mkdir(exist_ok=True)
                current.rename(history/name)
            try:
                run(name,'check_terminal.py',raw,front,tail/'index.json','--out',current,
                    '--solver',solver,'--checker',check,'--seconds',a.seconds,'--conflicts',a.conflicts)
            except subprocess.CalledProcessError as exc:
                if exc.returncode!=2 or not (current/'result.json').is_file():
                    raise
            return load(current/'result.json')['closed_by_external_screen']

        if not terminal('terminal') and a.recovery_rounds:
            recover(a,out,raw,front,cand,edges,tail,refine,solver,check,run,terminal)
    R=out/'terminal/result.json'
    if R.exists() and load(R).get('closed_by_external_screen'):
        status['external_terminal']='screened'
    elif R.exists():
        status['external_terminal']='unclosed'
        status['terminal_reason']=load(R).get('status','terminal_queries_unclosed')
    else:
        status['external_terminal']='error'
    save(out/'status.json',status)
    print(json.dumps(status,indent=2))
    # Neither sampled candidates nor external certificates stand in for Lean.
    return 0 if a.external_only and status['external_terminal']=='screened' else 2

if __name__=='__main__':
    raise SystemExit(main())
