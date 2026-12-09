import OrTree

open PacSat
namespace AffinityEngine.PairCheck
open AffinityEngine.OrTree
set_option maxHeartbeats 0

def andCheck (a : Aig) (l x y : Nat) : Bool :=
  decide (l % 2 = 0 ∧ 2*a.ninputs < l ∧ x < l ∧ y < l) &&
    (a.ands[l/2-a.ninputs-1]? == some (max x y,min x y))

theorem andValue (a : Aig) (l x y : Nat) (h : andCheck a l x y = true) (i : Nat → Bool) :
    a.denote i l = (a.denote i x && a.denote i y) := by
  simp only [andCheck, Bool.and_eq_true, decide_eq_true_eq, beq_iff_eq] at h
  obtain ⟨⟨he,lo,hx,hy⟩,q⟩ := h
  have mx : max x y < l := by omega
  have mn : min x y < l := by omega
  have H := Aig.denote_and_lit a i (l:=l) (rr:=(max x y,min x y))
    he (by omega) lo q mx mn
  rcases Nat.le_total x y with z | z
  · simpa [max_eq_right z,min_eq_left z,Bool.and_comm] using H
  · simpa [max_eq_left z,min_eq_right z] using H

structure Pair where
  left : Nat
  right : Nat
  bad : Nat
  p : Nat
  q : Nat

def pairCheck (a : Aig) (p : Pair) : Bool :=
  if p.left == p.right then p.bad == 0
  else decide (p.bad % 2 = 1) &&
    andCheck a p.p p.left (negLit p.right) &&
    andCheck a p.q (negLit p.left) p.right &&
    andCheck a (negLit p.bad) (negLit p.p) (negLit p.q)

theorem pairSound (a : Aig) (p : Pair) (h : pairCheck a p = true)
    (i : Nat → Bool) (nobad : a.denote i p.bad = false) :
    a.denote i p.left = a.denote i p.right := by
  unfold pairCheck at h
  split at h
  · rename_i same
    rw [beq_iff_eq.mp same]
  · simp only [Bool.and_eq_true, decide_eq_true_eq] at h
    obtain ⟨⟨⟨odd,hp⟩,hq⟩,hbad⟩ := h
    have P := andValue a _ _ _ hp i
    have Q := andValue a _ _ _ hq i
    have B := andValue a _ _ _ hbad i
    simp only [negVal,P,Q,nobad] at B
    cases hL : a.denote i p.left <;> cases hR : a.denote i p.right <;> simp_all

theorem leafFalse (a : Aig) (t : Tree) (h : t.check a = true)
    (i : Nat → Bool) (hn : a.denote i t.head = false) (k : Nat) (hk : k ∈ t.leaves) :
    a.denote i k = false := by
  have st := sound a i t h
  rw [hn] at st
  have T := List.any_eq_false.mp st.symm
  cases hv : a.denote i k
  · rfl
  · exact False.elim (T k hk hv)

#print axioms pairSound
#print axioms leafFalse
end AffinityEngine.PairCheck
