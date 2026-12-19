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

# The independent audit no longer only greps the log for 'sorryAx': it parses the
# real '#print axioms' dependency set of the audited theorem and enforces an
# explicit, separately reviewable whitelist.  core axioms (propext /
# Classical.choice / Quot.sound) plus the explicitly approved native_decide stub
# family are accepted; anything else (e.g. a hand-written `axiom extraTrust`)
# fails the audit.  The trust boundary lives in schemas/axiom-policy.json so
# widening it is a reviewable change to that file, not a silent side effect.
AXIOM_DEPENDS=re.compile(r"'([^']+)'\s+depends on axioms:\s*\[(.*?)\]",re.S)
AXIOM_NONE=re.compile(r"'([^']+)'\s+does not depend on any axioms")
# The ``#print axioms`` body is a comma-separated list of *complete* declaration
# names (which may contain Unicode, e.g. ``α``, or a prime, e.g. ``propext'``).
# Each token is kept verbatim (matched against the approved set) except for the
# printer's trailing annotation ``✝`` (U+271D), which Lean appends to some names
# and is not part of the declaration name; matching a *prefix* or dropping a
# genuinely unparsable token would silently widen the trust boundary.
AXIOM_MARKER='✝'
DEFAULT_AXIOM_POLICY={
    'policy_version':1,
    'core_axioms':['propext','Classical.choice','Quot.sound'],
    'native_decide_approved':True,
    'native_decide_axiom_pattern':r'^[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*\._native\.native_decide\.ax_[0-9]+_[0-9]+$',
    'forbidden_axioms':['sorryAx'],
    'reject_all_other':True,
}

def default_policy_path():
    return Path(__file__).resolve().parent.parent/'schemas'/'axiom-policy.json'

def load_axiom_policy(path=None):
    """The approved axiom whitelist, fixed to the repository policy.

    The trust boundary is the checked-in ``schemas/axiom-policy.json``.  The
    ``AE_AXIOM_POLICY`` environment variable is deliberately *ignored*: an
    environment-controlled policy would let the trust boundary be replaced at
    audit time.  An explicit ``path`` is accepted only when it reproduces the
    repository policy byte for byte; any other replacement is refused.  The
    loaded file's sha256 is recorded so a reader can verify the exact approved
    policy identity.  A missing/invalid repository file falls back to the
    built-in default of the same policy so the audit never silently proceeds
    with *no* policy.
    """
    repo=default_policy_path()
    candidate=repo if path is None else Path(path)
    if candidate != repo:
        try:
            override=candidate.read_bytes()
        except OSError as exc:
            raise ValueError(f'cannot read the axiom policy override {candidate}: {exc}')
        if override!=repo.read_bytes():
            raise ValueError('axiom policy overrides are refused: the approved policy is '
                             f'the repository {repo}')
    try:
        loaded=json.loads(candidate.read_text())
    except (OSError,ValueError):
        loaded=None
    policy=dict(DEFAULT_AXIOM_POLICY)
    if isinstance(loaded,dict):
        policy.update(loaded)
    policy['core_axioms']=list(policy.get('core_axioms') or DEFAULT_AXIOM_POLICY['core_axioms'])
    policy['forbidden_axioms']=list(policy.get('forbidden_axioms') or DEFAULT_AXIOM_POLICY['forbidden_axioms'])
    policy['_source']=str(candidate)
    try:
        policy['_sha256']=info(repo)
    except (OSError,NameError):
        policy['_sha256']=None
    return policy

def approved_axiom(name,policy):
    """True when ``name`` is inside the approved trust boundary."""
    name=name.strip()
    if name in policy.get('forbidden_axioms',[]):
        return False
    if name in policy.get('core_axioms',[]):
        return True
    if policy.get('native_decide_approved') and policy.get('native_decide_axiom_pattern'):
        if re.match(policy['native_decide_axiom_pattern'],name):
            return True
    return False

def classify_axioms(axioms,policy):
    """``(approved, violations)`` for an iterable of axiom names."""
    violations=sorted(a for a in axioms if not approved_axiom(a,policy))
    return sorted(axioms),violations

def parse_axiom_report(text):
    """Parse the ``#print axioms`` output of the audit module.

    Returns ``(reported_name, axioms, theorem_type_text)``; ``axioms`` is a
    frozenset of the *complete* axiom names, or ``None`` when the output carries
    no parsable '#print axioms' report at all (which cannot be verified).  Every
    comma-separated token is kept verbatim (whitespace and the printer's ``✝``
    annotation stripped): a name outside the approved set must fail rather than
    be truncated (``propext'`` -> ``propext``) or silently dropped (a Unicode
    name such as ``α``).
    """
    dep=AXIOM_DEPENDS.search(text)
    none=AXIOM_NONE.search(text)
    if dep and (not none or dep.start()<none.start()):
        body=dep.group(2)
        if not body.strip():
            return None,None,''  # a "depends on []" form is not a Lean report
        def clean(token):
            token=token.strip()
            while token.endswith(AXIOM_MARKER):
                token=token[:-len(AXIOM_MARKER)].rstrip()
            return token
        axioms=frozenset(clean(token) for token in body.split(','))
        return dep.group(1),axioms,text[:dep.start()].strip()
    if none:
        return none.group(1),frozenset(),text[:none.start()].strip()
    return None,None,''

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
    def record(audited=False,extra=None):
        tmp=a.logs/'index.tmp'
        doc=dict(entry=entry,proof_artifacts=ran,blocked=blocked,
                 independently_audited=audited)
        if extra:doc.update(extra)
        tmp.write_text(json.dumps(doc,indent=2)+'\n')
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
    src=a.roots[0]/'AuditGenerated.lean'
    src.write_text(f'import {entry}\n#check {a.audit}\n#print axioms {a.audit}\n')
    result=build('AuditGenerated',src,None)
    ran['audit']=result
    policy=load_axiom_policy()
    policy_summary={k:policy[k] for k in
                    ('policy_version','core_axioms','native_decide_approved',
                     'native_decide_axiom_pattern','forbidden_axioms')
                    if k in policy}
    if policy.get('_sha256'):policy_summary['sha256']=policy['_sha256']
    extra=dict(audit_theorem=a.audit,axiom_policy=policy_summary,
               verified_axioms=[],axiom_violations=[])
    audited=result['status']=='pass'
    if audited:
        log=(a.logs/'AuditGenerated.log').read_text(errors='replace')
        name,axioms,type_text=parse_axiom_report(log)
        if axioms is None:
            result['status']='failed'
            extra['axiom_violations']=['no parsable #print axioms report; cannot verify the trust boundary']
            audited=False
        else:
            _approved,violations=classify_axioms(axioms,policy)
            extra['verified_axioms']=sorted(axioms)
            extra['audit_theorem_type']=type_text
            if name!=a.audit and not a.audit.endswith('.'+name):
                violations=sorted(set(violations)|{f'reported theorem {name!r} != {a.audit!r}'})
            if violations:
                result['status']='failed'
                extra['axiom_violations']=violations
                audited=False
                print(f'AXIOM POLICY VIOLATION for {a.audit}: {violations}',flush=True)
    record(audited,extra)
    return 0 if audited else 2

if __name__=='__main__':
    raise SystemExit(main())
