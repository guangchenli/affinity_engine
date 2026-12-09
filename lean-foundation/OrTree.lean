import PacSat.Aig
import OriginalAIG
import Tseitin
open PacSat
namespace AffinityEngine.OrTree
set_option maxHeartbeats 0

inductive Tree where
  | leaf (lit : Nat)
  | or (lit : Nat) (left right : Tree)
  deriving Inhabited

def Tree.head : Tree → Nat
  | .leaf l | .or l .. => l

def Tree.leaves : Tree → List Nat
  | .leaf l => [l]
  | .or _ left right => left.leaves ++ right.leaves

def negLit (l : Nat) : Nat := if l % 2 = 0 then l+1 else l-1

theorem negVal (a : Aig) (i : Nat → Bool) (l : Nat) :
    a.denote i (negLit l) = !a.denote i l := by
  unfold negLit
  split
  · rename_i h
    rw [Aig.denote_odd a i (l := l+1) (by omega)]
    simp
  · rename_i h
    rw [Aig.denote_odd a i (l := l) (by omega)]
    simp

def Tree.check (a : Aig) : Tree → Bool
  | .leaf l => decide (l < 2 * a.M)
  | .or l left right =>
    let p := negLit left.head
    let q := negLit right.head
    decide (l % 2 = 1 ∧ 2 * a.ninputs < l-1 ∧ p < l-1 ∧ q < l-1) &&
      (a.ands[(l-1)/2-a.ninputs-1]? == some (p,q)) &&
      left.check a && right.check a

theorem sound (a : Aig) (i : Nat → Bool) (t : Tree) (h : t.check a = true) :
    a.denote i t.head = t.leaves.any (a.denote i) := by
  induction t with
  | leaf l => simp [Tree.leaves, Tree.head]
  | or l left right il ir =>
    simp only [Tree.check, Bool.and_eq_true, decide_eq_true_eq, beq_iff_eq] at h
    obtain ⟨⟨⟨⟨odd,lo,h1,h2⟩,gate⟩,hl⟩,hr⟩ := h
    simp only [Tree.head, Tree.leaves, List.any_append]
    rw [Aig.denote_odd a i odd]
    rw [Aig.denote_and_lit a i (by omega) (by omega) lo gate h1 h2, negVal, negVal]
    rw [← il hl, ← ir hr]
    cases a.denote i left.head <;> cases a.denote i right.head <;> rfl
end AffinityEngine.OrTree
