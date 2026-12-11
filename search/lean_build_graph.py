#!/usr/bin/env python3
"""Build a graph of generated Lean modules and independently audit the entry theorem."""
import argparse
from concurrent.futures import ThreadPoolExecutor,wait,FIRST_COMPLETED
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from time import monotonic

IMPORT=re.compile(r'^\s*import\s+([A-Za-z0-9_. ]+?)(?:\s*--.*)?\s*$')
BAD=re.compile(r'(\bsorryAx\b|error[:(]|declaration uses .sorry.)')

def find_source(name,roots):
    rel=Path(*name.split('.')).with_suffix('.lean')
    for root in roots:
        x=root/rel
        if x.exists():return x

def module_name(src,roots):
    for r in roots:
        if src.is_relative_to(r):
            return '.'.join(src.relative_to(r).with_suffix('').parts)
    raise ValueError(f'Entry is outside generated roots: {src}')

def import_names(src):
    out=[]
    for line in src.read_text().splitlines():
        m=IMPORT.match(line)
        if m:out += m.group(1).strip().split()
    return out

def build_plan(entry,roots):
    mods={}
    def gather(m):
        if m in mods:return
        path=find_source(m,roots)
        if not path:return  # external dependency, resolved by Lean
        deps=[k for k in import_names(path) if find_source(k,roots)]
        mods[m]=(path,deps)
        for k in deps:gather(k)
    gather(entry)
    return mods

def log_file(logdir,name):
    return logdir/(name+'.log')

def info(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('entry',type=Path)
    p.add_argument('--roots',type=Path,nargs='+',required=True)
    p.add_argument('--lean',type=Path,required=True)
    p.add_argument('--lean-path',action='append',type=Path,default=[])
    p.add_argument('--oleans',type=Path,required=True)
    p.add_argument('--logs',type=Path,required=True)
    p.add_argument('--audit',required=True,help='Fully qualified final theorem name')
    p.add_argument('--jobs',type=int,default=3)
    p.add_argument('--cpus',type=int,default=0,
                   help='CPU budget: pin the build to this many cores and compile at most this many modules at a time (0 = AFFINITY_ENGINE_CPUS or unlimited)')
    p.add_argument('--seconds',type=int,default=220)
    p.add_argument('--memory-mib',type=int,default=4600)
    p.add_argument('--stack-kib',type=int,default=65536)
    a=p.parse_args()
    # CPU budget: confine the whole build (Lean and any compiler/native_decide
    # subprocesses) to at most ``cpus`` cores and never compile more than that
    # many modules concurrently.
    cpus=a.cpus or int(os.environ.get('AFFINITY_ENGINE_CPUS','0') or 0)
    if cpus<0:
        p.error('--cpus must be nonnegative')
    if cpus:
        cpus=min(cpus,os.cpu_count() or cpus)
    workers=min(a.jobs,cpus) if cpus else a.jobs
    if cpus:
        try:
            os.sched_setaffinity(0,set(range(cpus)))
        except (AttributeError,OSError):
            pass
    a.roots=[x.resolve()for x in a.roots];a.oleans=a.oleans.resolve();a.logs=a.logs.resolve()
    # Elan dispatches by executable name, so preserve the lean symlink.
    a.lean=a.lean.absolute()
    a.oleans.mkdir(parents=True,exist_ok=True);a.logs.mkdir(parents=True,exist_ok=True)
    entry=module_name(a.entry.resolve(),a.roots)
    plan=build_plan(entry,a.roots)
    assert entry in plan
    pending=set(plan);ran={};blocked={}
    env={**os.environ,'LEAN_PATH':':'.join(map(str,[a.oleans,*a.roots,*a.lean_path]))}
    def build(m,src,artifact):
        t=monotonic();root=next(r for r in a.roots if src.is_relative_to(r))
        cmd=['bash','-c','ulimit -s "$1"; shift; exec "$@"','lean-build',str(a.stack_kib),str(a.lean),
             '-R',str(root),'-j1',f'-s{a.stack_kib}',f'-M{a.memory_mib}']
        if artifact:cmd+=['-o',str(artifact)]
        cmd.append(str(src))
        log=log_file(a.logs,m)
        with log.open('w')as f:
            try:
                rc=subprocess.run(cmd,env=env,timeout=a.seconds,stdout=f,stderr=subprocess.STDOUT).returncode
            except subprocess.TimeoutExpired:rc=124
        err=bool(BAD.search(log.read_text(errors='replace')))
        ok=rc==0 and not err and (not artifact or artifact.exists())
        return dict(status='pass' if ok else 'failed',seconds=round(monotonic()-t,3),
                    returncode=rc,log=str(log),source_sha256=info(src))
    def record(audited=False):
        tmp=a.logs/'index.tmp'
        tmp.write_text(json.dumps(dict(entry=entry,proof_artifacts=ran,blocked=blocked,
                                      independently_audited=audited),indent=2)+'\n')
        tmp.replace(a.logs/'index.json')
    with ThreadPoolExecutor(max_workers=workers)as pool:
        active={}
        while pending or active:
            for m in sorted(list(pending)):
                src,deps=plan[m]
                if any(d in blocked or d in ran and ran[d]['status']!='pass' for d in deps):
                    blocked[m]=deps;pending.remove(m)
                    continue
                if len(active)>=workers or any(d not in ran for d in deps):continue
                art=a.oleans/Path(*m.split('.')).with_suffix('.olean')
                art.parent.mkdir(exist_ok=True,parents=True)
                # Deliberately do not trust preexisting generated theorem caches.
                active[pool.submit(build,m,src,art)]=m
                pending.remove(m)
            if not active:
                if pending:raise ValueError(f'Dependency cycle or incomplete plan: {pending}')
                break
            complete,_=wait(active,return_when=FIRST_COMPLETED)
            for f in complete:
                m=active.pop(f);ran[m]=f.result();print(m,ran[m]['status'],flush=True)
            record()
    if ran.get(entry,{}).get('status')!='pass':return 2
    if not re.fullmatch(r'[A-Za-z0-9_.]+',a.audit):
        p.error('audit must be a fully qualified theorem name')
    src=a.roots[0]/'AuditGeneratedExact.lean'
    src.write_text(f'import {entry}\n#check {a.audit}\n#print axioms {a.audit}\n')
    result=build('AuditGeneratedExact',src,None)
    ran['audit']=result
    record(result['status']=='pass')
    return 0 if result['status']=='pass' else 2

if __name__=='__main__':
    raise SystemExit(main())
