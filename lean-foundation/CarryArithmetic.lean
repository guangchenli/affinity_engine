import OriginalAIG
import WeightedTraceGeneric
open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric

namespace AffinityEngine.CarryArithmetic
theorem totalAppend (a : Aig) (i : Nat → Bool) (xs ys : List Term) :
    total a i (xs ++ ys) = total a i xs + total a i ys := by
  induction xs with
  | nil => simp [total]
  | cons x xs ih => simp [total,ih,Nat.add_assoc]

def bump (k : Nat) (r : Term) : Term := (k+r.1,r.2)
theorem totalShift (a : Aig) (i : Nat → Bool) (k : Nat) (ts : List Term) :
    total a i (ts.map (bump k)) = 2^k * total a i ts := by
  induction ts with
  | nil => simp [total]
  | cons x xs ih =>
    simp only [List.map_cons,total,ih,weightAt,bump,Nat.pow_add,Nat.mul_add,Nat.mul_assoc]

theorem totalPrefix (a b : Aig) (e : prefixCheck a b = true) (i : Nat → Bool) (ts : List Term)
    (h : ts.all (fun p => decide (p.2 < 2*a.M)) = true) :
    total a i ts = total b i ts := by
  induction ts with
  | nil => rfl
  | cons x xs ih =>
    simp only [List.all_cons, Bool.and_eq_true, decide_eq_true_eq] at h
    simp only [total,weightAt,ih h.2]
    exact congrArg (fun v => 2^x.1 * bitN v + total b i xs) (prefixDenote e i x.2 h.1)

end AffinityEngine.CarryArithmetic
