import OriginalAIG
import CarryArithmetic
import LinearTrace
import IntervalBridge
open PacSat AffinityEngine.WeightedTraceGeneric
namespace AffinityEngine.SearchArithmetic

def InCarry (q guess width : Int) : Prop :=
  guess ≤ q ∧ q ≤ guess + width

theorem init : InCarry 0 0 0 := by unfold InCarry; decide

theorem quotientAt (below middle : Nat) (a b : Nat) :
    (below + 2^a * middle) / 2^(a+b) = (below / 2^a + middle) / 2^b := by
  rw [pow_add,←Nat.div_div_eq_div_mul,Nat.add_mul_div_left _ _ (by positivity)]

theorem intQuotientAt (below middle : Nat) (a b : Nat) :
    Int.ofNat ((below + 2^a * middle) / 2^(a+b)) =
      (Int.ofNat (below / 2^a) + Int.ofNat middle) / (2:Int)^b := by
  rw [quotientAt]
  change (↑((below / 2^a + middle)/2^b) : Int) = _
  push_cast <;> rfl

/-- Compose an exact or interval carry with a locally checked window bound. -/
theorem bridge (q mid src sw dst tw d : Int) (D : 0<d)
    (source : InCarry q src sw)
    (lo : 0 ≤ src+mid-d*dst)
    (hi : src+mid-d*dst < (tw+1)*d-sw) :
    InCarry ((q+mid)/d) dst tw := by
  obtain ⟨h1,h2⟩ := source
  have h : q+mid-d*dst < (tw+1)*d := by omega
  constructor
  · rw [Int.le_ediv_iff_mul_le D,Int.mul_comm dst d]
    omega
  · apply (Int.ediv_le_iff_le_mul D).mpr
    rw [Int.add_mul (dst) tw d]
    have a : (tw+1)*d = tw*d+d := by ring
    rw [a] at h
    rw [Int.mul_comm dst d]
    omega

/-- The exact carry correction at an abstract endpoint is determined only
    by the previous boundary's one-unit residual. -/
theorem correction (d r : Int) (u : Nat)
    (D : 0<d) (U : u ≤ 1)
    (lo : -1 ≤ r) (hi : r < d)
    (lower : ¬(r = -1 ∧ u=0))
    (upper : ¬(r = d-1 ∧ u=1)) :
    (r + Int.ofNat u) / d = 0 := by
  have B := AffinityEngine.IntervalBridge.correctUnit d r u U lo hi lower upper
  have lo0 : 0 ≤ (r+Int.ofNat u)/d := (Int.le_ediv_iff_mul_le D).mpr (by simpa using B.1)
  have hi0 : (r+Int.ofNat u)/d < 1 := (Int.ediv_lt_iff_lt_mul D).mpr (by simpa using B.2)
  omega

theorem exactFromCorrection (q mid src dst d : Int) (u : Nat)
    (D : 0<d) (state : q = src + Int.ofNat u)
    (C : (src+mid-d*dst+Int.ofNat u)/d=0) :
    (q+mid)/d = dst := by
  have e : q+mid = (src+mid-d*dst+Int.ofNat u)+d*dst := by omega
  rw [e,Int.add_mul_ediv_left _ _ (by omega),C,zero_add]

#print axioms quotientAt
#print axioms bridge
#print axioms correction
#print axioms exactFromCorrection
end AffinityEngine.SearchArithmetic

namespace AffinityEngine.SearchArithmetic
open AffinityEngine.FreeCutTruth
def prefixWord (v : Nat) (b : Bool) : Nat := 2*v + bitN b

theorem appendLT (a b : Nat) (x y : Bool) :
  decide (prefixWord a x < prefixWord b y) =
    (decide (a < b) || (decide (a = b) && (!x && y))) := by
  unfold prefixWord
  cases x <;> cases y <;> simp only [bitN] <;>
    by_cases h : a<b <;> by_cases e : a=b <;>
    simp [h,e] <;> omega

theorem appendEQ (a b : Nat) (x y : Bool) :
  decide (prefixWord a x = prefixWord b y) =
    (decide (a = b) && (x == y)) := by
  unfold prefixWord
  cases x <;> cases y <;> simp only [bitN] <;>
    by_cases e : a=b <;> simp [e] <;> omega

end AffinityEngine.SearchArithmetic

namespace AffinityEngine.SearchArithmetic
open AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.LinearTrace
theorem affinePrefix (a b : Aig) (P : prefixCheck a b = true) (i : Nat → Bool)
    (coefficients : Linear)
    (B : coefficients.all (fun x => decide (x.1 < 2*a.M)) = true) :
  eval (valuation a i) coefficients = eval (valuation b i) coefficients := by
  induction coefficients with
  | nil => rfl
  | cons x xs ih =>
    rcases x with ⟨l,c⟩
    simp only [List.all_cons,Bool.and_eq_true,decide_eq_true_eq] at B
    simp only [eval, ih B.2]
    by_cases zl : l = 0
    · simp [valuation,zl]
    · simp only [valuation,if_neg zl,prefixDenote P i l B.1]

theorem equalAffine (a : Aig) (i : Nat → Bool) (l r : Linear)
    (H : normal l = normal r) :
    eval (valuation a i) l = eval (valuation a i) r := by
  exact (evalNormal _ _).symm.trans ((congrArg (eval (valuation a i)) H).trans (evalNormal _ _))

end AffinityEngine.SearchArithmetic

namespace AffinityEngine.SearchArithmetic
/-- Numeric translations are proved once, without expanding the checked word. -/
theorem lowerShift (x threshold offset : Int) (h : ¬ x < threshold) :
    threshold+offset ≤ x+offset := by omega

theorem upperShift (x threshold offset : Int) (h : ¬ threshold ≤ x) :
    x+offset < threshold+offset := by omega

theorem upperShiftLt (x threshold offset : Int) (h : x < threshold) :
    x+offset < threshold+offset := by omega

theorem shiftedLess (x t c : Int) :
    decide (x<t) = decide (x+c < t+c) := by
  by_cases A : x<t
  · have B : x+c<t+c := by omega
    simp [A,B]
  · have B : ¬ x+c<t+c := by omega
    simp [A,B]

theorem shiftedLe (x t c : Int) :
    decide (t≤x) = decide (t+c≤x+c) := by
  by_cases A : t≤x
  · have B : t+c≤x+c := by omega
    simp [A,B]
  · have B : ¬ t+c≤x+c := by omega
    simp [A,B]

theorem shiftedNatLess (x t : Nat) (c : Int) :
    decide (x<t) = decide (Int.ofNat x+c < Int.ofNat t+c) := by
  change decide (x<t) = decide ((x:Int)+c < (t:Int)+c)
  have E : decide (x<t) = decide ((x:Int)<(t:Int)) := by
    by_cases A : x<t
    · have B : (x:Int)<(t:Int) := by exact_mod_cast A
      simp [A,B]
    · have B : ¬ (x:Int)<(t:Int) := by exact_mod_cast A
      simp [A,B]
  exact E.trans (shiftedLess _ _ _)

theorem shiftedNatGreater (x t : Nat) (c : Int) :
    (!decide (x<t)) = decide (Int.ofNat t+c ≤ Int.ofNat x+c) := by
  change (!decide (x<t)) = decide ((t:Int)+c ≤ (x:Int)+c)
  by_cases A : x<t
  · have B : (x:Int)<(t:Int) := by exact_mod_cast A
    have C : ¬(t:Int)+c ≤ (x:Int)+c := by omega
    simp [A,C]
  · have B : ¬(x:Int)<(t:Int) := by exact_mod_cast A
    have C : (t:Int)+c ≤ (x:Int)+c := by omega
    simp [A,C]
end AffinityEngine.SearchArithmetic

namespace AffinityEngine.SearchArithmetic
theorem eqWithinUnit (a k : Int) :
    ((!decide (a<k)) && (!decide (k+1≤a))) = decide (a=k) := by
  by_cases L : a<k
  · have N : a≠k := by omega
    simp [L,N]
  · by_cases U : k+1≤a
    · have N : a≠k := by omega
      simp [L,U,N]
    · have E : a=k := by omega
      simp [L,U,E]
theorem andBoth {a b c d : Bool} (h : a=b) (k : c=d) : (a&&c)=(b&&d) := by
  rw [h,k]
end AffinityEngine.SearchArithmetic
