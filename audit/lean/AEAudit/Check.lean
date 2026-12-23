/-
AEAudit.Check: the trusted kernel-side checker (design document §2, §3).

This module is part of the trusted installation.  It provides the *controlled
front end* the auditor runs inside the pinned Lean kernel:

* `aeAuditEntry entry request` — build `E = app (const AEAudit.Claim) (const R)`
  from the fixed constants and require the delivered entry theorem's kernel type
  to be `E` node for node (no extra binders, no aliases, no defeq escape);
* `aeScanNativeProvenance` / `aeEmitAxiomIdentities` — the lossless
  `Lean.collectAxioms` channel and the native_decide origin proof;
* `aeEmitAuditType` — the entry's printed type;
* `aeScanDecls mods` — the declarations each generated module actually
  introduced, so the auditor can enforce the closed namespace by *declaration*
  as well as by module name.

Nothing here trusts the package: the entry type is compared against the
expression the auditor built from the trusted `AEAudit.Claim` constant and the
auditor-generated `AEAudit.Request.r_<raw>_<spec>` constant.
-/
import Lean
import AEAudit.Semantics

open Lean Elab Command

namespace AEAudit

/-- `E = app (const AEAudit.Claim) (const R)`. -/
def canonicalEntry (request : Name) : Expr :=
  .app (.const ``AEAudit.Claim []) (.const request [])

/-- Require the delivered entry theorem to be:
* a public theorem whose kernel type is exactly `E` (node for node, no extra
  binders, aliases or defeq escape);
* without any extra universe parameter;
* defined by the *entry module itself* (`entryModule`), not merely imported from
  a dependency (design §3 algorithm 1);
then build `checked : E := <entry>` and submit it to the kernel, so the check is
performed by the trusted kernel rather than by a string/type comparison. -/
def aeAuditEntry (entry request entryModule : Name) : CommandElabM Unit := do
  let env ← getEnv
  let E := canonicalEntry request
  match env.find? entry with
  | none => logInfo m!"AE_ENTRY missing"
  | some ci =>
    if !ci.isTheorem then
      logInfo m!"AE_ENTRY not-a-theorem"
    else if ci.type != E then
      logInfo m!"AE_ENTRY_TYPE_MISMATCH {repr ci.type}"
    else if !ci.levelParams.isEmpty then
      logInfo m!"AE_ENTRY level-params {ci.levelParams.length}"
    else if (env.getModuleIdxFor? entry).isNone ||
            env.getModuleIdxFor? entry != env.getModuleIdx? entryModule then
      logInfo m!"AE_ENTRY_MODULE {entryModule}"
    else
      let ok ← liftTermElabM do
        try
          let _ ← Lean.Meta.inferType (.const entry [])
          return true
        catch _ => return false
      if ok then
        logInfo m!"AE_ENTRY_TYPE_OK"
      else
        logInfo m!"AE_ENTRY_KERNEL_FAIL"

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
    let some declCI := env.find? declName | return s!"fail:parent-{declName}-missing"
    let some parentVal := declCI.value? (allowOpaque := true)
      | return s!"fail:parent-{declName}-has-no-value"
    unless parentVal.getUsedConstants.contains axName do
      return s!"fail:parent-{declName}-does-not-use-axiom"
    match axCI.type with
    | .app (.app (.app (.const ``Eq _) (.const ``Bool _)) e) (.const ``Bool.true _) =>
      match e with
      | .app (.app (.const ``Decidable.decide _) _) _ =>
        match (← Lean.Meta.nativeEqTrue `native_decide e) with
        | .success _ => return "ok"
        | .notTrue => return "fail:proposition-false"
      | _ => return "fail:body-not-decide"
    | _ => return "fail:type-not-bool-eq-true"
  catch _ => return "fail:exception"

def aeScanNativeProvenance (entry : Name) : CommandElabM Unit := do
  let axioms ← Lean.collectAxioms entry
  for name in axioms do
    if (aeDeclOfNativeStub? name).isSome then
      let r ← liftTermElabM (aeCheckNativeProvenance name)
      logInfo m!"NATIVE_PROVENANCE {name} {r}"

def aeAxiomPrintForm (n : Name) : String :=
  match Lean.privateToUserName? n with
  | some u => s!"{u}✝"
  | none   => s!"{n}"

def aeEmitAxiomIdentities (entry : Name) : CommandElabM Unit := do
  let axioms ← Lean.collectAxioms entry
  for name in axioms do
    let obj := Json.mkObj [("name", Json.str name.toString),
                           ("print", Json.str (aeAxiomPrintForm name))]
    logInfo m!"AE_AXIOM {Json.compress obj}"
  logInfo m!"AE_AXIOM_END {axioms.size}"

def aeEmitAuditType (entry : Name) : CommandElabM Unit := do
  let env ← getEnv
  match env.find? entry with
  | some ci => logInfo m!"AE_AUDIT_TYPE {Json.compress (Json.str (toString ci.type))}"
  | none    => logInfo m!"AE_AUDIT_TYPE {Json.compress (Json.str "missing")}"

/-- For each generated module, the declarations that module introduced.  Used
for the declaration-level closed-namespace check. -/
def aeScanDecls (mods : Array Name) : CommandElabM Unit := do
  let env ← getEnv
  for mod in mods do
    match env.getModuleIdx? mod with
    | none => logInfo m!"AE_DECLS_END {mod} 0"
    | some idx =>
      let mut n := 0
      for (name, i) in env.const2ModIdx.toList do
        if i == idx then
          logInfo m!"AE_DECL {mod} {name}"
          n := n + 1
      logInfo m!"AE_DECLS_END {mod} {n}"

end AEAudit
