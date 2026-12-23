#!/usr/bin/env python3
"""Single entrypoint: external search, generated Lean sources, kernel gate.

Prove a selected retained output of an unsigned A × B multiplier.
"""
import argparse,json,os,shutil,subprocess,sys
from glob import glob
from hashlib import sha256
from pathlib import Path
from aigio import read
from partial_product_model import MODELS
from input_spec import (legacy_unsigned, mac_unsigned, signed_mult, mac_signed, proof_identity,
                        identity_matches, status_identity_matches, load_input_spec,
                        fixed_unsigned, fixed_signed,
                        apply_fixed_bits, InputSpec, operand_is_contiguous)
from assumed_spec import AssumedSpec, forced_pi_values, load_assumed_spec
from cofactor import cofactor_aig_bytes
import nocert
import module_prefix as mp
HERE=Path(__file__).resolve().parent
REPO=HERE.parent

def command(file,*args,check=True):
    return subprocess.run([sys.executable,str(HERE/file),*(str(x)for x in args)],check=check)

def _tool(name,env):
    if os.environ.get(env):return Path(os.environ[env])
    w=shutil.which(name)
    return Path(w) if w else None

def reject_unsupported_signed(p,signed_a,signed_b,has_c,sparse=False,no_cert=False,signed_c=False,
                              a_width=None,b_width=None,result_width=None):
    """Parse-time guard for signed specifications, keyed on the full operand triple.

    Signedness is detected across every operand, including the addend ``C`` (which
    has its own ``signed`` flag and no CLI operand-edge flag), so a C-only signed
    spec is recognised instead of being treated as unsigned.  Every signed
    combination that once had to be rejected here is now certified by the signed
    P2/P3 Lean flow -- signed ``C``, signed MAC (whose cross term ``2^(a+b) s_a s_b``
    survives a wider result), signed sparse/fixed layouts and a signed wide
    product -- so this guard currently rejects nothing and returns immediately.

    It is kept as the single, deliberately central place to re-introduce a
    parse-time rejection should a signed combination stop being justifiable, and
    all callers keep routing every signed specification through it.  It must
    never be bypassed by ``--no-cert``.
    """
    return

def request_signedness(request):
    """The ``(a, b, c)`` signedness triple of a resolved request (absent C -> False)."""
    return (request.a.signed, request.b.signed,
            bool(request.c is not None and request.c.signed))

def legacy_resume_rejects_signed(saved, signed_a, signed_b, signed_c):
    """True when a legacy (no embedded spec) receipt is resumed with signedness flags.

    A legacy receipt was produced by the old unsigned pipeline and carries no
    specification identity; supplying ``--signed-*`` would build the request from
    the flags and re-point the (still unsigned) proof at signed semantics, so it
    must be refused.
    """
    return 'spec' not in saved and bool(signed_a or signed_b or signed_c)

def proof_spec_from_floor(floor):
    """The specification ``prepare_lean`` will actually emit from a search summary.

    A modern summary embeds the resolved ``spec``; a legacy summary has only the
    old width/bit fields and is reconstructed unsigned by ``prepare_lean``.
    Comparing this with the request before an ``audited`` status is written
    catches a legacy receipt that was silently upgraded to a different
    signedness (the request would claim signed while the emitted proof is
    unsigned).
    """
    if 'spec' in floor:
        return InputSpec.from_obj(floor['spec'])
    na,nb=floor['input_widths']
    nc=floor.get('c_width',0)
    bit,order=floor['product_bit'],floor['output_index']
    return mac_unsigned(na,nb,nc,bit,order) if nc else legacy_unsigned(na,nb,bit,order)

def signedness_flags_conflict(request, signed_a, signed_b, signed_c):
    """True when CLI signedness flags contradict the resolved request.

    The request is fixed by ``--input-spec`` or by a resumed receipt, which
    already encode every operand's signedness including the addend C.  Once *any*
    ``--signed-a``/``--signed-b``/``--signed-c`` flag is supplied it must describe
    the whole operand triple exactly, so a flag that disagrees (including the
    addend C, which the pre-M4 resume path silently ignored) is rejected before
    any rebuild directory is created.  Supplying no flag leaves the request
    authoritative.
    """
    if not (signed_a or signed_b or signed_c):
        return False
    return request_signedness(request) != (bool(signed_a), bool(signed_b), bool(signed_c))

def resolve_tools(a,p):
    """Fill solver / affine extractor / lean / lean-paths from env and the bundle."""
    if a.solver is None:
        a.solver=_tool('cadical','CADICAL')
    if a.solver is None:
        p.error('set CADICAL or --solver to the CaDiCaL executable')
    if a.affine_extractor is None:
        a.affine_extractor=REPO/'affine-extract'
    if not a.affine_extractor.exists():
        build=REPO/'scripts'/'build_affine.sh'
        if build.exists():
            subprocess.run([str(build)],cwd=str(REPO),check=True)
    if not a.affine_extractor.exists():
        p.error(f'cannot find or build the affine extractor at {a.affine_extractor}')
    if a.no_cert:
        return
    if a.lean is None:
        a.lean=_tool('lean','LEAN')
    if a.lean is None:
        p.error('set LEAN or --lean to the Lean executable, or pass --no-cert')
    if not a.lean_path:
        lake=Path(os.environ['PAC_SAT_LEAN_DIR']) if os.environ.get('PAC_SAT_LEAN_DIR') else REPO/'toolchain'
        core=lake/'.lake/build/lib/lean'
        if not (core/'PacSat.olean').exists():
            p.error(f'build the bundled toolchain first: (cd {lake} && lake build), or set PAC_SAT_LEAN_DIR')
        a.lean_path=[REPO/'lean-foundation',core]+sorted(Path(x) for x in glob(str(lake/'.lake/packages/*/.lake/build/lib/lean')))

def run_assumed(a,p,P,raw_sha,request,d,search_out,jobs,order,geometry,cw,n,raw_gates,outputs):
    """Scenario B front end: cofactor the assumed inputs, then search the cofactor.

    The assumed primary inputs stay free in the raw AIG but are tied to constants
    in the cofactor graph, whose original gate prefix is preserved so the
    conditional conclusion can be carried back by ``prefixDenote``.  The cofactor
    is searched with the existing unconditional pipeline; in certified mode the
    one transfer query ``good ∧ (origPO ⊕ cofPO)`` and the composed
    ``multAssuming`` theorem are produced by ``prepare_lean_assumed.py``.
    """
    na,nb,nc,target=geometry
    if not a.no_cert:
        if not all(operand_is_contiguous(op) for op in request.operands()):
            p.error('the scenario B certificate needs contiguous base operand layouts; rerun with --no-cert')
    try:
        values=forced_pi_values(request,a.assume)
        cofactor_spec=apply_fixed_bits(request,a.assume)
    except ValueError as exc:
        p.error(str(exc))
    cofactor_spec.validate(pi_count=n)
    cof_dir=d/'cofactor'
    if a.resume_lean:
        if a.no_cert:
            p.error('--resume-lean does not support --no-cert')
        if not (cof_dir/'assumption.json').is_file() or not (cof_dir/'cofactor.aig').is_file():
            p.error('there is no completed scenario B run to resume; see the output directory')
        saved=load_assumed_spec(cof_dir/'assumption.json')
        cof_sha=sha256((cof_dir/'cofactor.aig').read_bytes()).hexdigest()
        assumed=AssumedSpec(request,a.assume,raw_sha,cof_sha)
        if saved.raw_sha256!=raw_sha or saved.assumption_sha256()!=assumed.assumption_sha256():
            p.error('the --assume flags do not match the saved search (a different assumption was proven)')
        if saved.cofactor_sha256!=cof_sha:
            p.error('the saved cofactor AIG has changed since the proof was produced')
        cached_spec=cof_dir/'input-spec.json'
        if not cached_spec.is_file() or load_input_spec(cached_spec).canonical_json()!=cofactor_spec.canonical_json():
            p.error('the saved cofactor specification has changed since the proof was produced')
        evidence=json.loads((search_out/'status.json').read_text())
        # A resumed conditional run must re-check the *cofactor search* identity
        # exactly as a fresh run does (lines below): the cofactor search status is
        # the arithmetic evidence the conditional transfer is built on, so a
        # zeroed/edited sha256/raw_sha256/spec_sha256 in the saved status must be
        # refused rather than trusted just because a completed run exists on disk.
        # A status is a modern document: it must carry the complete proof-identity
        # triple, so deleting ``spec``/``spec_sha256``/``spec_version`` (or
        # ``raw_sha256``) must not fall back to the legacy branch or to the
        # generic ``sha256`` field.
        if evidence['sha256']!=cof_sha:
            p.error('the saved cofactor search was not linked to the generated cofactor AIG')
        if not status_identity_matches(evidence,cof_sha,cofactor_spec):
            p.error('the saved cofactor search was produced for a different specification')
        cof_terminal=evidence['external_terminal']
    else:
        d.mkdir(exist_ok=False,parents=True);cof_dir.mkdir()
        cof_bytes=cofactor_aig_bytes(n,raw_gates,outputs,values)
        cof_sha=sha256(cof_bytes).hexdigest()
        (cof_dir/'cofactor.aig').write_bytes(cof_bytes)
        cof_spec_path=cof_dir/'input-spec.json'
        cof_spec_path.write_text(cofactor_spec.canonical_json()+'\n')
        assumed=AssumedSpec(request,a.assume,raw_sha,cof_sha)
        (cof_dir/'assumption.json').write_text(assumed.canonical_json()+'\n')
        (d/'input-spec.json').write_text(request.canonical_json()+'\n')
        result=command('run_search.py',cof_dir/'cofactor.aig','--input-spec',cof_spec_path,
                '--solver',a.solver.resolve(),'--affine-extractor',a.affine_extractor.resolve(),'--jobs',jobs,
                '--seconds',a.solver_seconds,'--refine-attempts',a.refine_attempts,'--out',search_out,
                '--recovery-rounds',a.recovery_rounds,'--conflicts',a.conflicts,'--model',a.model,
                '--external-only',check=False)
        if result.returncode and not (search_out/'status.json').is_file():
            result.check_returncode()
        evidence=json.loads((search_out/'status.json').read_text())
        if evidence['sha256']!=cof_sha:
            p.error('the cofactor search was not linked to the generated cofactor AIG')
        if not status_identity_matches(evidence,cof_sha,cofactor_spec):
            p.error('the cofactor search was produced for a different specification')
        cof_terminal=evidence['external_terminal']
    status=dict(scenario='B',sha256=raw_sha,raw_sha256=raw_sha,
                spec=request.obj(),spec_sha256=request.spec_sha256(),
                spec_version=request.spec_version,
                input_widths=[na,nb],product_bit=target,output_index=order,**cw,
                assumption=assumed.obj(),assumption_sha256=assumed.assumption_sha256(),
                cofactor_sha256=cof_sha,
                cofactor=dict(raw_sha256=cof_sha,spec=cofactor_spec.obj(),
                              spec_sha256=cofactor_spec.spec_sha256(),
                              spec_version=cofactor_spec.spec_version),
                cofactor_terminal=cof_terminal,
                external_terminal='conditional_frontend_only',
                cert_mode='none',lean_end_to_end='skipped_no_cert')
    if a.no_cert:
        (d/'status.json').write_text(json.dumps(status,indent=2)+'\n')
        if cof_terminal=='screened':
            print(f'no-cert: scenario B cofactor search closed for PO{order} = result[{target}] under good; '
                  f'the conditional transfer query is skipped.',file=sys.stderr)
            return 0
        reason=evidence.get('terminal_reason',cof_terminal)
        print(f'scenario B cofactor search did not close PO{order} = result[{target}] ({reason}). '
              f'See {search_out}/status.json.',file=sys.stderr)
        return 2
    if cof_terminal!='screened':
        status.update(external_terminal='unclosed')
        (d/'status.json').write_text(json.dumps(status,indent=2)+'\n')
        reason=evidence.get('terminal_reason',cof_terminal)
        print(f'scenario B cofactor search did not close PO{order} = result[{target}] ({reason}). '
              f'See {search_out}/status.json.',file=sys.stderr)
        return 2
    # Certified: one transfer query then the composed conditional theorem.
    from tempfile import mkdtemp
    replay=Path(mkdtemp(prefix='lean-rebuild-',dir=d)) if a.resume_lean else d
    proof=replay/'proof-source'
    command('prepare_lean_assumed.py',a.raw.resolve(),cof_dir/'cofactor.aig',search_out,proof,
            '--assumption',cof_dir/'assumption.json','--solver',a.solver.resolve(),
            '--checker',HERE/'screen_rup.py','--output-index',order,'--conflicts',a.conflicts,
            *(['--module-prefix',P] if P else []))
    m=json.loads((mp.prefixed_dir(proof,P)/'build-manifest.json').read_text())
    paths=[z for q in a.lean_path for z in ('--lean-path',q.resolve())]
    # The conditional top imports the cofactor's interface-v3 ``End2End``, which
    # references the auditor-owned AEAudit request module for the cofactor spec
    # and the fixed arithmetic support (design §2/§3; D6 §3.4).
    import ae_reference_support
    support=ae_reference_support.materialise(cof_dir/'cofactor.aig',cofactor_spec.obj(),
                                             replay/'ae-reference-support',a.lean,
                                             [p.resolve() for p in a.lean_path],REPO/'audit'/'lean')
    paths += ['--lean-path',str(support)]
    result=command('lean_build_graph.py',m['entry'],'--roots',*m['roots'],'--lean',a.lean.absolute(),
            '--oleans',replay/'oleans','--logs',replay/'lean-audit','--audit',m['audit_theorem'],
            '--jobs',jobs,'--cpus',(a.cpus or 0),'--seconds',a.lean_seconds,'--memory-mib',a.lean_memory_mib,*paths,check=False)
    audit=replay/'lean-audit/index.json'
    if result.returncode not in (0,2) or not audit.is_file():
        result.check_returncode()
    v=json.loads(audit.read_text())
    if not v['independently_audited']:
        status.update(external_terminal='conditional_transfer_unproved',cert_mode='lrat',lean_end_to_end='failed')
        (d/'status.json').write_text(json.dumps(status,indent=2)+'\n')
        print(f'Lean did not complete the conditional audit for PO{order}. See {audit}.',file=sys.stderr)
        return 2
    status.update(external_terminal='screened',cert_mode='lrat',lean_end_to_end='audited',
                  audit_theorem=m['audit_theorem'],lean_audit=str(audit))
    (d/'status.json').write_text(json.dumps(status,indent=2)+'\n')
    print(f'audited: scenario B conditional theorem {m["audit_theorem"]} for PO{order} = result[{target}].',
          file=sys.stderr)
    return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('raw',type=Path);p.add_argument('--solver',type=Path)
    p.add_argument('--affine-extractor',type=Path);p.add_argument('--lean',type=Path)
    p.add_argument('--lean-path',type=Path,action='append',default=[])
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--a-width',type=int,help='width of input operand A (default: 32 for a new search)')
    p.add_argument('--b-width',type=int,help='width of input operand B (default: 32 for a new search)')
    p.add_argument('--c-width',type=int,help='width of the addend C for R = A*B + C (default: none, a plain multiplier)')
    p.add_argument('--input-spec',type=Path,help='canonical InputSpec JSON (fixed or sparse operand layouts)')
    p.add_argument('--fixed',action='append',default=[],metavar='OP:BIT=VAL',
                   help='tie an operand bit to a constant, e.g. --fixed a:0=0 (repeatable)')
    p.add_argument('--assume',action='append',default=[],metavar='OP:BIT=VAL',
                   help='assume an operand primary input is fixed to 0/1 externally, '
                        'e.g. --assume a:0=0 (repeatable); proves good -> PO = result bit. '
                        'May be combined with --fixed on disjoint positions; a position '
                        'tied by both --fixed and --assume is rejected at parse time')
    p.add_argument('--signed-a',action='store_true',
                   help='interpret operand A as a two\'s-complement (signed) word')
    p.add_argument('--signed-b',action='store_true',
                   help='interpret operand B as a two\'s-complement (signed) word')
    p.add_argument('--signed-c',action='store_true',
                   help='interpret the addend C as a two\'s-complement (signed) word')
    p.add_argument('--layout',choices=('keep','compact'),default='keep',
                   help='primary-input layout for --fixed (default: keep the original PI numbering)')
    p.add_argument('--product-bit',type=int,metavar='N',help='product/result bit to prove (default: the top bit)')
    p.add_argument('--output-index',type=int,help='zero-based AIG output index (default: 0)')
    p.add_argument('--jobs',type=int,default=4)
    p.add_argument('--cpus',type=int,default=0,
                   help='confine the whole run (search and Lean) to at most this many CPUs and compile at most this many Lean modules at a time (0 = AFFINITY_ENGINE_CPUS or unlimited)')
    p.add_argument('--solver-seconds',type=int,default=16)
    p.add_argument('--conflicts',type=int,default=5000000,
                   help='cap CaDiCaL conflicts per query instead of a time budget (0 = use AFFINITY_ENGINE_CONFLICTS or time); default 5000000')
    p.add_argument('--refine-attempts',type=int,default=1)
    p.add_argument('--recovery-rounds',type=int,default=4,help='fallback carry-search rounds (0 disables recovery)')
    p.add_argument('--model',choices=('auto',*MODELS),default='auto')
    p.add_argument('--lean-seconds',type=int,default=225)
    p.add_argument('--lean-memory-mib',type=int,default=4160)
    p.add_argument('--resume-lean',action='store_true',help='rebuild Lean in a fresh subdirectory from this run’s own completed search receipts')
    p.add_argument('--no-cert',action='store_true',help='speed-first: trust the SAT solver and skip LRAT proof emission/checking and the Lean certificate/kernel audit')
    mp.add_argument(p)
    a=p.parse_args()
    P=mp.validated(p,a.module_prefix)
    # CPU budget: pin this run's whole process tree and cap worker/module
    # concurrency so the search and the Lean build never exceed the budget.
    cpus=a.cpus or int(os.environ.get('AFFINITY_ENGINE_CPUS','0') or 0)
    if cpus < 0:p.error('--cpus must be nonnegative')
    if cpus: cpus=min(cpus,os.cpu_count() or cpus)
    jobs=min(a.jobs,cpus) if cpus else a.jobs
    if cpus:
        try:
            os.sched_setaffinity(0,set(range(cpus)))
        except (AttributeError,OSError):
            pass
    if a.solver_seconds <= 0:p.error('--solver-seconds must be positive')
    if a.jobs <= 0:p.error('--jobs must be positive')
    if a.recovery_rounds < 0:p.error('--recovery-rounds must be nonnegative')
    if a.a_width is not None and a.a_width <= 0:p.error('--a-width must be positive')
    if a.b_width is not None and a.b_width <= 0:p.error('--b-width must be positive')
    if a.c_width is not None and a.c_width <= 0:p.error('--c-width must be positive')
    # Parse-time signedness guard, before any tool is resolved so an unsupported
    # signed case is rejected up front instead of failing mid-search.
    if a.input_spec:
        try:
            _early=load_input_spec(a.input_spec)
        except ValueError as exc:
            p.error(f'malformed --input-spec: {exc}')
        reject_unsupported_signed(p,_early.a.signed,_early.b.signed,_early.c is not None,
                                  any(not operand_is_contiguous(op) for op in _early.operands()),
                                  signed_c=bool(_early.c and _early.c.signed),
                                  a_width=_early.a.width,b_width=_early.b.width,
                                  result_width=_early.result_width)
    else:
        if a.signed_c and a.c_width is None:
            p.error('--signed-c needs --c-width (a signed addend C must be present)')
        reject_unsupported_signed(p,a.signed_a,a.signed_b,a.c_width is not None, bool(a.fixed),
                                  signed_c=a.signed_c)
    # The fixed+assumed *sparse* layout (``--fixed`` together with ``--assume``) is
    # a deferred capability (docs/M4-final-result.md §6): the cofactor front end
    # cannot carry an external assumption back to a fixed/sparse operand layout, so
    # the entry point rejects the combination at parse time.  This is done before
    # any tool is resolved (no search runs), and it is never bypassed by --no-cert;
    # previously a disjoint ``--fixed a:0=0 --assume b:0=0 --no-cert`` reached
    # execution, closed the cofactor search and silently skipped the transfer, which
    # contradicted the documented deferral.
    if a.fixed and a.assume:
        p.error('--fixed and --assume cannot be combined: the fixed+assumed sparse '
                'layout is deferred and rejected at parse time (see docs/M4-final-result.md)')
    if a.no_cert:
        nocert.enable()
    resolve_tools(a,p)
    raw=a.raw.resolve();d=a.out.resolve()
    raw_sha=sha256(raw.read_bytes()).hexdigest()
    print(f'Proof output: {d}',flush=True)
    if not d.is_relative_to('/tmp'):p.error('use a fresh /tmp output directory for proof source generation')
    search_out=d/'search'
    def make_request(na,nb,nc,bit,order):
        if a.signed_a or a.signed_b or a.signed_c:
            if nc:
                return mac_signed(na,nb,nc,a.signed_a,a.signed_b,bit,order,signed_c=a.signed_c)
            return signed_mult(na,nb,a.signed_a,a.signed_b,bit,order)
        return mac_unsigned(na,nb,nc,bit,order) if nc else legacy_unsigned(na,nb,bit,order)
    if a.resume_lean and not a.assume:
        saved=json.loads((search_out/'frontier/summary.json').read_text())
        if 'spec' in saved:
            request=InputSpec.from_obj(saved['spec'])
        else:
            # A legacy receipt carries no specification identity and was, by
            # definition of the legacy producer, unsigned.  It must never be
            # upgraded by supplying ``--signed-*`` flags: those would only build
            # the request from the flags and re-point the (still unsigned) proof
            # at signed semantics.
            if legacy_resume_rejects_signed(saved,a.signed_a,a.signed_b,a.signed_c):
                p.error('the saved search is a legacy unsigned receipt with no embedded '
                        'specification; it cannot be resumed with --signed-a/--signed-b/'
                        '--signed-c (which cannot upgrade its unsigned proof)')
            na,nb=saved['input_widths']
            nc=saved.get('c_width')
            target=saved['product_bit'];order=saved['output_index']
            request=make_request(na,nb,nc,target,order)
        na,nb=request.a.width,request.b.width
        nc=request.c.width if request.c else None
        target=request.result_bit;order=request.output_index
        # Resume must not silently mix signedness with a receipt of the other
        # signedness, across every operand including the addend C.
        if signedness_flags_conflict(request, a.signed_a, a.signed_b, a.signed_c):
            p.error('the --signed-a/--signed-b/--signed-c flags do not match the saved search specification')
        reject_unsupported_signed(p,request.a.signed,request.b.signed,request.c is not None,
                                  any(not operand_is_contiguous(op) for op in request.operands()),
                                  signed_c=bool(request.c and request.c.signed),
                                  a_width=request.a.width,b_width=request.b.width,
                                  result_width=request.result_width)
        if a.input_spec and load_input_spec(a.input_spec).canonical_json()!=request.canonical_json():
            p.error('the supplied --input-spec does not match the saved search')
        if a.fixed:
            cw_saved=request.c.width if request.c else None
            made=(fixed_signed(na,nb,a.fixed,request.a.signed,request.b.signed,cw_saved,
                               signed_c=bool(request.c and request.c.signed),
                               result_bit=target,output_index=order,layout=a.layout)
                  if request.any_signed()
                  else fixed_unsigned(na,nb,a.fixed,a.c_width,target,order,layout=a.layout))
            if made.canonical_json()!=request.canonical_json():
                p.error('the supplied --fixed does not match the saved search')
        if (a.a_width not in (None,na) or a.b_width not in (None,nb) or
                (a.c_width is not None and a.c_width!=nc) or
                (a.product_bit is not None and a.product_bit!=target) or
                (a.output_index is not None and a.output_index!=order)):
            p.error('operand widths or output selection do not match the saved search')
        if a.model not in ('auto',saved.get('model','radix8')):
            p.error('partial product model does not match the saved search')
        if not identity_matches(saved,raw_sha,request):
            p.error('the saved search was built for a different proof specification')
    else:
        if a.input_spec:
            if (a.a_width is not None or a.b_width is not None or a.c_width is not None
                    or a.product_bit is not None or a.output_index is not None or a.fixed):
                p.error('--input-spec cannot be combined with --a-width/--b-width/--c-width/--product-bit/--output-index/--fixed')
            request=load_input_spec(a.input_spec)
            # The input spec fixes every operand's signedness; a conflicting
            # --signed-a/--signed-b/--signed-c flag must be rejected, not silently
            # ignored (which would run the unsigned construction).
            if signedness_flags_conflict(request, a.signed_a, a.signed_b, a.signed_c):
                p.error('--signed-a/--signed-b/--signed-c conflict with --input-spec '
                        '(the input spec fixes every operand signedness)')
            na,nb=request.a.width,request.b.width
            nc=request.c.width if request.c else None
            target=request.result_bit;order=request.output_index
        elif a.fixed:
            if a.a_width is None or a.b_width is None:
                p.error('--fixed requires explicit --a-width and --b-width')
            na,nb,nc=a.a_width,a.b_width,a.c_width
            top=max(na+nb,nc or 0)+1-1 if nc else na+nb-1
            target=top if a.product_bit is None else a.product_bit
            order=0 if a.output_index is None else a.output_index
            if a.signed_a or a.signed_b or a.signed_c:
                request=fixed_signed(na,nb,a.fixed,a.signed_a,a.signed_b,a.c_width,
                                     signed_c=a.signed_c,result_bit=target,output_index=order,
                                     layout=a.layout)
            else:
                request=fixed_unsigned(na,nb,a.fixed,a.c_width,target,order,layout=a.layout)
        else:
            na=32 if a.a_width is None else a.a_width
            nb=32 if a.b_width is None else a.b_width
            nc=a.c_width
            top=max(na+nb,nc)+1-1 if nc else na+nb-1
            target=top if a.product_bit is None else a.product_bit
            order=0 if a.output_index is None else a.output_index
            request=make_request(na,nb,nc,target,order)
    n,raw_gates,outputs=read(raw)
    try:
        request=request.validate(pi_count=n)
    except ValueError as exc:
        p.error(str(exc))
    cw=({'c_width':nc} if nc else {})
    if a.input_spec or a.fixed:
        if not 0<=order<len(outputs):
            p.error('output index is not present in the AIG')
    elif n!=na+nb+(nc or 0) or not 0<=order<len(outputs):
        p.error(f'expected {na+nb+(nc or 0)} inputs for {na} × {nb}{" + C" if nc else ""} and an output index present in the AIG')
    if not 0<=target<request.result_width:
        p.error(f'result bit must be in 0..{request.result_width-1}')
    if a.assume:
        return run_assumed(a,p,P,raw_sha,request,d,search_out,jobs,order,
                           (na,nb,nc,target),cw,n,raw_gates,outputs)
    if not a.resume_lean:
        d.mkdir(exist_ok=False,parents=True)
        spec_path=d/'input-spec.json'
        spec_path.write_text(request.canonical_json()+'\n')
        result=command('run_search.py',raw,'--input-spec',spec_path,
                '--solver',a.solver.resolve(),'--affine-extractor',a.affine_extractor.resolve(),'--jobs',jobs,
                '--seconds',a.solver_seconds,'--refine-attempts',a.refine_attempts,'--out',search_out,
                '--recovery-rounds',a.recovery_rounds,
                '--conflicts',a.conflicts,
                '--model',a.model,
                '--external-only',check=False)
        if result.returncode and not (search_out/'status.json').is_file():
            result.check_returncode()
    evidence=json.loads((search_out/'status.json').read_text())
    if evidence['sha256']!=raw_sha:
        p.error('the external result was not linked to this raw AIG')
    if not identity_matches(evidence,raw_sha,request):
        p.error('the external result was produced for a different proof specification')
    if (evidence.get('input_widths',[na,nb])!=[na,nb] or
            evidence.get('c_width',nc or None)!=(nc or None) or
            evidence.get('product_bit',target)!=target or evidence.get('output_index',order)!=order):
        p.error('the external result does not match the requested operand widths and output selection')
    if evidence['external_terminal']!='screened':
        if evidence['external_terminal'] in ('unclosed','no_certified_exact_terminal_carry',
                                             'no_exact_carry_in_terminal_window'):
            reason=evidence.get('terminal_reason',evidence['external_terminal'])
            print(f'Proof search did not close PO{order} = product[{target}] ({reason}). '
                  f'See {search_out}/status.json and {search_out}/terminal/result.json.',file=sys.stderr)
            return 2
        if not a.resume_lean:
            result.check_returncode()
        p.error(f'no completed search to resume; see {search_out}/status.json')
    if not a.resume_lean:
        result.check_returncode()
    if a.no_cert:
        # Search closed on solver-trusted screens; no LRAT or Lean is produced.
        evidence['cert_mode']='none'
        evidence['lean_end_to_end']='skipped_no_cert'
        evidence.update(input_widths=[na,nb],product_bit=target,output_index=order,**cw,
                        spec=request.obj(),**proof_identity(raw_sha,request))
        (d/'status.json').write_text(json.dumps(evidence,indent=2)+'\n')
        print(f'no-cert: PO{order} = result[{target}] search closed (solver-trusted); '
              f'no certificate produced.',file=sys.stderr)
        return 0
    # The search gives an index of proved edges; the assembler reads its receipts
    # rather than any saved cut IDs, guard IDs or case-specific proof artifacts.
    if a.resume_lean:
        from tempfile import mkdtemp
        replay=Path(mkdtemp(prefix='lean-rebuild-',dir=d))
    else:
        replay=d
    proof=replay/'proof-source'
    command('prepare_lean.py',raw,search_out,proof,'--solver',a.solver.resolve(),
            *(['--module-prefix',P] if P else []))
    # Re-check the specification the emitter actually produced against the request
    # *before* any audited status is written: a receipt whose proof is unsigned
    # can never be relabelled signed (nor the reverse).
    floor=json.loads((search_out/'frontier/summary.json').read_text())
    if proof_spec_from_floor(floor).canonical_json()!=request.canonical_json():
        p.error('the generated proof specification does not match the request; '
                'this receipt cannot be upgraded to a different signedness or layout')
    m=json.loads((mp.prefixed_dir(proof,P)/'build-manifest.json').read_text())
    paths=[z for q in a.lean_path for z in ('--lean-path',q.resolve())]
    # M5 design §2/§3: the reference (baseline) generator emits interface-v3
    # sources that import the auditor-owned AEAudit semantics and the fixed
    # arithmetic support.  Materialise and compile them into a private
    # LEAN_PATH entry so the frozen reader can audit the v3 entry (D6 §3.4).
    import ae_reference_support
    support=ae_reference_support.materialise(raw,request.obj(),replay/'ae-reference-support',
                                             a.lean,[p.resolve() for p in a.lean_path],REPO/'audit'/'lean')
    paths += ['--lean-path',str(support)]
    result=command('lean_build_graph.py',m['entry'],'--roots',*m['roots'],'--lean',a.lean.absolute(),
            '--oleans',replay/'oleans','--logs',replay/'lean-audit','--audit',m['audit_theorem'],
            '--jobs',jobs,'--cpus',cpus,'--seconds',a.lean_seconds,'--memory-mib',a.lean_memory_mib,*paths,check=False)
    audit=replay/'lean-audit/index.json'
    if result.returncode not in (0,2) or not audit.is_file():
        result.check_returncode()
    v=json.loads(audit.read_text())
    if not v['independently_audited']:
        print(f'Lean did not complete the audit for PO{order} = result[{target}]. See {audit}.',
              file=sys.stderr)
        return 2
    evidence['lean_end_to_end']='audited'
    evidence.update(input_widths=[na,nb],product_bit=target,output_index=order,**cw,
                    spec=request.obj(),**proof_identity(raw_sha,request))
    evidence['audit_theorem']=m['audit_theorem']
    evidence['lean_audit']=str(replay/'lean-audit/index.json')
    (d/'status.json').write_text(json.dumps(evidence,indent=2)+'\n')
    return 0

if __name__=='__main__':raise SystemExit(main())
