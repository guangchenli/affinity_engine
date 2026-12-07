import P63ColdFiniteMux
import P63ColdLinearTrace
open PacSat PowerSCA.FreeCutTruth PowerSCA.P63ColdLinearTrace
open PowerSCA.P63ColdFiniteMux PowerSCA.P63ColdFreshBoothBase
namespace PowerSCA.P63ColdAffineCertificate

structure T where
  lit : Nat       -- 0 is the affine constant, not the zero AIG wire.
  coef : Int
  body : Expr

structure Rel where
  pins : Array Nat
  terms : List T

def toLinear (r : Rel) : Linear :=
  r.terms.map fun t => (t.lit,t.coef)

def textValue (env : Nat → Bool) : List T → Int
  | [] => 0
  | t::ts => t.coef * (if t.lit=0 then 1 else bi (t.body.eval env)) + textValue env ts

def forms (g : Aig) (pins : Array Nat) (t : T) : Bool :=
  if t.lit=0 then true else verify g pins t.lit t.body

def check (g : Aig) (r : Rel) : Bool :=
  r.terms.all (forms g r.pins) &&
  (allBits r.pins.size).all (fun b => textValue (lookup b) r.terms == 0)

private theorem valOf (g : Aig) (i : Nat → Bool) (pins : Array Nat) (ts : List T)
    (ok : ts.all (forms g pins) = true) :
    eval (valuation g i) (ts.map (fun t => (t.lit,t.coef))) =
    textValue (fun k => g.denote i (pins[k]?.getD 0)) ts := by
  induction ts with
  | nil => rfl
  | cons t ts ih =>
    simp only [List.all_cons,Bool.and_eq_true] at ok
    simp only [List.map_cons,eval,textValue,ih ok.2]
    by_cases H : t.lit=0
    · simp [valuation,H]
    · have V : verify g pins t.lit t.body = true := by simpa [forms,H] using ok.1
      have P := verifySound g pins i t.body t.lit V
      simp only [valuation,H,if_false,P]

theorem valid (g : Aig) (i : Nat → Bool) (r : Rel) (ok : check g r = true) :
    eval (valuation g i) (toLinear r) = 0 := by
  simp only [check,Bool.and_eq_true] at ok
  let b := r.pins.toList.map (g.denote i)
  have M : b.length = r.pins.size := by simp [b]
  have H : b ∈ allBits r.pins.size := M ▸ enumerate b
  have B := List.all_eq_true.mp ok.2 b H
  have T : lookup b = fun j => g.denote i (r.pins[j]?.getD 0) := by
    funext j
    simp only [b,lookup,List.getElem?_map,Array.getElem?_toList]
    cases A : r.pins[j]? <;> simp [A,Aig.denote_zero]
  simpa only [toLinear,valOf g i r.pins r.terms ok.1,T,beq_iff_eq] using B

def moves (rs : List (Int × Rel)) : List Move :=
  rs.map (fun (c,x) => (c,toLinear x))

theorem traceSound (g : Aig) (i : Nat → Bool) (initial final : Linear)
    (rs : List (Int × Rel)) (K : rs.all (fun q=>check g q.2) = true)
    (V : run initial (moves rs) = final) :
    eval (valuation g i) initial = eval (valuation g i) final := by
  apply sound _ _ _ _ _ V
  intro m hm
  unfold moves at hm
  obtain ⟨q,hq,rfl⟩ := List.mem_map.mp hm
  exact valid g i q.2 (List.all_eq_true.mp K q hq)
end PowerSCA.P63ColdAffineCertificate
