import OrTree
open AffinityEngine.OrTree
open PacSat
namespace AffinityEngine.FreeCutTruth

inductive Expr where
  | arg (j : Nat)
  | invArg (j : Nat)
  | ff
  | neg (e : Expr)
  | and (l r : Expr)
  deriving Inhabited

def Expr.eval (x : Nat → Bool) : Expr → Bool
  | .arg j => x j
  | .invArg j => !x j
  | .ff => false
  | .neg e => !e.eval x
  | .and p q => p.eval x && q.eval x

def verify (a : Aig) (pins : Array Nat) (lit : Nat) : Expr → Bool
  | .arg j => (pins[j]? == some lit) && (j < pins.size)
  | .invArg j => (pins[j]? == some (negLit lit)) && (j < pins.size)
  | .ff => lit == 0
  | .neg e => (lit % 2 == 1) && verify a pins (lit - 1) e
  | .and e f =>
    if lit % 2 = 0 ∧ 2 * a.ninputs < lit then
      match a.ands[lit/2 - a.ninputs - 1]? with
      | some (l,r) => (l < lit) && (r < lit) && verify a pins l e && verify a pins r f
      | none => false
    else false

theorem verifySound (a : Aig) (pins : Array Nat) (i : Nat → Bool)
    (e : Expr) (lit : Nat) (h : verify a pins lit e = true) :
    e.eval (fun j => a.denote i (pins[j]?.getD 0)) = a.denote i lit := by
  induction e generalizing lit with
  | arg j =>
    simp only [verify, Bool.and_eq_true, beq_iff_eq, decide_eq_true_eq] at h
    simp [Expr.eval, h.1]
  | invArg j =>
    simp only [verify, Bool.and_eq_true, beq_iff_eq, decide_eq_true_eq] at h
    simp [Expr.eval, h.1, negVal]
  | ff =>
    simp [verify] at h
    subst lit
    simp [Expr.eval]
  | neg e ih =>
    simp only [verify, Bool.and_eq_true, beq_iff_eq] at h
    rw [Aig.denote_odd a i h.1, Expr.eval, ih _ h.2]
  | and e f ihe ihf =>
    simp only [verify] at h
    split at h
    · rename_i htop
      split at h
      · rename_i l r hget
        simp only [Bool.and_eq_true, decide_eq_true_eq] at h
        obtain ⟨⟨⟨hl,hr⟩,he⟩,hf⟩ := h
        rw [Aig.denote_and_lit a i htop.1 (by omega) htop.2 hget hl hr,
          Expr.eval, ihe l he, ihf r hf]
      · simp at h
    · simp at h

def bool3 (a b c : Bool) (j : Nat) : Bool :=
  if j = 0 then a else if j = 1 then b else if j = 2 then c else false

def bitN (x : Bool) : Nat := if x then 1 else 0

def allowed (pins : Array Nat) (x : Nat → Bool) : Bool :=
  ([0,1,2] : List Nat).all fun j =>
    if pins[j]?.getD 0 = 0 then !x j
    else if pins[j]?.getD 0 = 1 then x j
    else true

def checkTruth (pins : Array Nat) (s c : Expr) : Bool :=
  (([false,true] : List Bool).all fun a =>
    [false,true].all fun b =>
      [false,true].all fun d =>
        let x := bool3 a b d
        (!allowed pins x) || (bitN a + bitN b + bitN d == bitN (s.eval x) + 2 * bitN (c.eval x))) && (pins.size == 3)

theorem evalCongr (e : Expr) (x y : Nat → Bool) (a : Aig) (pins : Array Nat) (l : Nat)
    (v : verify a pins l e = true) (h : ∀ j < pins.size, x j = y j) :
    e.eval x = e.eval y := by
  induction e generalizing l with
  | arg j =>
    simp only [verify, Bool.and_eq_true, decide_eq_true_eq] at v
    exact h j v.2
  | invArg j =>
    simp only [verify, Bool.and_eq_true, decide_eq_true_eq] at v
    simpa [Expr.eval] using congrArg (!·) (h j v.2)
  | ff => rfl
  | neg e ih =>
    simp only [verify, Bool.and_eq_true] at v
    simpa [Expr.eval] using congrArg (!·) (ih _ v.2)
  | and e f he hf =>
    simp only [verify] at v
    split at v
    · split at v
      · rename_i lhs rhs ht
        simp only [Bool.and_eq_true, decide_eq_true_eq] at v
        simp only [Expr.eval, he lhs v.1.2, hf rhs v.2]
      · simp at v
    · simp at v

structure Row where
  pins : Array Nat
  sumRoot : Nat
  carryRoot : Nat
  sumExpr : Expr
  carryExpr : Expr
  deriving Inhabited

def Row.check (a : Aig) (r : Row) : Bool :=
  verify a r.pins r.sumRoot r.sumExpr && verify a r.pins r.carryRoot r.carryExpr &&
  checkTruth r.pins r.sumExpr r.carryExpr

theorem rowSound (a : Aig) (r : Row) (i : Nat → Bool) (h : r.check a = true) :
    bitN (a.denote i (r.pins[0]?.getD 0)) + bitN (a.denote i (r.pins[1]?.getD 0)) +
      bitN (a.denote i (r.pins[2]?.getD 0)) =
    bitN (a.denote i r.sumRoot) + 2 * bitN (a.denote i r.carryRoot) := by
  simp only [Row.check, checkTruth, Bool.and_eq_true, List.all_eq_true, beq_iff_eq] at h
  obtain ⟨⟨hs,hc⟩,hall,hwidth⟩ := h
  let g := fun (j : Nat) => a.denote i (r.pins[j]?.getD 0)
  let f := bool3 (g 0) (g 1) (g 2)
  have he : ∀ j < r.pins.size, f j = g j := by
    intro j hj
    rw [hwidth] at hj
    have hh : j = 0 ∨ j = 1 ∨ j = 2 := by omega
    rcases hh with rfl | rfl | rfl <;> simp [f, bool3]
  have H := hall (g 0) (by cases g 0 <;> simp) (g 1) (by cases g 1 <;> simp)
    (g 2) (by cases g 2 <;> simp)
  have ha : allowed r.pins f = true := by
    apply List.all_eq_true.mpr
    intro j hj
    have hj' : j < r.pins.size := by rw [hwidth]; simp at hj; omega
    have hx := he j hj'
    rw [hx]
    dsimp [g]
    split <;> rename_i hh
    · simp [hh]
    · split <;> rename_i hq
      · simp [hq]
      · rfl
  change (!allowed r.pins f || _) = true at H
  simp only [ha, Bool.not_true, Bool.false_or, beq_iff_eq] at H
  have SH := evalCongr r.sumExpr f g a r.pins r.sumRoot hs he
  have CH := evalCongr r.carryExpr f g a r.pins r.carryRoot hc he
  change _ = bitN (r.sumExpr.eval f) + 2 * bitN (r.carryExpr.eval f) at H
  rw [SH,CH] at H
  rw [verifySound a r.pins i r.sumExpr _ hs, verifySound a r.pins i r.carryExpr _ hc] at H
  exact H

end AffinityEngine.FreeCutTruth
