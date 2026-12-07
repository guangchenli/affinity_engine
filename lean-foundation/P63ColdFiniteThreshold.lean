import P63ColdFiniteMux
import P63ColdLinearTrace
open PacSat PowerSCA.FreeCutTruth PowerSCA.P63ColdLinearTrace
open PowerSCA.P63ColdFiniteMux PowerSCA.P63ColdFreshBoothBase
namespace PowerSCA.P63ColdFiniteThreshold
structure Cert where
  pins : Array Nat
  root : Nat
  body : Expr
  offset : Int
  terms : Linear
  threshold : Int
  lower : Bool

def symbolic (c : Cert) : Linear :=
  [(0,c.offset)] ++ c.terms.map (fun (k,v) => (c.pins[k]?.getD 0,v))

def bitsOk (c : Cert) : Bool := c.terms.all (fun t => c.pins[t.1]?.getD 0 != 0)

def expectation (lower : Bool) (t v : Int) : Bool :=
  if lower then decide (v<t) else decide (t≤v)

def ctVal (env : Nat → Bool) (c : Cert) : Int :=
  c.offset + eval (fun k => bi (env k)) c.terms

def compatible (c : Cert) (b : List Bool) : Bool :=
  c.body.eval (lookup b) == expectation c.lower c.threshold (ctVal (lookup b) c)

def check (g : Aig) (c : Cert) : Bool :=
  (verify g c.pins c.root c.body && bitsOk c) && (allBits c.pins.size).all (compatible c)

private theorem maps (g : Aig) (i : Nat → Bool) (p : Array Nat) (xs : Linear)
    (H : xs.all (fun t => p[t.1]?.getD 0 != 0) = true) :
    eval (valuation g i) (xs.map fun (k,v) => (p[k]?.getD 0,v)) =
    eval (fun k => bi (g.denote i (p[k]?.getD 0))) xs := by
  induction xs with
  | nil => rfl
  | cons x xs ih =>
    rcases x with ⟨k,v⟩
    simp only [List.all_cons,Bool.and_eq_true, bne_iff_ne] at H
    simp only [List.map_cons,eval,valuation,if_neg H.1,ih H.2]

theorem sound (g : Aig) (i : Nat → Bool) (c : Cert) (ok : check g c = true) :
    g.denote i c.root = expectation c.lower c.threshold (eval (valuation g i) (symbolic c)) := by
  simp only [check,Bool.and_eq_true] at ok
  let b := c.pins.toList.map (g.denote i)
  have M : b.length = c.pins.size := by simp [b]
  have H : b ∈ allBits c.pins.size := M ▸ enumerate b
  have B := List.all_eq_true.mp ok.2 b H
  have T : lookup b = fun j => g.denote i (c.pins[j]?.getD 0) := by
    funext j
    simp only [b,lookup,List.getElem?_map,Array.getElem?_toList]
    cases A : c.pins[j]? <;> simp [A,Aig.denote_zero]
  simp only [compatible,T,beq_iff_eq] at B
  rw [symbolic,evalAppend,maps g i c.pins c.terms ok.1.2]
  have C := (verifySound g c.pins i c.body c.root ok.1.1).symm.trans B
  simpa only [ctVal,eval,valuation,if_true,mul_one,add_zero] using C
end PowerSCA.P63ColdFiniteThreshold
