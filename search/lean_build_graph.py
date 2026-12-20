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
# The ``#print axioms`` body is a comma-separated list of *displayed* declaration
# names (which may contain Unicode, e.g. ``α``, or a prime, e.g. ``propext'``).
# Each token is kept *verbatim* and must be bound back to an exact environment
# declaration identity before it is trusted: Lean appends a trailing annotation
# ``✝`` (U+271D) to a *private* name, but ``✝`` is also a legal identifier
# character, so a hand-written ``«propext✝»`` prints identically to the annotated
# core axiom ``propext`` (the re-audit's B3).  Stripping an arbitrary trailing
# ``✝`` would therefore accept that axiom as the core one; the binding instead
# uses the exact environment names ``Lean.collectAxioms`` reports, and any token
# that does not resolve to exactly one of them (or any environment axiom with no
# token) refuses the audit.
AXIOM_MARKER='✝'
DEFAULT_AXIOM_POLICY={
    'policy_version':1,
    'core_axioms':['propext','Classical.choice','Quot.sound'],
    'native_decide_approved':True,
    'native_decide_axiom_pattern':r'^[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*\._native\.native_decide\.ax_[0-9]+_[0-9]+$',
    'native_decide_provenance_required':True,
    'forbidden_axioms':['sorryAx'],
    'reject_all_other':True,
}

# The name-only ``native_decide`` whitelist cannot tell a stub emitted by Lean's
# trusted native evaluator from a hand-written axiom that borrows the same name
# (the re-audit's B3).  As *source evidence* we introspect the compiled
# environment: for every approval-candidate ``<decl>._native.native_decide.ax_*``
# the parent ``<decl>`` must be a real declaration that (a) is not itself an
# axiom, (b) whose proof value actually references the stub, (c) the stub must
# have the shape the native evaluator emits -- a closed ``decide _ = true`` Bool
# equation -- and (d) the proposition must be independently re-evaluated by the
# trusted evaluator and found *true*.  A matching name with no such parent, or a
# fabricated stub whose ``decide`` proposition is actually false (the re-audit's
# hand-written ``Foo._native.native_decide.ax_1_1 : decide False = true``), is
# refused.  The stub verdict is keyed by the *user* name (``privateToUserName``),
# exactly the name ``#print axioms`` prints, so no suffix ambiguity is possible.
# The program scans only the audited theorem's actual axiom dependencies, so the
# (expensive) re-evaluation is bounded to the certificate's own stubs.  The
# residual -- a hand-crafted stub whose proposition is genuinely true -- is not
# unsound and is documented in docs/M4-audit-native-decide-policy.md.
NATIVE_PROVENANCE_PROGRAM=r'''
open Lean Elab Command

def aeDeclOfNativeStub? (n : Name) : Option Name :=
  match n with
  | .str (.str (.str decl "_native") "native_decide") ax =>
    if ax.startsWith "ax_" then some decl else none
  | _ => none

def aeCheckNativeProvenance (axName : Name) : TermElabM String := do
  let env ← getEnv
  try
    let some declName := aeDeclOfNativeStub? axName | return "fail:not-a-native-stub"
    let some axCI := env.find? axName | return "fail:axiom-not-found"
    if !(match axCI with | .axiomInfo _ => true | _ => false) then
      return "fail:not-an-axiom"
    -- The named parent must be a real declaration with a proof value (genuine
    -- ``native_decide`` proofs live inside the enclosing theorem/def; an axiom
    -- has no value), and that proof must actually use the stub.
    let some declCI := env.find? declName | return s!"fail:parent-{declName}-missing"
    let some parentVal := declCI.value? (allowOpaque := true)
      | return s!"fail:parent-{declName}-has-no-value"
    unless parentVal.getUsedConstants.contains axName do
      return s!"fail:parent-{declName}-does-not-use-axiom"
    -- The stub must have the shape the native evaluator emits: a closed
    -- ``decide _ = true`` Bool equation (never a bare arbitrary proposition).
    match axCI.type with
    | .app (.app (.app (.const ``Eq _) (.const ``Bool _)) e) (.const ``Bool.true _) =>
      match e with
      | .app (.app (.const ``Decidable.decide _) _) _ =>
        -- Independently re-run the trusted evaluator on the proposition: a
        -- genuine ``native_decide`` stub names a proposition the evaluator
        -- evaluates to ``true``; a fabricated ``decide False = true`` does not.
        match (← Lean.Meta.nativeEqTrue `native_decide e) with
        | .success _ => return "ok"
        | .notTrue => return "fail:proposition-false"
      | _ => return "fail:body-not-decide"
    | _ => return "fail:type-not-bool-eq-true"
  catch _ => return "fail:exception"

def aeScanNativeProvenance (auditName : Name) : CommandElabM Unit := do
  let axioms ← Lean.collectAxioms auditName
  for name in axioms do
    if (aeDeclOfNativeStub? name).isSome then
      let r ← liftTermElabM (aeCheckNativeProvenance name)
      -- The provenance verdict is keyed by the *complete* declaration name, not
      -- by ``Lean.privateToUserName``: a private declaration and an unrelated
      -- public one may share a user name (the re-audit's B3), and folding them
      -- would let the genuine private stub answer for the hand-written public
      -- axiom.  The Python side treats a user-name ambiguity as a refusal.
      logInfo m!"NATIVE_PROVENANCE {name} {r}"

/-- The exact string ``#print axioms`` shows for ``n``: the environment name for
a public declaration, or ``privateToUserName n`` plus the printer's ``✝``
annotation for a private one.  ``MessageData.ofConstName`` is what ``#print
axioms`` uses, but its rendering needs a metaprogram context; ``privateToUserName?``
is the underlying user-name mapping, so the annotation is reproduced exactly. -/
def aeAxiomPrintForm (n : Name) : String :=
  match Lean.privateToUserName? n with
  | some u => s!"{u}✝"
  | none   => s!"{n}"

/-- Emit the exact, lossless ``Lean.collectAxioms`` result of the audited theorem
as one structured ``AE_AXIOM <json>`` line per axiom (``{"name":...,"print":...}``)
followed by an ``AE_AXIOM_END <count>`` completeness sentinel.  The Python audit
trusts *only* this structured channel; the human-readable ``#check`` / ``#print
axioms`` text is never re-parsed for the trust decision.  A report-like string
embedded in the theorem type (e.g. ``(fun _ : String => False) "'bad' does not
depend on any axioms"``) and a quoted declaration name containing whitespace
(``«extra trust»``) can therefore no longer smuggle an unapproved axiom past the
identity check (the re-audit's B3).  The displayed form ``#print axioms`` would
show is kept as a human-readable field only. -/
def aeEmitAxiomIdentities (auditName : Name) : CommandElabM Unit := do
  let axioms ← Lean.collectAxioms auditName
  for name in axioms do
    let obj := Json.mkObj [("name", Json.str name.toString),
                           ("print", Json.str (aeAxiomPrintForm name))]
    logInfo m!"AE_AXIOM {Json.compress obj}"
  logInfo m!"AE_AXIOM_END {axioms.size}"

/-- Emit the audited theorem's type as a single structured, losslessly quoted
``AE_AUDIT_TYPE <json-string>`` line.  This is the informational type the audit
index records; it is deliberately isolated from the trust decision (which is
driven by :func:`aeEmitAxiomIdentities`), so a report-like string embedded in the
type can never affect the axiom verdict. -/
def aeEmitAuditType (auditName : Name) : CommandElabM Unit := do
  let env ← getEnv
  match env.find? auditName with
  | some ci => logInfo m!"AE_AUDIT_TYPE {Json.compress (Json.str (toString ci.type))}"
  | none    => logInfo m!"AE_AUDIT_TYPE {Json.compress (Json.str "missing")}"
'''
PROVENANCE_LINE=re.compile(r'NATIVE_PROVENANCE\s+(\S+)\s+(\S+)')
# ``AE_AXIOM <json>``: the environment axiom identity and its ``#print axioms``
# display form as a compact JSON object.  JSON quoting is lossless, so a name with
# whitespace (``«extra trust»``) or a printer marker (``✝``) survives intact.  The
# older ``<env><TAB><printed>`` form is kept parseable for backward compatibility.
AXIOM_IDENTITY_LINE=re.compile(r'AE_AXIOM\s+(\S+)\t(\S+)')
# The lossless structured channel: ``AE_AXIOM {json}`` and the terminal
# ``AE_AXIOM_END <count>`` completeness sentinel.  ``AE_AXIOM_JSON`` is matched to
# the end of the line because a quoted JSON string may contain spaces.
AXIOM_JSON_LINE=re.compile(r'AE_AXIOM\s+(\{.*\})$',re.M)
AXIOM_JSON_END=re.compile(r'AE_AXIOM_END\s+(\d+)\s*$',re.M)
AXIOM_TYPE_JSON=re.compile(r'AE_AUDIT_TYPE\s+(.*)$',re.M)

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

def native_pattern_axioms(axioms,policy):
    """The names inside the ``native_decide`` approval pattern (provenance candidates)."""
    if not (policy.get('native_decide_approved') and policy.get('native_decide_axiom_pattern')):
        return []
    pat=policy['native_decide_axiom_pattern']
    return sorted(a for a in axioms if re.match(pat,a))

def parse_native_provenance(text):
    """Map each ``NATIVE_PROVENANCE <full-name> <verdict>`` line to its verdict.

    The Lean introspection prints the stub's *complete* declaration name
    (including any ``_private.<module>.<idx>.`` prefix), so two declarations that
    share a user name are recorded as two entries.  A repeated complete name with
    a *conflicting* verdict is itself an identity ambiguity: rather than the old
    last-wins behaviour (which let a later ``ok`` overwrite an earlier ``fail``),
    the entry is marked conflicting and the audit refuses it.
    """
    report={}
    for name,verdict in PROVENANCE_LINE.findall(text):
        if name in report and report[name]!=verdict:
            report[name]='ambiguous:conflicting'
        else:
            report[name]=verdict
    return report

def native_provenance_verdict(name,report):
    """The provenance verdict for ``name`` from a scan report.

    ``report`` maps every scanned stub's *complete* declaration name to its
    verdict.  A query is answered by the entries whose name is exactly ``name``
    or differs from it solely by a ``_private.<module>.<idx>.`` prefix.  If none
    matches the answer is ``missing``; if more than one distinct declaration
    matches -- e.g. a hand-written public ``Foo._native...`` and a genuine
    private ``_private.Child.0.Foo._native...`` that both fold onto
    ``Foo._native...`` (the re-audit's B3) -- the identity is inherently
    ambiguous and the audit refuses instead of letting one shadow the other.
    The check considers *all* matches; an exact match is never returned before
    the ambiguity is ruled out.
    """
    matched=[verdict for scanned,verdict in report.items()
             if scanned==name or _private_suffix(scanned)==name]
    if not matched:
        return 'missing'
    if len(matched)>1:
        return 'ambiguous'
    return matched[0]


_PRIVATE_PREFIX=re.compile(r'^_private\.[^.]+(?:\.[^.]+)*?\.\d+\.(.*)$',re.S)


def _private_suffix(scanned):
    """``scanned`` with a ``_private.<module>.<idx>.`` prefix stripped, else ``''``."""
    m=_PRIVATE_PREFIX.match(scanned)
    return m.group(1) if m else ''

def parse_axiom_report_tokens(text):
    """The ``#print axioms`` report with the displayed tokens kept *verbatim*.

    Returns ``(reported_name, tokens, theorem_type_text)``; ``tokens`` is an
    ordered tuple of the exact displayed dependency names (including any printer
    ``✝`` annotation), or ``None`` when the output carries no parsable report.
    This is the form the trust check uses: the displayed names are bound back to
    exact environment identities by :func:`bind_axiom_identities`, so a trailing
    ``✝`` is never removed merely because it looks like Lean's annotation.
    """
    dep=AXIOM_DEPENDS.search(text)
    none=AXIOM_NONE.search(text)
    if dep and (not none or dep.start()<none.start()):
        body=dep.group(2)
        if not body.strip():
            return None,None,''  # a "depends on []" form is not a Lean report
        tokens=tuple(token.strip() for token in body.split(','))
        return dep.group(1),tokens,text[:dep.start()].strip()
    if none:
        return none.group(1),(),text[:none.start()].strip()
    return None,None,''

def parse_axiom_report(text):
    """Parse the ``#print axioms`` output into a ``frozenset`` of normalized names.

    Retained for callers that only need the *displayed* dependency names
    (whitespace and the printer's ``✝`` annotation stripped, with a folded
    collision of two distinct displayed tokens refused).  It is **not** used for
    the trust decision: :func:`parse_axiom_report_tokens` plus
    :func:`bind_axiom_identities` is, because a trailing ``✝`` may be a genuine
    part of a declaration name (the re-audit's ``«propext✝»``) rather than the
    printer annotation.  Returns ``(reported_name, axioms, theorem_type_text)``
    with ``axioms`` a ``frozenset`` (or ``None`` when unparsable).
    """
    name,tokens,type_text=parse_axiom_report_tokens(text)
    if tokens is None:
        return None,None,''
    def clean(token):
        token=token.strip()
        while token.endswith(AXIOM_MARKER):
            token=token[:-len(AXIOM_MARKER)].rstrip()
        return token
    cleaned=[clean(token) for token in tokens]
    if len(cleaned)!=len(set(cleaned)):
        return None,None,''  # distinct displayed axioms folded to one user name
    return name,frozenset(cleaned),type_text

def parse_axiom_identities(text):
    """Map each displayed axiom name to its exact environment declaration name(s).

    The Lean introspection emits ``AE_AXIOM <env-name>\\t<displayed-name>`` for
    every axiom :func:`Lean.collectAxioms` reports for the audited theorem, where
    ``<displayed-name>`` is the string ``#print axioms`` shows (``<env-name>`` for
    a public declaration, or ``privateToUserName <env-name>`` plus ``✝`` for a
    private one).  Returns ``{displayed: [env, ...]}``; more than one environment
    name for a displayed token is an inherent identity ambiguity, and an empty map
    means the environment could not be reported at all.
    """
    out={}
    for env,printed in AXIOM_IDENTITY_LINE.findall(text):
        out.setdefault(printed,[]).append(env)
    return out

def bind_axiom_identities(tokens,identities):
    """Bind verbatim ``#print axioms`` tokens to exact environment identities.

    ``identities`` is the ``{displayed: [env, ...]}`` map produced by
    :func:`parse_axiom_identities`.  The binding is a bijection: every printed
    token must resolve to exactly one environment name, no environment name may be
    claimed twice, and every environment axiom must be covered.  Returns the
    resolved environment names in token order, or ``None`` when the displayed
    names do not bind (an unresolved token, a public/private collision that
    prints the same way, or a missing environment report).  The caller then
    classifies the *environment* names against the axiom policy, never the
    displayed ones, so a hand-written ``«propext✝»`` cannot stand in for the core
    axiom.
    """
    resolved=[]
    for token in tokens:
        matches=identities.get(token,[])
        if len(matches)!=1:
            return None
        resolved.append(matches[0])
    if len(set(resolved))!=len(resolved):
        return None
    environment={env for names in identities.values() for env in names}
    if set(resolved)!=environment:
        return None
    return resolved

def parse_structured_axioms(text):
    """The authoritative, lossless axiom set straight from ``Lean.collectAxioms``.

    The Lean introspection prints one compact-JSON ``AE_AXIOM`` line per axiom
    (``{"name": <env-name>, "print": <#print axioms display form>}``) followed by
    an ``AE_AXIOM_END <count>`` completeness sentinel.  Returns ``(records, None)``
    with ``records`` an ordered list of ``(env_name, printed_form)``, or
    ``(None, reason)`` when the structured channel is absent, malformed, or
    incomplete.

    This replaces the previous reverse-parse of the combined human-readable log.
    The old parser searched the merged ``#check`` / ``#print axioms`` text, so a
    report-like string embedded in the theorem type (``"'bad' does not depend on
    any axioms"``), or a quoted declaration name containing whitespace
    (``«extra trust»`` which the old ``\\S+`` identity regex could not represent),
    produced an empty token/identity pair and trivially satisfied the bijection --
    accepting an unapproved axiom (the re-audit's B3).  JSON quoting is lossless
    for any name, and the mandatory ``AE_AXIOM_END`` sentinel makes a truncated or
    absent report a *failure*, never "no axioms".
    """
    end=AXIOM_JSON_END.search(text)
    if end is None:
        return None,'no AE_AXIOM_END completeness sentinel'
    records=[]
    for raw in AXIOM_JSON_LINE.findall(text):
        try:
            obj=json.loads(raw)
        except json.JSONDecodeError:
            return None,'malformed AE_AXIOM JSON line'
        if not isinstance(obj,dict):
            return None,'AE_AXIOM JSON line is not an object'
        name=obj.get('name')
        printed=obj.get('print')
        if not isinstance(name,str) or not isinstance(printed,str):
            return None,'AE_AXIOM JSON line lacks string name/print fields'
        records.append((name,printed))
    try:
        declared=int(end.group(1))
    except ValueError:
        return None,'malformed AE_AXIOM_END count'
    if declared!=len(records):
        return None,(f'the Lean.collectAxioms report is incomplete '
                     f'({len(records)} AE_AXIOM lines vs sentinel {declared})')
    return records,None

def parse_audit_type(text):
    """The audited theorem's type from the structured ``AE_AUDIT_TYPE`` channel.

    Returns the decoded type string, or ``None`` when the channel is absent or
    malformed.  It is informational only: the type is never used for the trust
    decision, so a report-like string embedded in it cannot influence the axiom
    verdict.
    """
    match=AXIOM_TYPE_JSON.search(text)
    if match is None:
        return None
    try:
        value=json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    return value if isinstance(value,str) else None

class AmbiguousModule(ValueError):
    """A logical module resolved to more than one generated source file.

    The generated-source roots are ordered and searched in order, so if the same
    module name exists under two roots the compiler silently uses the *first*
    while a verifier that reads a *fixed* root may check a different file.  One
    logical module must resolve to exactly one source path (the re-audit's B1
    source-root shadowing), so a duplicate is refused rather than shadow-resolved.
    """

def find_source(name,roots):
    """The unique source of ``name`` under ``roots`` (or ``None`` if absent).

    Raises :class:`AmbiguousModule` when the module exists under more than one
    root: taking the first existing source would let a shadowing root be compiled
    while the requested spec is verified against a different root's file.
    """
    rel=Path(*name.split('.')).with_suffix('.lean')
    found=[root/rel for root in roots if (root/rel).exists()]
    if len(found)>1:
        raise AmbiguousModule(
            f'the module {name} resolves to {len(found)} sources '
            f'{[str(x) for x in found]}; one logical module must resolve to '
            f'exactly one source')
    return found[0] if found else None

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
        # Record the *content* of the compiled olean, not merely its existence:
        # the whole-word aggregate reuses these oleans and must be able to prove
        # it is importing exactly the object this independent audit validated
        # (a swapped or stale olean with the same path is otherwise invisible).
        olean_sha256=info(artifact) if artifact and artifact.exists() else None
        return dict(status='pass' if ok else 'failed',seconds=round(monotonic()-t,3),
                    returncode=rc,log=str(log),source_sha256=info(src),
                    olean_sha256=olean_sha256)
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
    # The audit module carries three environment introspections: the native-stub
    # provenance check prints one ``NATIVE_PROVENANCE <name> <verdict>`` line per
    # approval-candidate stub, ``aeEmitAxiomIdentities`` prints the exact
    # ``Lean.collectAxioms`` result as lossless ``AE_AXIOM <json>`` lines plus an
    # ``AE_AXIOM_END`` completeness sentinel (the authoritative trust input), and
    # ``aeEmitAuditType`` prints the theorem type as informational
    # ``AE_AUDIT_TYPE <json-string>``.  The human-readable ``#check`` / ``#print
    # axioms`` output is kept for review but is never re-parsed for the decision.
    src.write_text(f'import {entry}\nimport Lean\n#check {a.audit}\n'
                   f'#print axioms {a.audit}\n{NATIVE_PROVENANCE_PROGRAM}\n'
                   f'run_cmd aeScanNativeProvenance `{a.audit}\n'
                   f'run_cmd aeEmitAxiomIdentities `{a.audit}\n'
                   f'run_cmd aeEmitAuditType `{a.audit}\n')
    result=build('AuditGenerated',src,None)
    ran['audit']=result
    policy=load_axiom_policy()
    policy_summary={k:policy[k] for k in
                    ('policy_version','core_axioms','native_decide_approved',
                     'native_decide_axiom_pattern','native_decide_provenance_required',
                     'forbidden_axioms','reject_all_other')
                    if k in policy}
    if policy.get('_sha256'):policy_summary['sha256']=policy['_sha256']
    extra=dict(audit_theorem=a.audit,axiom_policy=policy_summary,
               verified_axioms=[],axiom_violations=[])
    audited=result['status']=='pass'
    if audited:
        log=(a.logs/'AuditGenerated.log').read_text(errors='replace')
        # The trust decision uses *only* the structured, lossless
        # ``Lean.collectAxioms`` channel.  The human-readable ``#check`` /
        # ``#print axioms`` text is deliberately not re-parsed, so a report-like
        # string inside the theorem type, or a quoted name with whitespace, can no
        # longer smuggle an unapproved axiom past the audit (the re-audit's B3).
        records,reason=parse_structured_axioms(log)
        type_text=parse_audit_type(log) or ''
        if records is None:
            result['status']='failed'
            extra['axiom_violations']=['the structured Lean.collectAxioms axiom report is '
                                       f'missing or incomplete ({reason}); cannot verify the trust boundary']
            audited=False
        else:
            axioms=frozenset(env for env,_printed in records)
            _approved,violations=classify_axioms(axioms,policy)
            extra['verified_axioms']=sorted(axioms)
            extra['audit_theorem_type']=type_text
            # A name inside the native_decide pattern is only approved when the
            # Lean introspection proved its origin (a real parent declaration
            # whose proof uses the stub for its own ``decide`` proposition).
            candidates=native_pattern_axioms(axioms,policy)
            if candidates or policy.get('native_decide_provenance_required'):
                prov=parse_native_provenance(log)
                policy_summary['native_provenance']={n:native_provenance_verdict(n,prov) for n in candidates}
                if policy.get('native_decide_provenance_required'):
                    for n in candidates:
                        verdict=native_provenance_verdict(n,prov)
                        if verdict!='ok':
                            violations=sorted(set(violations)|
                                             {f'native_decide stub {n} has no verified origin ({verdict})'})
            if violations:
                result['status']='failed'
                extra['axiom_violations']=violations
                audited=False
                print(f'AXIOM POLICY VIOLATION for {a.audit}: {violations}',flush=True)
    record(audited,extra)
    return 0 if audited else 2

if __name__=='__main__':
    raise SystemExit(main())
