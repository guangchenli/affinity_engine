import Tseitin

open Std.Sat PacSat
open Std.Tactic.BVDecide.LRAT.Internal
open scoped Std.Tactic.BVDecide.LRAT.Internal
namespace AffinityEngine.Tseitin

def liveRowsLast (a : Aig) (root : Nat) (nodes : List Nat) : List (CNF.Clause (PosFin (a.M + 1))) :=
  [[aigLit a 1]] ++ nodes.flatMap (gateRows a) ++ [[aigLit a root]]

def parsesAsLiveLast (a : Aig) (root : Nat) (nodes : List Nat) (text : String) : Prop :=
  AffinityEngine.CertifiedLRAT.parseDIMACS text = .ok ⟨a.M+1, ofRows (liveRowsLast a root nodes)⟩

instance (a : Aig) (root : Nat) (nodes : List Nat) (text : String) :
    Decidable (parsesAsLiveLast a root nodes text) := by
  unfold parsesAsLiveLast
  infer_instance

theorem parsedUnsat_root_false_last (a : Aig) (ha : a.wf = true) (root : Nat)
    (bound : root < 2 * a.M) (nodes : List Nat) (hn : ∀ k ∈ nodes, k < a.ands.size)
    (text : String) (htext : parsesAsLiveLast a root nodes text)
    (hu : AffinityEngine.CertifiedLRAT.parsedUnsat text) (i : Nat → Bool) :
    a.denote i root = false := by
  by_contra ht
  have htrue : a.denote i root = true := by
    cases h : a.denote i root
    · exact False.elim (ht h)
    · rfl
  unfold AffinityEngine.CertifiedLRAT.parsedUnsat at hu
  rw [htext] at hu
  apply rows_unsat _ hu
  refine ⟨aigAssignment a i, ?_⟩
  intro r hr
  simp only [liveRowsLast, List.mem_append, List.mem_cons, List.mem_nil_iff, or_false,
    List.mem_flatMap] at hr
  rcases hr with (rfl | ⟨k,hk,hkr⟩) | rfl
  · change evalLit (aigAssignment a i) (aigLit a 1) || false = true
    rw [aigLitValue _ _ _ (by unfold Aig.M; omega), Aig.denote_one]
    decide
  · exact gateRowsSat a ha i k (hn k hk) r hkr
  · change evalLit (aigAssignment a i) (aigLit a root) || false = true
    rw [aigLitValue _ _ _ bound, htrue]
    decide

#print axioms parsedUnsat_root_false_last
end AffinityEngine.Tseitin
