import CertifiedLRAT
import PacSat.Aiger

open Std.Sat
open Std.Tactic.BVDecide.LRAT.Internal
open scoped Std.Tactic.BVDecide.LRAT.Internal
open PacSat

/-- Parse a whitespace-separated list of node indices (used by emitted modules). -/
def readNodes (s : String) : List Nat := (s.splitOn " ").filterMap String.toNat?

namespace AffinityEngine.Tseitin

def evalLit {n : Nat} (asn : PosFin n → Bool) (x : Literal (PosFin n)) : Bool :=
  asn x.1 == x.2

theorem appNot {n : Nat} (asn : PosFin n → Bool) (x : Literal (PosFin n)) :
    evalLit asn (Literal.negate x) = !evalLit asn x := by
  cases x with
  | mk v p => cases p <;> cases h : asn v <;> simp [evalLit, Literal.negate, h]

def andRows {n : Nat} (z a b : Literal (PosFin n)) : List (CNF.Clause (PosFin n)) :=
  [[Literal.negate z,a],[Literal.negate z,b],[z,Literal.negate a,Literal.negate b]]

theorem andRowsSat {n : Nat} (asn : PosFin n → Bool) (z a b : Literal (PosFin n))
    (h : evalLit asn z = (evalLit asn a && evalLit asn b))
    (r : CNF.Clause (PosFin n)) (hr : r ∈ andRows z a b) :
    r.eval asn = true := by
  simp only [andRows, List.mem_cons, List.mem_nil_iff, or_false] at hr
  rcases hr with rfl | rfl | rfl
  all_goals
    change (List.any _ (evalLit asn)) = true
    simp only [List.any_cons, List.any_nil, Bool.or_false, appNot, h]
    cases evalLit asn a <;> cases evalLit asn b <;> decide

def ofRows {n : Nat} (rows : List (CNF.Clause (PosFin n))) : Array (Option (DefaultClause n)) :=
  (none :: rows.map CNF.Clause.convertLRAT').toArray

theorem ofRowsSat {n : Nat} (rows : List (CNF.Clause (PosFin n))) (asn : PosFin n → Bool)
    (h : ∀ r ∈ rows, r.eval asn = true) :
    asn ⊨ DefaultFormula.ofArray (ofRows rows) := by
  simp only [Formula.formulaEntails_def, List.all_eq_true, decide_eq_true_eq]
  intro c hc
  simp [Formula.toList, DefaultFormula.toList, DefaultFormula.ofArray,
    ofRows, List.mem_filterMap] at hc
  obtain ⟨r, hr, hcr⟩ := hc
  exact CNF.Clause.convertLRAT_sat_of_sat r hcr (h r hr)

theorem rows_unsat {n : Nat} (rows : List (CNF.Clause (PosFin n)))
    (h : Unsatisfiable (PosFin n) (DefaultFormula.ofArray (ofRows rows))) :
    ¬ ∃ asn : PosFin n → Bool, ∀ r ∈ rows, r.eval asn = true := by
  rintro ⟨asn, sat⟩
  exact h asn (ofRowsSat rows asn sat)

/-- The DIMACS index of AIG variable v is v+1; v=0 is the false constant. -/
def aigLit (a : Aig) (l : Nat) : Literal (PosFin (a.M + 1)) :=
  if h : l / 2 + 1 < a.M + 1 then
    (⟨l / 2 + 1, by omega, h⟩, l % 2 == 0)
  else
    (⟨1, by decide, by unfold Aig.M; omega⟩, true)

def aigAssignment (a : Aig) (i : Nat → Bool) (x : PosFin (a.M + 1)) : Bool :=
  a.denote i (2 * (x.val - 1))

theorem aigLitValue (a : Aig) (i : Nat → Bool) (l : Nat) (hl : l < 2 * a.M) :
    evalLit (aigAssignment a i) (aigLit a l) = a.denote i l := by
  have hb : l / 2 + 1 < a.M + 1 := by omega
  by_cases h : l % 2 = 0
  · have v : 2 * (l / 2) = l := by omega
    simp [aigLit, aigAssignment, evalLit, hb, h, v]
  · have h' : l % 2 = 1 := by omega
    have v : 2 * (l / 2) = l - 1 := by omega
    rw [Aig.denote_odd a i h']
    simp [aigLit, aigAssignment, evalLit, hb, h', v]

def gateRows (a : Aig) (k : Nat) : List (CNF.Clause (PosFin (a.M + 1))) :=
  let p := (a.ands[k]?).getD (0,0)
  andRows (aigLit a (2 * (a.ninputs + 1 + k))) (aigLit a p.1) (aigLit a p.2)

theorem gateRowsSat (a : Aig) (ha : a.wf = true) (i : Nat → Bool) (k : Nat)
    (hk : k < a.ands.size) (r : CNF.Clause (PosFin (a.M + 1)))
    (hr : r ∈ gateRows a k) : r.eval (aigAssignment a i) = true := by
  obtain ⟨pa,pb⟩ := a.wf_and ha k hk
  have hz : 2 * (a.ninputs + 1 + k) < 2 * a.M := by
    unfold Aig.M
    omega
  simp only [gateRows, Array.getElem?_eq_getElem hk, Option.getD_some] at hr
  apply andRowsSat _ _ _ _ ?_ _ hr
  rw [aigLitValue _ _ _ hz, aigLitValue _ _ _ (by omega), aigLitValue _ _ _ (by omega)]
  exact a.denote_and i k hk pa pb

def liveRows (a : Aig) (root : Nat) (nodes : List Nat) : List (CNF.Clause (PosFin (a.M + 1))) :=
  [[aigLit a 1],[aigLit a root]] ++ nodes.flatMap (gateRows a)

theorem unsat_root_false (a : Aig) (ha : a.wf = true) (root : Nat) (bound : root < 2 * a.M)
    (nodes : List Nat) (hn : ∀ k ∈ nodes, k < a.ands.size)
    (hu : Unsatisfiable (PosFin (a.M + 1)) (DefaultFormula.ofArray (ofRows (liveRows a root nodes))))
    (i : Nat → Bool) : a.denote i root = false := by
  by_contra ht
  have ht' : a.denote i root = true := by
    cases hv : a.denote i root
    · exact False.elim (ht hv)
    · rfl
  apply rows_unsat _ hu
  refine ⟨aigAssignment a i, ?_⟩
  intro r hr
  simp only [liveRows, List.mem_append, List.mem_cons, List.mem_nil_iff, or_false,
    List.mem_flatMap] at hr
  rcases hr with (rfl | rfl) | ⟨k,hk,hkr⟩
  · change evalLit (aigAssignment a i) (aigLit a 1) || false = true
    rw [aigLitValue _ _ _ (by unfold Aig.M; omega), Aig.denote_one]
    decide
  · change evalLit (aigAssignment a i) (aigLit a root) || false = true
    rw [aigLitValue _ _ _ bound, ht']
    decide
  · exact gateRowsSat a ha i k (hn k hk) r hkr

instance {n : Nat} : DecidableEq (DefaultClause n) := fun c d =>
  if h : c.clause = d.clause then isTrue (DefaultClause.ext h)
  else isFalse (fun e => h (congrArg DefaultClause.clause e))

def parsesAsLive (a : Aig) (root : Nat) (nodes : List Nat) (text : String) : Prop :=
  AffinityEngine.CertifiedLRAT.parseDIMACS text = .ok ⟨a.M+1,ofRows (liveRows a root nodes)⟩

instance (a : Aig) (root : Nat) (nodes : List Nat) (text : String) :
    Decidable (parsesAsLive a root nodes text) := by
  unfold parsesAsLive
  infer_instance

theorem parsedUnsat_root_false (a : Aig) (ha : a.wf = true) (root : Nat)
    (bound : root < 2 * a.M) (nodes : List Nat) (hn : ∀ k ∈ nodes, k < a.ands.size)
    (text : String) (htext : parsesAsLive a root nodes text)
    (hu : AffinityEngine.CertifiedLRAT.parsedUnsat text) (i : Nat → Bool) :
    a.denote i root = false := by
  apply unsat_root_false a ha root bound nodes hn _ i
  unfold AffinityEngine.CertifiedLRAT.parsedUnsat at hu
  rw [htext] at hu
  exact hu

end AffinityEngine.Tseitin
