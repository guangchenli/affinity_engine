import FreshBoothBase
open PacSat AffinityEngine.FreeCutTruth
open AffinityEngine.FreshBoothBase AffinityEngine.BoothArithmetic

namespace AffinityEngine.SignedArithmetic

theorem valNot (l : List Bool) : val (l.map (fun b => !b)) = 2^l.length - 1 - val l := by
  induction l with
  | nil => simp [val]
  | cons h t ih =>
    simp only [List.map_cons,List.length_cons,pow_succ,val,ih]
    cases h <;> simp [Bool.not, bitN, bi] <;> ring

/-- A sign-gated ones' complement is the negated magnitude: the row bit is
    ``σ ∧ ¬m_k`` and the row value (with the sign token) is ``-σ M``. -/
def codeNeg (q : Quad) : Int := -bi q.p0
def muxNeg (q t : Quad) : Bool := q.p0 && !t.p0

/-- The positive single-bit cross row ``q = s_a ∧ s_b``: the row bit is the
    AND of the two operand signs, read straight from the control quad. -/
def muxCross (q t : Quad) : Bool := q.p0 && q.p1

/-- ``bi`` of an AND is the product of the ``bi`` values (0/1 arithmetic). -/
theorem andBi (a b : Bool) : bi (a && b) = bi a * bi b := by
  cases a <;> cases b <;> decide

/-- Canonical ``S_a S_b`` cross contribution, exposed to the emitters. -/
def crossBi (a b : Bool) : Int := bi a * bi b

theorem pickWordNeg (q : Quad) (ls : List Quad) :
    vw ls (muxNeg q) + bi q.p0 - (2:Int)^ls.length * bi q.p0 = codeNeg q * vw ls Quad.p0 := by
  rcases q with ⟨a,b,c,d⟩
  cases a
  · have e : muxNeg ⟨false,b,c,d⟩ = fun _ => false := by funext t; rfl
    simp only [e,vw,zeroVal,codeNeg,bi,bitN]
    norm_num
  · have e : muxNeg ⟨true,b,c,d⟩ = fun t => !t.p0 := by funext t; rfl
    have hv : vw ls (fun t => !t.p0) = 2^ls.length - 1 - vw ls Quad.p0 := by
      simp only [vw]
      rw [show ls.map (fun t => !t.p0) = (ls.map Quad.p0).map (fun b => !b) by
        rw [List.map_map]; rfl]
      simpa [List.length_map, vw] using valNot (ls.map Quad.p0)
    rw [e, hv]
    simp only [codeNeg,bi,bitN]
    norm_num
    ring

/-- Non-negative modular bit bridge: an ``Int`` modular equality between a
    ``Nat`` total and the signed product yields the bit-bearing ``Nat`` equality
    against the non-negative representative ``Int.toNat (y % 2^q)``. -/
theorem signedModBridge (x p q : Nat) (y : Int) (hpq : p ≤ q)
    (h : (Int.ofNat x) % (2:Int)^p = y % (2:Int)^p) :
    x % 2^p = Int.toNat (y % (2:Int)^q) % 2^p := by
  have hcast : (Int.ofNat x) % (2:Int)^p = Int.ofNat (x % 2^p) := by
    simp [Int.emod_def]
  have hnonneg : 0 ≤ y % (2:Int)^q := Int.emod_nonneg _ (by positivity)
  have htoNat : (Int.ofNat (Int.toNat (y % (2:Int)^q))) = y % (2:Int)^q :=
    Int.toNat_of_nonneg hnonneg
  have hstack : Int.ofNat (Int.toNat (y % (2:Int)^q)) % (2:Int)^p = y % (2:Int)^p := by
    have hdvd : (2:Int)^p ∣ (2:Int)^q := pow_dvd_pow (2:Int) hpq
    rw [htoNat, Int.emod_emod_of_dvd _ hdvd]
  have hcast2 : Int.ofNat (Int.toNat (y % (2:Int)^q)) % (2:Int)^p =
      Int.ofNat (Int.toNat (y % (2:Int)^q) % 2^p) := by
    simp [Int.emod_def]
  have hcomb : y % (2:Int)^p = Int.ofNat (Int.toNat (y % (2:Int)^q) % 2^p) :=
    hstack.symm.trans hcast2
  rw [hcast, hcomb] at h
  exact Int.ofNat_inj.mp h

#print axioms pickWordNeg
#print axioms signedModBridge
end AffinityEngine.SignedArithmetic
