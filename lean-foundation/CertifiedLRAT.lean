import Std.Tactic.BVDecide.LRAT.Checker
import Std.Tactic.BVDecide.LRAT.Parser
import Std.Tactic.BVDecide.LRAT.Internal.CompactLRATCheckerSound
import Std.Tactic.BVDecide.LRAT.Internal.Formula.Lemmas
open Std.Sat
open Std.Tactic.BVDecide.LRAT
open Std.Tactic.BVDecide.LRAT.Internal

namespace AffinityEngine.CertifiedLRAT

def parseRow (n : Nat) (words : List String) : Except String (Option (DefaultClause n)) := do
  if words.getLast? != some "0" then throw "missing DIMACS row terminator"
  let mut lits : Array (Literal (PosFin n)) := #[]
  for w in words.dropLast do
    let some v := w.toInt? | throw "bad DIMACS literal"
    let k := v.natAbs
    if h : 0 < k ∧ k < n then
      lits := lits.push (⟨k,h⟩, v > 0)
    else
      throw "DIMACS out-of-range literal"
  return DefaultClause.ofArray lits

abbrev ParsedDB := (n : Nat) × Array (Option (DefaultClause n))

def parseDIMACS (content : String) : Except String ParsedDB := do
  let header :: rows := (content.splitOn "\n").filter (!·.isEmpty)
    | throw "empty DIMACS"
  let ["p","cnf", varsStr, rowsStr] := (header.splitOn " ").filter (!·.isEmpty)
    | throw "bad DIMACS header"
  let some vars := varsStr.toNat? | throw "bad DIMACS variable count"
  let some count := rowsStr.toNat? | throw "bad DIMACS clause count"
  if rows.length != count then throw "wrong clause count"
  let n := vars + 1
  let mut db : Array (Option (DefaultClause n)) := #[none]
  for row in rows do
    db := db.push (← parseRow n ((row.splitOn " ").filter (!·.isEmpty)))
  return ⟨n,db⟩

/-- The theorem does not depend on executing an IO checker. -/
theorem dbCheck_sound {n : Nat} (db : Array (Option (DefaultClause n)))
    (actions : Array IntAction)
    (h : compactLratChecker (DefaultFormula.ofArray db) actions = .success) :
    Unsatisfiable (PosFin n) (DefaultFormula.ofArray db) :=
  compactLratChecker_sound _ actions
    (DefaultFormula.readyForRupAdd_ofArray db)
    (DefaultFormula.readyForRatAdd_ofArray db) h

def exactCheck (cnf : String) (proof : ByteArray) : Bool :=
  match parseDIMACS cnf, parseLRATProof proof with
  | .ok ⟨_,db⟩, .ok actions => compactLratChecker (DefaultFormula.ofArray db) actions == .success
  | _, _ => false

def parsedUnsat (cnf : String) : Prop :=
  match parseDIMACS cnf with
  | .ok ⟨n,db⟩ => Unsatisfiable (PosFin n) (DefaultFormula.ofArray db)
  | .error _ => False

theorem exactCheck_sound (cnf : String) (proof : ByteArray)
    (h : exactCheck cnf proof = true) : parsedUnsat cnf := by
  unfold exactCheck at h
  unfold parsedUnsat
  cases hdb : parseDIMACS cnf with
  | error msg => simp [hdb] at h
  | ok db =>
    cases db with
    | mk n db =>
      cases ha : parseLRATProof proof with
      | error msg => simp [hdb, ha] at h
      | ok actions =>
        simp only [hdb, ha, beq_iff_eq] at h
        exact compactLratChecker_sound _ actions
          (DefaultFormula.readyForRupAdd_ofArray db)
          (DefaultFormula.readyForRatAdd_ofArray db) h

/-- Small end-to-end file-format regression using Lean’s native checker. -/
example : parsedUnsat "p cnf 1 2\n1 0\n-1 0\n" :=
  exactCheck_sound _ ("3 0 1 2 0\n".toUTF8) (by native_decide)

end AffinityEngine.CertifiedLRAT
