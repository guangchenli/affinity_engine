#!/usr/bin/env python3
"""Rank exact affine carries and interval candidates. Input is a fresh frontier."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys

from partial_product_model import STRIDE

HERE = Path(__file__).resolve().parent

def read(p):
    return json.loads(p.read_text())

def atomic(path, data):
    p=path.with_suffix('.tmp')
    p.write_text(json.dumps(data,indent=2)+'\n')
    p.replace(path)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('raw',type=Path);p.add_argument('frontier_dir',type=Path)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--jobs',type=int,default=4)
    p.add_argument('--exact-seconds',type=float,default=7)
    p.add_argument('--interval-seconds',type=int,default=6)
    p.add_argument('--retry-seconds',type=float,default=18)
    a=p.parse_args()
    raw,F,out=a.raw.resolve(),a.frontier_dir.resolve(),a.out.resolve()
    src=read(F/'summary.json')
    width=read(F/'weighted-frontiers.json')['width']
    sha=hashlib.sha256(raw.read_bytes()).hexdigest()
    if src['original_sha256']!=sha or src['product_bit']+1!=width:
        p.error('frontier and source disagree')
    identity={k:src[k] for k in ('raw_sha256','spec_sha256','spec_version') if k in src}
    out.mkdir(parents=True,exist_ok=False)
    context=out/'candidate-input'
    context.mkdir()
    for path,name in [(raw,'original.aig'),(F/'augmented.aig','reference-augmented.aig'),
                      (F/'weighted-frontiers.json','frontier.json')]:
        (context/name).symlink_to(path)
    env={**os.environ,'OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1','MKL_NUM_THREADS':'1'}
    ex=[raw,F/'augmented.aig',F/'weighted-frontiers.json']
    tasks=[]
    # Every cut is covered, not just known compressor rows. Both narrower
    # and wider columns are treated with a finite sample/solver budget.
    split=sorted({1,max(1,2*width//5),max(1,7*width//10),width})
    for ix,(first,end) in enumerate(zip(split,split[1:])):
        tasks.append((f'exact-{ix}','fit_sparse_carry_ranked.py',ex+
            ['--first',first,'--last',end-1,'--pool',[470,640,660][ix],
             '--seconds',a.exact_seconds,'--max-l1',20,'--max-coeff',3]))
    mid=list(range(max(1,width//2), min(width,max(2,width*7//8))))
    if mid:
        tasks.append(('interval-mid','find_bracket.py',[context,'--cuts',*mid,'--pool',240,'--time',a.interval_seconds]))
        tasks.append(('interval-grid','find_bracket.py',[context,'--cuts',*mid[::2],'--pool',190,'--time',a.interval_seconds]))
    def run(t):
        name,script,args=t
        loc=out/f'{name}.json'
        with (out/f'{name}.log').open('w') as f:
            p=subprocess.run([sys.executable,str(HERE/script),*(str(q) for q in args),'--out',str(loc)],
                            env=env,cwd=HERE,stdout=f,stderr=subprocess.STDOUT)
        return name,p.returncode,read(loc)['records'] if loc.exists() else []
    recovered={}
    exact,interval=[],[]
    atomic(out/'candidate-roster.json',{'input_sha256':sha,**identity,'status_by_job':recovered,
           'exact':exact,'interval':interval,'qualification':'sample candidates only; not evidence of equivalence'})
    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        for name,code,rs in pool.map(run,tasks):
            recovered[name]=code
            if name.startswith('exact-'): exact.extend(x for x in rs if x.get('errors')==0)
            else:
                for r in rs:
                    x=r.get('fit')
                    if x and x['stress_bad']==0 and x['training_bad']==0:
                        interval.append({'cut':r['cut'],'offset':x['offset']-1,'terms':x['terms'],
                                         'bracket_only':True,'source':name})
            atomic(out/'candidate-roster.json',{'input_sha256':sha,**identity,'status_by_job':recovered,
                   'exact':sorted(exact,key=lambda a:a['cut']),
                   'interval':sorted(interval,key=lambda a:a['cut']),
                   'qualification':'sample candidates only; not evidence of equivalence'})
    if a.retry_seconds:
        known={x['cut'] for x in exact}
        # A direct alias is a sample-exact guess, not evidence: a rare internal
        # gate can match a constant target across all samples and then displace
        # the real constant carry. Do not let such a candidate settle a cut; it is
        # marked `alias`/unverified at discovery, and stays eligible for retries
        # that may still recover a provable or affine candidate.
        unverified={x['cut'] for x in exact if x.get('evidence')=='alias'}
        brackets={x['cut'] for x in interval}
        # Retry toward the requested observation and where the exact frontier
        # would otherwise traverse a long interval chain. This is width/data-
        # driven and never references benchmark names or gate identifiers.
        top=max(1,width-max(5,width//8))
        # Booth radix models advance one exact carry per digit stride, so promote
        # the arithmetic continuation from the highest discovered exact cut ahead
        # of the width-driven candidates: the missing high cut usually sits at the
        # next digit boundary rather than at an arbitrary interior column.  This
        # only reorders the retry list -- every cut below remains eligible and no
        # even cut is hardcoded; the model supplies the stride.
        stride=STRIDE.get(src.get('model','radix8'),1)
        chain=[]
        below=[k for k in known if k<width-1]
        if below:
            highest=max(below)
            chain=[k for k in range(highest+stride,width-1,stride)
                   if k not in known or k in unverified]
        priority = [*chain, *[k for k in range(top,width) if k not in known or k in unverified]]
        priority += [k for k in sorted(unverified) if k not in known and k not in priority]
        for k in sorted(brackets):
            if k <= width*3//4 and not any(j in known for j in range(max(1,k-4),k+1)):
                priority.extend(j for j in range(max(1,k-6),k) if j not in known)
        priority=list(dict.fromkeys(priority))[:16]
        if priority:
            tailJobs=[]
            for i in range(0,len(priority),max(1,len(priority)//3)):
                xs=priority[i:i+max(1,len(priority)//3)]
                tailJobs.append((f'adaptive-{i}','fit_sparse_carry_ranked.py',ex+
                    ['--last',width-1,'--only',*xs,'--pool',760,'--omp-steps',27,
                     '--seconds',a.retry_seconds,'--max-l1',20,'--max-coeff',3]))
            with ThreadPoolExecutor(max_workers=max(1,min(a.jobs,3))) as pool:
                for name,code,rs in pool.map(run,tailJobs):
                    recovered[name]=code
                    for x in rs:
                        if x.get('errors')==0 and x not in exact and (x['cut'] not in known or x.get('evidence')!='alias'):
                            exact.append(x);known.add(x['cut'])
                    atomic(out/'candidate-roster.json',{'input_sha256':sha,**identity,'status_by_job':recovered,
                        'exact':sorted(exact,key=lambda z:z['cut']),
                        'interval':sorted(interval,key=lambda z:z['cut']),
                        'qualification':'sample candidates only; not evidence of equivalence'})
        # A long exact-edge jump (radix-2 UB2 high bits skip e.g. cuts 17..26)
        # needs a midpoint carry. The affine fit finds one, but only with a
        # substantially larger MILP budget than the first pass, so retry the
        # interiors of the widest gaps between certified exact cuts.
        ks=sorted(c for c in known if 0<c<width) or [0]
        spans=list(zip(ks,ks[1:]))
        if ks[-1]<width-1:
            spans.insert(0,(ks[-1],width-1))
        gaps=[]
        for lo,hi in spans:
            span=hi-lo
            if span>=4:
                gaps.extend(range(lo+span//3,hi-span//3+1))
        gaps=[c for c in dict.fromkeys(gaps) if c not in known][:8]
        if gaps:
            gapJobs=[]
            for i in range(0,len(gaps),max(1,len(gaps)//3)):
                xs=gaps[i:i+max(1,len(gaps)//3)]
                gapJobs.append((f'gap-{i}','fit_sparse_carry_ranked.py',ex+
                    ['--last',width-1,'--only',*xs,'--pool',1500,'--omp-steps',40,
                     '--seconds',max(a.retry_seconds,60),'--max-l1',60,'--max-coeff',4]))
            with ThreadPoolExecutor(max_workers=max(1,min(a.jobs,3))) as pool:
                for name,code,rs in pool.map(run,gapJobs):
                    recovered[name]=code
                    for x in rs:
                        if x.get('errors')==0 and x not in exact and (x['cut'] not in known or x.get('evidence')!='alias'):
                            exact.append(x);known.add(x['cut'])
                    atomic(out/'candidate-roster.json',{'input_sha256':sha,**identity,'status_by_job':recovered,
                        'exact':sorted(exact,key=lambda z:z['cut']),
                        'interval':sorted(interval,key=lambda z:z['cut']),
                        'qualification':'sample candidates only; not evidence of equivalence'})
    return int(any(recovered.values()))

if __name__=='__main__':
    raise SystemExit(main())
