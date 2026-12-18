"""No-hint Booth-feature splicing with proof-producing, bounded group screening."""
import argparse,json,hashlib,subprocess
from pathlib import Path
from collections import Counter,defaultdict
from aigio import Builder,read
from booth_candidates import selectors,cnf,signed_eval,samples
from partial_product_model import (STRIDE, row_count, row_width, row_layout, row_geometry,
                                   cross_term_row)
from input_spec import (legacy_unsigned, mac_unsigned, operand_roles, pack_operand_inputs,
                        load_input_spec, proof_identity, signed_addend_terms)
from solver_budget import budget_args, hang_seconds
import nocert

def operand_layout(spec,swap_operands=False):
    return operand_roles(spec,swap_operands)

def apply_repairs(b, repairs):
    """Certified two-literal repairs for slots without an existing node.

    Built on ``b`` right after the raw gates so the repaired literals keep the
    ids the peeling trace and the frontier both use (``Builder`` dedups through
    ``canon``). Shared by the frontier builder, ``column_peel`` and the Lean row
    emitter."""
    repaired = {}
    valid = {(j, k) for gr in repairs['group_records'] if gr['status'] == 'exact_RUP'
             for j, k, _, _ in gr['group']}
    for item in repairs['candidates']:
        j, k = item['row'], item['slot']
        if (j, k) not in valid:
            continue
        kind, *ls = item['choice']
        if kind == 'wire':
            lit = ls[0]
        elif kind == 'xor':
            lit = b.lxor(*ls)
        else:
            raise ValueError(f'Unsupported recertified expression {kind}')
        repaired[j, k] = lit
    return repaired

def make_rows(b,spec,swap_operands=False,math_sign_rows=(),model='radix8'):
    recoder,data=operand_roles(spec,swap_operands)
    na,nb=recoder.width,data.width
    W=row_width(model,nb)
    x=[data.pu_literal(i) if i<nb else 0 for i in range(W)]
    if model=='simple':
        rows=[(0,[b.land(recoder.pu_literal(j),l) for l in x]) for j in range(na)]
        # Decision A-1: keep the unsigned AND rows and append the sign-correction
        # rows. A correction row is a magnitude word gated by the operand sign
        # (``σ ∧ m_k``) and then flipped by ``σ``; the row value is ``-σ M``, the
        # exact ``bit_inverted_control`` algebra. The recoder sign corrects the
        # data word at shift ``na`` and the data sign corrects the recoder word at
        # shift ``nb`` (signedness follows the logical operand, not the physical
        # recoder/data role, so a swap exchanges the two rows).
        if recoder.signed:
            sigma=recoder.pu_literal(na-1)
            mag=[b.land(sigma,data.pu_literal(k)) for k in range(nb)]
            rows.append((sigma,[b.lxor(l,sigma) for l in mag]))
        if data.signed:
            sigma=data.pu_literal(nb-1)
            mag=[b.land(sigma,recoder.pu_literal(k)) for k in range(na)]
            rows.append((sigma,[b.lxor(l,sigma) for l in mag]))
        if cross_term_row(spec):
            # Positive single-bit cross row q = a.MSB ∧ b.MSB, appended after
            # every legacy row. It restores 2^(na+nb) s_a s_b, which survives a
            # result wider than na+nb. Its AND semantics is a fresh gate here,
            # bound later by the row-local truth check (never by Python booleans).
            rows.append((0,[b.land(recoder.pu_literal(na-1),data.pu_literal(nb-1))]))
        return rows
    stride=STRIDE[model]
    x2=[0]+x[:-1];x4=[0,0]+x[:-2]
    if stride==1: words=(x,)
    elif model=='radix8': words=(x,x2,b.ripple(zip(x,x2)),x4)
    else: words=(x,x2)
    rows=[]
    for j in range(row_count(model,na)):
        select,negative=selectors(b,recoder,j,stride)
        if j in math_sign_rows:
            negative=0
            for digit in range(-len(words),0):
                negative=b.lor(negative,select[digit])
        mag=[0]*W
        for weight,word in enumerate(words,1):
            pred=b.lor(select[weight],select[-weight])
            mag=[b.lor(old,b.land(pred,l)) for old,l in zip(mag,word)]
        rows.append((negative,[b.lxor(l,negative) for l in mag]))
    if data.signed:
        # Signed Booth: the recoder sign is handled by the MSB-extended controls,
        # but the data sign still contributes ``-s_b 2^nb A_u`` as a correction row
        # whose magnitude is the zero-extended recoder word.
        sigma=data.pu_literal(nb-1)
        mag=[b.land(sigma,recoder.pu_literal(k)) for k in range(na)]
        rows.append((sigma,[b.lxor(l,sigma) for l in mag]))
    if cross_term_row(spec):
        # Booth does not auto-include the cross term: the MSB-extended controls
        # only give ``S_recoder``; the data correction gives ``-2^nb s_b U_a``.
        # The surviving ``2^(na+nb) s_recoder s_data`` is still needed here.
        rows.append((0,[b.land(recoder.pu_literal(na-1),data.pu_literal(nb-1))]))
    return rows

def reference(b,spec,rows,bound,alts,model='radix8',swap_operands=False,extra_terms=()):
    heap=[[]for _ in range(bound+1)]
    shifts=row_layout(model,spec,swap_operands)
    for j,(sign,bits) in enumerate(rows):
        shift=shifts[j]
        if shift>=bound:continue
        sign=alts.get((j,-1),sign)
        if sign:heap[shift].append(sign)
        # Per-row magnitude width: signed ``simple`` correction rows are narrower
        # or wider than the AND rows, so the sign extension starts at ``len(bits)``
        # rather than a single global ``row_width``.
        W=len(bits)
        for k in range(bound-shift):
            l = alts.get((j,k),bits[k]) if k<W else sign
            if l:heap[shift+k].append(l)
    # Standalone addend / extra linear tokens join the product reference; used by
    # the signed-MAC diagnostic where the addend carries a signed weight.
    for col,lit in extra_terms:
        if lit and 0<=col<bound:
            heap[col].append(lit)
    for j in range(bound):
        h=heap[j]
        while len(h)>2:
            a,c,d=h.pop(),h.pop(),h.pop()
            s,k=b.full_adder(a,c,d)
            if s:h.append(s)
            if k:heap[j+1].append(k)
    return b.ripple(tuple((h+[0,0])[:2]) for h in heap[:bound])

def parity_vector(spec,p,size=None):
    if isinstance(spec,tuple):
        spec=legacy_unsigned(spec[0],spec[1],0,0)
    if size is None:
        indices=spec.pi_indices()
        size=indices[-1]+1 if indices else 0
    return pack_operand_inputs(spec,p,size)

def solve_group(b,n,group,out,solver,checker,budget,conflicts=0):
    root=0
    for item in group:root=b.lor(root,b.lxor(item[2],item[3]))
    out.mkdir(parents=True,exist_ok=True)
    c=out/'mismatch.cnf';proof=out/'proof.lrat'
    cnf(n,b.gates,root,c)
    extra=budget_args(conflicts);wall=hang_seconds(conflicts,budget)
    tail=[*extra,str(c)] if nocert.enabled() else ['--lrat','--no-binary',*extra,str(c),str(proof)]
    r=None
    try:
        with (out/'solve.log').open('w') as log:
            r=subprocess.run([str(solver),*tail],timeout=wall,stdout=log,stderr=subprocess.STDOUT)
    except subprocess.TimeoutExpired:
        return 'timeout',root,[]
    if r.returncode==20:
        if nocert.enabled():return 'exact_RUP',root,[]
        with proof.open('rb') as f:
            z=subprocess.run([str(checker),str(c)],stdin=f,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=25)
        (out/'check.log').write_text(z.stdout)
        if z.returncode==0:return 'exact_RUP',root,[]
        return 'certificate_rejected',root,[]
    if r.returncode!=10:return 'solver_failed',root,[]
    p=set()
    for line in (out/'solve.log').read_text().splitlines():
        if line.startswith('v '):p.update(int(x) for x in line.split()[1:])
    def lit(x):return (x//2+1 in p)^bool(x&1)
    rejected=[(j,k) for j,k,a,r in group if lit(a)!=lit(r)]
    return 'SAT',root,rejected

def run():
    p=argparse.ArgumentParser()
    p.add_argument('aig',type=Path);p.add_argument('candidates',type=Path)
    p.add_argument('--input-spec',type=Path)
    p.add_argument('--a-width',type=int);p.add_argument('--b-width',type=int)
    p.add_argument('--c-width',type=int,help='addend width for R = A*B + C (default: none)')
    p.add_argument('--solver',type=Path,required=True);p.add_argument('--rup-checker',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--output-index',type=int)
    p.add_argument('--product-bit',type=int);p.add_argument('--group-budget',type=int,default=8)
    p.add_argument('--conflicts',type=int,default=None,
                   help='cap CaDiCaL conflicts per query instead of time (0 = use AFFINITY_ENGINE_CONFLICTS; else time)')
    p.add_argument('--top-budget',type=int,default=30);p.add_argument('--groups',type=int,default=64)
    a=p.parse_args()
    n,G,O=read(a.aig)
    if a.input_spec:
        spec=load_input_spec(a.input_spec).validate(pi_count=n)
    else:
        if a.a_width is None or a.b_width is None or a.product_bit is None:
            p.error('pass --input-spec or --a-width, --b-width and --product-bit')
        na_w,nb_w,nc_w=a.a_width,a.b_width,a.c_width or 0
        if na_w+nb_w+nc_w!=n:
            p.error('operand widths disagree with the AIG input count')
        order=0 if a.output_index is None else a.output_index
        spec=(mac_unsigned(na_w,nb_w,nc_w,a.product_bit,order) if nc_w
              else legacy_unsigned(na_w,nb_w,a.product_bit,order))
    a.product_bit=spec.result_bit;a.output_index=spec.output_index
    na,nb=spec.a.width,spec.b.width;nc=spec.c.width if spec.c else 0
    digest=hashlib.sha256(a.aig.read_bytes()).hexdigest()
    cand=json.loads(a.candidates.read_text())
    assert cand['original_sha256']==digest and cand['outputs']==O
    model_name=cand.get('model','radix8')
    stride=STRIDE[model_name]
    b=Builder(n);b.gates=G[:];b.canon={g:2*(n+i+1)for i,g in enumerate(G)}
    grouped=defaultdict(list)
    models={}
    for swapped,features in [(False,cand['candidates']),(True,cand.get('swapped_candidates',[]))]:
        recoder,_=operand_layout(spec,swapped)
        recoder_width=recoder.width
        shifts=row_layout(model_name,spec,swapped)
        for math_sign in (False,True):
            models[swapped,math_sign]=make_rows(b,spec,swapped,
                range(len(shifts)) if math_sign else (),model_name)
        for c in features:
            feature=c['feature']
            if feature[0]!='row':
                continue
            _,j,kind,k=feature
            if shifts[j]+max(k,0)>a.product_bit:
                continue
            lit=c['literal']
            if kind in ('bit_inverted_control','bit_inverted_math'):
                math_sign=kind=='bit_inverted_math'
                grouped[swapped,j,math_sign].append((j,k,lit,models[swapped,math_sign][j][1][k]))
            elif kind=='sign_math':
                grouped[swapped,j,True].append((j,-1,lit,models[swapped,True][j][0]))

    # Screen the hypotheses independently. A feature contributes to the
    # chosen representation only after its group passes the LRAT checker.
    work=sorted(grouped.items(),key=lambda item:(-len(item[1]),item[0]))
    checked=defaultdict(list)
    matches=Counter()
    trials=0
    a.out.mkdir(exist_ok=True,parents=True)
    while work and trials<a.groups:
        model,g=work.pop(0);trials+=1
        d=a.out/'row-groups'/str(trials)
        status,z,bad=solve_group(b,n,g,d,a.solver,a.rup_checker,a.group_budget,a.conflicts)
        checked[model].append(dict(row=model[1],group=g,root=z,status=status,
                                   refused=bad,path=str(d.relative_to(a.out))))
        if status=='exact_RUP':
            matches[model]+=sum(k>=0 for _,k,_,_ in g)
        elif status=='SAT' and bad:
            left=[c for c in g if c[:2] not in bad]
            if left:work.append((model,left))
        elif len(g)>1 and status in ('timeout','SAT'):
            mid=len(g)//2;work.extend([(model,g[:mid]),(model,g[mid:])])

    def best_rows(swapped):
        recoder,_=operand_layout(spec,swapped)
        recoder_width=recoder.width
        return [(swapped,j,(matches[swapped,j,True],any(e["status"]=="exact_RUP" for e in checked[swapped,j,True]))>(matches[swapped,j,False],False))
                for j in range(len(row_layout(model_name,spec,swapped)))]

    choices=[best_rows(swapped) for swapped in (False,True)]
    winning=max(choices,key=lambda ms:sum(matches[m] for m in ms))
    swapped=winning[0][0]
    math_rows=[j for _,j,math_sign in winning if math_sign]
    logs=[log for model in winning for log in checked[model]]
    accepted={(j,k):lit for log in logs if log['status']=='exact_RUP' for j,k,lit,_ in log['group']}
    rows=[models[swapped,math_sign][j] for _,j,math_sign in winning]
    pref=reference(b,spec,rows,a.product_bit+1,accepted,model_name,swapped)
    ref=pref[a.product_bit]
    # The retained bit is A*B+C, so the top-level diagnostic must compare it
    # against A*B+C, not the A*B reference alone: add the C input word with a
    # ripple carry up to the retained column (product bits above A+B are zero).
    if nc:
        if spec.c.signed:
            # Signed C contributes S_c = U_c - 2^nc s_c through the shared token
            # list, so the diagnostic reference is the true signed MAC, not a
            # silent unsigned addend.
            diagnostic_ref=reference(b,spec,rows,a.product_bit+1,accepted,model_name,swapped,
                                     extra_terms=signed_addend_terms(spec,a.product_bit+1))[a.product_bit]
        else:
            carry=0; top=0
            for k in range(a.product_bit+1):
                s,k0=b.full_adder(pref[k], spec.c.pu_literal(k) if k<nc else 0, carry)
                carry=k0; top=s
            diagnostic_ref=top
    else:
        diagnostic_ref=ref
    # ``ref`` is the product reference; the simulation still drives every circuit
    # input (including C) so the netlist gates that consume C are evaluated.
    P=samples(spec,640,0x14B8ED,n)
    mask=(1<<len(P))-1
    vv=signed_eval(n,b.gates,parity_vector(spec,P,n),mask)
    exp=sum((((x*y)>>a.product_bit)&1)<<k for k,(x,y,*_) in enumerate(P))
    assert vv[ref//2]^(mask if ref&1 else 0)==exp, "spliced reference failed independent multiplication simulation"
    if nc:
        exp_c=sum((((x*y+z)>>a.product_bit)&1)<<k for k,(x,y,z,*_) in enumerate(P))
        assert vv[diagnostic_ref//2]^(mask if diagnostic_ref&1 else 0)==exp_c, "A*B+C top reference failed independent simulation"
    bad=b.lxor(O[a.output_index],diagnostic_ref)
    cnf(n,b.gates,bad,a.out/'top-mismatch.cnf')
    (a.out/'combined.aig').write_bytes(b.encode([O[a.output_index],ref,bad]+[e['root']for e in logs]))
    top='not_run'
    if a.top_budget:
        extra=budget_args(a.conflicts);wall=hang_seconds(a.conflicts,a.top_budget)
        with (a.out/'top-solve.log').open('w') as log:
            try:
                rc=subprocess.run([str(a.solver),*extra,str(a.out/'top-mismatch.cnf')],timeout=wall,stdout=log,stderr=subprocess.STDOUT).returncode
                top='UNSAT_solver_only' if rc==20 else ('SAT'if rc==10 else 'solver_failed')
            except subprocess.TimeoutExpired:top='timeout'
    report=dict(original_sha256=digest,input_widths=[na,nb],**({'c_width':nc} if nc else {}),original_output=O[a.output_index],product_bit=a.product_bit,
                output_index=a.output_index,
                references_spliced=sum(k>=0 for _,k in accepted),
                original_row_matches=sum(sum(k>=0 for _,k,_,_ in grouped[m]) for m in winning),
                swap_operands=swapped,math_sign_rows=math_rows,
                model=model_name,model_coverage=cand.get('model_coverage',{}),
                model_scores=[sum(matches[m] for m in ms) for ms in choices],
                signs=[accepted.get((j,-1),s) for j,(s,_) in enumerate(rows)],group_records=logs,
                reference_simulation=640, top_reference=('A*B+C' if nc else 'A*B'), top_status=top,
                spec=spec.obj(),**proof_identity(digest,spec))
    (a.out/'summary.json').write_text(json.dumps(report,indent=2)+'\n')
    print({k:report[k]for k in ('references_spliced','original_row_matches','reference_simulation','top_status')})
    print('exact groups',Counter(x['status'] for x in logs))

if __name__=='__main__':run()
