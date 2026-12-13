#!/usr/bin/env python3
"""Carry proof search; exact external RUP screening, no Lean acceptance.

A state is an affine interval for the quotient at a column boundary.
Edges are independently checkable arithmetic range claims. Searches do not
read old carries, identities, certificates, or any case-specific selectors.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from fractions import Fraction
from functools import cache
import hashlib
import heapq
import json
from math import lcm
import os
from pathlib import Path
import signal
import subprocess

import nocert
from aigio import Builder, read
from certify_sparse_carry import cone, dimacs, gate_cofactors, pack
from peel_miter import table
from run_raw_frontier import save
from input_spec import spec_identity

HERE = Path(__file__).resolve().parent
MAX_EDGE_WINDOW = 13
MAX_REFINEMENT_WINDOW = 16
MAX_GROUP_WINDOW = 3 * MAX_REFINEMENT_WINDOW

@dataclass(frozen=True)
class Carry:
    cut: int
    offset: int
    width: int
    terms: tuple[tuple[int,int],...]

    @staticmethod
    def from_record(r):
        return Carry(r['cut'], r['offset'], int(r.get('bracket_only',False)),
                     tuple(sorted(map(tuple,r['terms']))))

    def encode(self):
        return dict(cut=self.cut,offset=self.offset,width=self.width,terms=self.terms)

def lin_offset(terms):
    return terms.get(-1,0)

def linear(terms):
    t=Counter()
    for l,c in terms:
        if l==1: t[-1]+=c
        elif l==-1: t[-1]+=c
        elif l&1: t[-1]+=c; t[l^1]-=c
        elif l: t[l]+=c
    return {l:c for l,c in t.items() if c}

def bounds(t):
    off=lin_offset(t)
    cs=[c for l,c in t.items() if l!=-1]
    return off+sum(min(0,c) for c in cs),off+sum(max(0,c) for c in cs)

def delta(src,dst,columns):
    den=1<<(dst.cut-src.cut)
    return linear([(-1,src.offset-dst.offset*den),*src.terms,
                   *((l,c<<(w-src.cut)) for w,l,c in columns if src.cut<=w<dst.cut),
                   *((l,-c*den) for l,c in dst.terms)])

def conjunction_leaves(n, gates, literal, limit):
    pending = [literal]
    seen = set()
    leaves = []
    while pending:
        lit = pending.pop()
        if lit in seen:
            continue
        seen.add(lit)
        if lit & 1 or lit // 2 <= n:
            leaves.append(lit)
            if len(leaves) > limit:
                return ()
        else:
            pending.extend(gates[lit // 2 - n - 1])
    return tuple(leaves)

def carry_groups(n, gates, source, dest):
    """Follow complemented carry outputs across groups of propagate operands."""
    width = dest.cut - source.cut
    if source.width or dest.width or not 1 <= width <= MAX_GROUP_WINDOW:
        return
    incoming = sorted((lit for lit, coef in source.terms
                       if coef == -1 and not lit & 1 and lit // 2 > n), reverse=True)
    if not incoming:
        return

    @cache
    def walk(first, outgoing, remaining):
        if not remaining:
            return () if outgoing == first else None
        if outgoing <= first:
            return None
        # A complemented carry is G & !(P & !C). Flatten both ANDs
        # because synthesis can distribute or reassociate the group.
        for branch in conjunction_leaves(n, gates, outgoing, 2 * MAX_REFINEMENT_WINDOW):
            if not branch & 1 or branch // 2 <= n:
                continue
            leaves = conjunction_leaves(n, gates, branch ^ 1, min(remaining, MAX_REFINEMENT_WINDOW) + 1)
            if len(leaves) < 2 or any(not lit & 1 or lit // 2 <= n for lit in leaves):
                continue
            for carry in sorted(leaves, reverse=True):
                prefix = walk(first, carry ^ 1, remaining - len(leaves) + 1)
                if prefix is not None:
                    group = tuple(gates[lit // 2 - n - 1] for lit in leaves if lit != carry)
                    return prefix + group
        return None

    for first in incoming:
        for outgoing, coef in sorted(dest.terms, reverse=True):
            if coef == -1 and not outgoing & 1:
                pairs = walk(first, outgoing, width)
                if pairs is not None:
                    yield first, outgoing, pairs

def recover_group_expression(n, gates, initial, group, rewriter):
    """Propose a two-operand sum, then verify its integer affine trace."""
    import numpy as np
    from carry_samples import sampled, scores

    incoming, outgoing, pairs = group
    denominator = 1 << len(pairs)
    size = 4096
    _, _, sample, _ = sampled(n, gates, (), 0, size)
    operands = np.column_stack([sample(left) + sample(right) for left, right in pairs])
    values = scores(sample, initial, size) + sample(incoming) - denominator * sample(outgoing)
    design = np.column_stack((np.ones(size, dtype=np.int64), operands))
    coefficients = np.rint(np.linalg.lstsq(design, values, rcond=None)[0]).astype(np.int64)
    if sorted(coefficients[1:]) != [-(1 << k) for k in reversed(range(len(pairs)))]:
        return None
    if not np.array_equal(design @ coefficients, values):
        return None
    reduced = linear([
        (-1, int(coefficients[0])), (incoming, -1), (outgoing, denominator),
        *((lit, int(coef)) for pair, coef in zip(pairs, coefficients[1:]) for lit in pair),
    ])
    match = rewriter.span(n, gates, initial, reduced)
    if match is None:
        return None
    pins = {lit // 2 for pair in pairs for lit in pair} | {incoming // 2}
    rewritten, scale, steps = match
    residual = {lit for lit in rewritten.keys() | reduced.keys()
                if lit > 1 and rewritten.get(lit, 0) != reduced.get(lit, 0)}
    # Keep every definition used by the unmatched part of the linear row.
    # Only the two operands and their shared carry are abstracted.
    required = {node for lit in residual for node in cone(gates, n, lit)}
    return rewritten, scale, steps, pins, required

class Rewriter:
    def __init__(self,rows):
        self.source_rows=rows
        self.rules=[]
        self.reverse=defaultdict(list)
        seen=set()
        for i,r in enumerate(rows):
            terms=tuple(sorted(linear(r['row']).items()))
            if not terms or terms in seen: continue
            seen.add(terms)
            j=len(self.rules)
            self.rules.append((i,terms))
            for l,c in terms:
                if l!=-1:
                    self.reverse[l].append((j,c))

    def limit(self,t,threshold,side,*,width=24,depth=35,actions=72,max_scale=1000):
        src=tuple(sorted(t.items()))
        def rank(t):
            lo,hi=bounds(dict(t))
            objective=max(0,threshold-lo) if side=='lower' else max(0,hi-threshold+1)
            return objective, hi-lo, len(t), max((abs(c) for l,c in t if l!=-1),default=0)
        visited={src}
        best=(src,())
        beam=[best]
        if rank(src)[0]==0:
            return dict(t),()
        for _ in range(depth):
            found={}
            for point,trace in beam:
                w=dict(point)
                opts=set()
                for l,c in point:
                    for j,coef in self.reverse[l]:
                        if c%coef==0 and abs(c//coef)<=max_scale:
                            opts.add((j,-c//coef))
                def estimate(act):
                    j,sc=act
                    row=self.rules[j][1]
                    gain=sum(abs(w.get(l,0))-abs(w.get(l,0)+sc*c) for l,c in row if l!=-1)
                    return -gain,j,sc
                for j,sc in heapq.nsmallest(actions,opts,key=estimate):
                    index,rule=self.rules[j]
                    u=dict(w)
                    for l,c in rule:
                        value=u.get(l,0)+sc*c
                        if value: u[l]=value
                        else: u.pop(l,None)
                    if len(u)>max(len(src)*2,16):
                        continue
                    state=tuple(sorted(u.items()))
                    if state not in visited and state not in found:
                        found[state]=trace+((index,sc),)
            beam=heapq.nsmallest(width,found.items(),key=lambda x:(rank(x[0]),x[0]))
            if not beam: break
            visited.update(x for x,_ in beam)
            if rank(beam[0][0])<rank(best[0]):
                best=beam[0]
            if rank(best[0])[0]==0:
                break
        return dict(best[0]),best[1]

    def recheck(self,n,g,start,final,steps):
        now=Counter(start)
        for ix,factor in steps:
            rule=self.source_rows[ix]
            leaves=sorted({p&~1 for p in rule['leaves'] if p>=2})
            if len(leaves)>8:
                raise ValueError('Local certificate too large')
            check=[(c, None if l==-1 else table(n,g,leaves,l)) for l,c in rule['row']]
            for j in range(1<<len(leaves)):
                if sum(c if u is None else c*((u>>j)&1) for c,u in check)!=0:
                    raise ValueError('Incorrect proposed local affine identity')
            for l,c in linear(rule['row']).items():
                now[l]+=factor*c
        if {k:v for k,v in now.items() if v}!=final:
            raise ValueError('Linear search replay mismatch')

    def span(self, n, gates, initial, reduced):
        """Find an exact integer trace toward the proposed operand sum."""
        import numpy as np
        from scipy.optimize import linprog
        from scipy.sparse import coo_matrix, eye, hstack

        difference = linear([*reduced.items(), *((lit, -c) for lit, c in initial.items())])
        if not difference:
            return reduced, 1, ()
        if not self.rules:
            return None
        literals = sorted(set(difference) | {lit for _, rule in self.rules for lit, _ in rule})
        index = {lit: i for i, lit in enumerate(literals)}
        row, col, entry = [], [], []
        for i, (_, rule) in enumerate(self.rules):
            for lit, coef in rule:
                row.append(index[lit])
                col.append(i)
                entry.append(coef)
        count = len(self.rules)
        matrix = coo_matrix((entry, (row, col)), shape=(len(literals), count)).tocsc()
        target = [difference.get(lit, 0) for lit in literals]
        signed = hstack((matrix, -matrix), format='csc')
        result = linprog(np.ones(2 * count), A_eq=signed,
                         b_eq=target, bounds=(0, None), method='highs',
                         options={'time_limit': 15})
        if result.x is None:
            # Some frontier terms have no local affine rule. Minimize the
            # unmoved part, which remains in the SAT comparison.
            identity = eye(len(literals), format='csc')
            relaxed = hstack((signed, identity, -identity), format='csc')
            costs = np.r_[np.full(2 * count, 1e-9), np.ones(2 * len(literals))]
            result = linprog(costs, A_eq=relaxed, b_eq=target, bounds=(0, None),
                             method='highs', options={'time_limit': 15,
                             'primal_feasibility_tolerance': 1e-9, 'dual_feasibility_tolerance': 1e-9})
            if result.x is None:
                return None
        weights = [Fraction(float(c)).limit_denominator(16) for c in result.x[:count] - result.x[count:2 * count]]
        scale = lcm(*(c.denominator for c in weights if c))
        if scale > 16:
            return None
        steps = tuple((j, int(scale * c)) for (j, _), c in zip(self.rules, weights) if c)
        start = {lit: scale * c for lit, c in initial.items()}
        end = Counter(start)
        for index, factor in steps:
            for lit, coef in linear(self.source_rows[index]['row']).items():
                end[lit] += factor * coef
        if any(c % scale for c in end.values()):
            return None
        end = {lit: c for lit, c in end.items() if c}
        try:
            self.recheck(n, gates, start, end, steps)
        except ValueError:
            return None
        rewritten = {lit: c // scale for lit, c in end.items()}
        return rewritten, scale, steps

def local_threshold(n,g,a,T,side,b=None):
    if b is None:
        b=Builder(n); b.gates=g[:]; b.canon={p:2*(n+i+1) for i,p in enumerate(g)}
    off=lin_offset(a)
    tokens=[]
    for l,c in sorted(a.items()):
        if l==-1: continue
        if c<0:
            off+=c; l^=1; c=-c
        tokens.extend((k,l) for k in range(c.bit_length()) if (c>>k)&1)
    tokens.sort()
    width=max(1,sum(1<<k for k,_ in tokens).bit_length()+1)
    z=pack(b,tokens,width)
    at=T-off
    if at<=0: less=0
    elif at>=1<<width: less=1
    else:
        eq=1; less=0
        for k in reversed(range(width)):
            t=(at>>k)&1
            if t: less=b.lor(less,b.land(eq,z['bits'][k]^1))
            eq=b.land(eq,z['bits'][k]^(t^1))
    root=less if side=='lower' else less^1
    return b,root,dict(pack=z,root=root,threshold=at,offset=off,side=side,
                       claims=f'value {">=" if side=="lower" else "<"} {T}')

LRAT_RETRY_MIB = 512
CONFLICT_HANG_SECONDS = int(os.environ.get('AFFINITY_ENGINE_HANG_SECONDS', '600') or '600')


def proof_limit_exceeded(returncode):
    code = int(signal.SIGXFSZ)
    return returncode in (-code, 128 + code)


def conflict_limit():
    """Deterministic SAT budget: cap CaDiCaL conflicts instead of time.

    A positive ``conflicts`` argument (or AFFINITY_ENGINE_CONFLICTS) makes each
    solver query reproducible; the wall-clock ``seconds`` stays as a hang guard.
    """
    try:
        return int(os.environ.get('AFFINITY_ENGINE_CONFLICTS', '0') or '0')
    except ValueError:
        raise ValueError('AFFINITY_ENGINE_CONFLICTS must be an integer')


def run_solver(solver,checker,here,seconds,mib,conflicts=0):
    C=here/'mismatch.cnf'; L=here/'proof.lrat'
    limit=mib
    nconf=conflicts or conflict_limit()
    wall=seconds if nconf<=0 else max(seconds,CONFLICT_HANG_SECONDS)
    while True:
        budget=['-c',str(nconf)] if nconf>0 else []
        tail=[*budget,str(C)] if nocert.enabled() else ['--lrat','--no-binary',*budget,str(C),str(L)]
        with (here/'solver.log').open('w') as log:
            call=['bash','-c','ulimit -f "$1"; shift; exec "$@"','bounded-solver',
                  str(limit*1024),str(solver),*tail]
            try:
                rc=subprocess.run(call,timeout=wall,stdout=log,stderr=subprocess.STDOUT).returncode
            except subprocess.TimeoutExpired:
                L.unlink(missing_ok=True)
                return 'timeout'
        if rc==10:
            L.unlink(missing_ok=True)
            return 'counterexample_to_local_abstraction'
        if rc==20:
            break
        if not nocert.enabled() and limit<LRAT_RETRY_MIB and proof_limit_exceeded(rc):
            print(f'{here}: LRAT reached {limit} MiB; retrying with {LRAT_RETRY_MIB} MiB',flush=True)
            L.unlink(missing_ok=True)
            limit=LRAT_RETRY_MIB
            continue
        L.unlink(missing_ok=True)
        return 'solver_no_verdict'
    if nocert.enabled():
        return 'rup_checked'
    check_wall=max(30,seconds) if nconf<=0 else max(seconds,CONFLICT_HANG_SECONDS)
    with L.open() as f, (here/'proof-check.log').open('w') as log:
        try:
            rc=subprocess.run([str(checker),str(C)],stdin=f,stdout=log,stderr=subprocess.STDOUT,
                              timeout=check_wall).returncode
        except subprocess.TimeoutExpired:
            L.unlink(missing_ok=True)
            return 'checker_timeout'
    if rc!=0: return 'rup_rejected'
    subprocess.run(['zstd','-q','--rm',str(L)],check=True)
    return 'rup_checked'

def try_carry_cofactors(builder, root, live, source, dest, folder, solver, checker, seconds, conflicts=0, identity=None):
    """Cut at a shared incoming carry after the original comparison stalls."""
    n, gates = builder.n, builder.gates
    through_dest = {v for lit, _ in dest.terms for v in cone(gates, n, lit)}
    choices = [lit for lit, _ in source.terms if lit // 2 in through_dest and lit // 2 in live]
    if not choices:
        return None
    cut = max(choices, key=lambda lit: (len(cone(gates, n, lit)), lit)) & ~1
    zero, one, _ = gate_cofactors(builder, root, cut)
    if max(len(cone(gates, n, lit)) for lit in (zero, one)) >= len(live):
        return None

    # This third query binds the independently checked cofactors to the
    # original comparison, even if choosing or constructing the cut is faulty.
    cover = builder.land(root, builder.lor(zero, one) ^ 1)
    graph = builder.encode([root, zero, one, cover]).hex()
    split = folder / 'cofactors'
    split.mkdir()

    def screen(item):
        label, lit = item
        here = split / label
        here.mkdir()
        cnf, nodes = dimacs(gates, n, lit)
        (here / 'mismatch.cnf').write_text(cnf)
        (here / 'graph.hex').write_text(graph)
        (here / 'nodes').write_text(' '.join(str(v - n - 1) for v in nodes))
        verdict = run_solver(solver, checker, here, max(seconds, 30), 64, conflicts)
        receipt = dict(root=lit, status=verdict, live_nodes=len(nodes))
        receipt.update(identity or {})
        save(here / 'receipt.json', receipt)
        return label, verdict

    with ThreadPoolExecutor(max_workers=2) as pool:
        checks = dict(pool.map(screen, (('zero', zero), ('one', one))))
    if all(verdict == 'rup_checked' for verdict in checks.values()):
        label, verdict = screen(('cover', cover))
        checks[label] = verdict
    return dict(cut=cut, roots=dict(zero=zero, one=one, cover=cover), checks=checks)


def run_edge(n,g,columns,s,d,folder,rewriter,solver,checker,seconds,max_width,conflicts=0,identity=None):
    folder.mkdir(parents=True)
    t=delta(s,d,columns)
    D=1<<(d.cut-s.cut)
    lim=(d.width+1)*D-s.width
    recovered = None
    for group in carry_groups(n, g, s, d):
        recovered = recover_group_expression(n, g, t, group, rewriter)
        if recovered is not None:
            break
    states={}
    for side,threshold in [('lower',0),('upper',lim)]:
        lo,hi=bounds(t)
        a,tr=t,()
        yes=lo>=threshold if side=='lower' else hi<threshold
        scale, pins, required = 1, (), ()
        if not yes:
            if recovered is None:
                a,tr=rewriter.limit(t,threshold,side,width=max_width,max_scale=2*D)
                rewriter.recheck(n,g,t,a,tr)
            else:
                a, scale, tr, pins, required = recovered
            lo,hi=bounds(a)
            yes=lo>=threshold if side=='lower' else hi<threshold
        here=folder/side;here.mkdir()
        trace=dict(source=s.encode(),dest=d.encode(),denominator=D,
                   side=side,threshold=threshold,initial=sorted(t.items()),
                   reduced=sorted(a.items()),bounds=[lo,hi],rewrites=tr)
        if scale != 1:
            trace['rewrite_scale'] = scale
        if yes:
            phase='arithmetic_screen_checked'
        else:
            b,root,query=local_threshold(n,g,a,threshold,side)
            (here/'graph.hex').write_text(b.encode([root]).hex())
            def solve(stops, required=()):
                cnf, live = dimacs(b.gates, n, root, stops, required)
                (here/'mismatch.cnf').write_text(cnf)
                (here/'nodes').write_text(' '.join(str(v-n-1) for v in live))
                return run_solver(solver, checker, here, seconds, 48, conflicts), live
            phase,live=solve(pins, required)
            if pins and phase != 'rup_checked':
                phase,live=solve(())
            trace.update(query=query,live_nodes=len(live))
            if phase in ('timeout', 'solver_no_verdict'):
                split = try_carry_cofactors(b, root, live, s, d, here, solver, checker, seconds, conflicts, identity)
                if split is not None:
                    trace['cofactor_split'] = split
                    if split['checks'].get('cover') == 'rup_checked':
                        phase = 'rup_checked'
        states[side]=phase
        receipt=dict(trace,status=phase)
        receipt.update(identity or {})
        save(here/'receipt.json',receipt)
    accept={'rup_checked','arithmetic_screen_checked'}
    ok=all(x in accept for x in states.values())
    receipt={'status':'cert_screen_pass' if ok else 'unclosed','checks':states,
             'source':s.encode(),'dest':d.encode()}
    receipt.update(identity or {})
    save(folder/'receipt.json',receipt)
    return ok, states

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('raw',type=Path);p.add_argument('frontier',type=Path);p.add_argument('roster',type=Path)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--solver',type=Path,required=True)
    p.add_argument('--checker',type=Path,default=HERE/'screen_rup.py')
    p.add_argument('--extra-affine',type=Path,nargs='*',default=[])
    p.add_argument('--seconds',type=int,default=12);p.add_argument('--beam',type=int,default=16)
    p.add_argument('--conflicts',type=int,default=5000000,
                   help='cap CaDiCaL conflicts per query instead of time (0 = use AFFINITY_ENGINE_CONFLICTS or time); default 5000000')
    p.add_argument('--max-window',type=int,default=MAX_EDGE_WINDOW,
                   help='maximum span when no carry group is recognized')
    p.add_argument('--jobs',type=int,default=4)
    p.add_argument('--allow-relaxed-window',action='store_true',
                   help='allow refinement-sized windows into derived unit intervals')
    p.add_argument('--extend',action='store_true',help='append new checks to an existing screened carry index')
    p.add_argument('--exclude-cut',type=int,nargs='*',default=[],
                   help='target cuts to defer to a later pass (e.g. the expensive final bit, '
                        'which a nearby terminal can usually screen instead)')
    a=p.parse_args()
    if a.conflicts < 0:
        p.error('--conflicts must be nonnegative')
    try:
        conflict_limit()
    except ValueError as exc:
        p.error(str(exc))
    manifest=json.loads(a.roster.read_text())
    sha=hashlib.sha256(a.raw.read_bytes()).hexdigest()
    if manifest['input_sha256']!=sha: p.error('roster does not match original')
    n0,g0,_=read(a.raw)
    n,g,_=read(a.frontier/'augmented.aig')
    if n!=n0 or g[:len(g0)]!=g0: p.error('augmented graph does not extend the original graph')
    data=json.loads((a.frontier/'weighted-frontiers.json').read_text())
    summary=json.loads((a.frontier/'summary.json').read_text())
    identity={k:summary[k] for k in ('raw_sha256','spec_sha256','spec_version') if k in summary}
    if not a.extend:
        a.out.mkdir(parents=True,exist_ok=False)
    rows=[json.loads(l) for f in [a.frontier/'affine.jsonl',*a.extra_affine] for l in f.read_text().splitlines() if l]
    rw=Rewriter(rows)
    start=Carry(0,0,0,())
    latest={start:None}
    seen=[]
    if a.extend:
        previous=json.loads((a.out/'index.json').read_text())
        if previous['original_sha256']!=sha:
            p.error('carry index does not match original')
        if spec_identity(previous)!=spec_identity(identity):
            p.error('carry index was built for a different specification')
        latest.update((Carry.from_record(dict(s,bracket_only=s['width'])),s['path'])
                      for s in previous['verified_up_to_screen_only'])
        seen=previous['attempts']
    attempted={(Carry.from_record(dict(x['base'],bracket_only=x['base']['width'])),
                Carry.from_record(dict(x['target'],bracket_only=x['target']['width']))) for x in seen}
    batch=len(seen)
    candidates=sorted({Carry.from_record(x) for x in manifest['exact']+manifest['interval']},
                      key=lambda x:(x.cut,x.width,x.offset,x.terms))
    relaxed={Carry.from_record(x) for x in manifest['interval'] if x.get('relaxed_from_exact')}
    def record():
        save(a.out/'index.json',{'original_sha256':sha,**identity,'verified_up_to_screen_only':
                    [dict(x.encode(),path=latest[x]) for x in latest],'attempts':seen,
                    'qualification':'carry arithmetic/RUP screening only; not Lean'})
    record()
    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        for j,target in enumerate(candidates):
            if a.extend and target in latest:
                continue
            if target.cut in a.exclude_cut:
                continue
            window = max(a.max_window, MAX_REFINEMENT_WINDOW) if a.allow_relaxed_window and target in relaxed else a.max_window
            eligible = [(x, next(carry_groups(n, g, x, target), None)) for x in latest
                        if 0 < target.cut - x.cut <= max(window, MAX_GROUP_WINDOW)
                        and (x,target) not in attempted]
            opts=sorted(((x, group) for x, group in eligible if group or target.cut - x.cut <= window),
                        key=lambda item:(item[1] is None, target.cut-item[0].cut+item[0].width*3,
                                         item[0].width, -item[0].cut, item[0].terms))[:a.jobs]
            # Try the single most-preferred (shortest, otherwise group-backed)
            # predecessor first; only fall back to the rest if it fails. This
            # avoids blocking on a hard long edge when a short one already
            # closes the target.
            batches = (opts[:1], opts[1:])
            k = 0
            for options in batches:
                items=[]
                for lo,_ in options:
                    name=f'cut{target.cut}-{j}-via{lo.cut}-{k}'
                    k += 1
                    if a.extend:
                        name=f'extend-{batch}-{name}'
                    folder=a.out/name
                    fut=pool.submit(run_edge,n,g,data['after'],lo,target,folder,rw,a.solver.resolve(),
                                    a.checker.resolve(),a.seconds,a.beam,a.conflicts,identity)
                    items.append((lo,folder,fut))
                for lower,folder,fut in items:
                    ok,states=fut.result()
                    seen.append({'base':lower.encode(),'target':target.encode(),'checks':states,'path':folder.name,
                                 'status':'screened' if ok else 'unclosed'})
                    if ok and target not in latest:
                        latest[target]=folder.name
                if target in latest:
                    break
            record()
            print(f'cut {target.cut} width {target.width} accepted {target in latest}',flush=True)

if __name__=='__main__':
    main()
