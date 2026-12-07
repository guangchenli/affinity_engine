import Lean.Elab.Tactic.Omega
namespace PowerSCA.P63ColdIntervalBridge

/-- A one-unit carry changes only the two endpoints of a quotient window. -/
theorem correctUnit (d r : Int) (u : Nat) (U : u ≤ 1)
    (lo : -1 ≤ r) (hi : r < d)
    (lower : ¬(r = -1 ∧ u=0))
    (upper : ¬(r = d-1 ∧ u=1)) :
    0 ≤ r + Int.ofNat u ∧ r + Int.ofNat u < d := by
  have Q : u=0 ∨ u=1 := by omega
  rcases Q with e|e <;> subst u
  · change 0 ≤ r+0 ∧ r+0<d
    omega
  · change 0 ≤ r+1 ∧ r+1<d
    omega

theorem quotient (n q d : Nat) (pos : 0<d)
    (lo : 0 ≤ Int.ofNat n - Int.ofNat d * Int.ofNat q)
    (hi : Int.ofNat n - Int.ofNat d * Int.ofNat q < Int.ofNat d) :
    n/d=q := by
  have hl : Int.ofNat (d*q) = Int.ofNat d * Int.ofNat q := rfl
  have hh0 : Int.ofNat (q+1) = Int.ofNat q + 1 := rfl
  have hh1 : Int.ofNat (d*(q+1)) = Int.ofNat d * Int.ofNat (q+1) := rfl
  have hh : Int.ofNat (d*(q+1)) = Int.ofNat d * Int.ofNat q + Int.ofNat d := by
    rw [hh1,hh0,Int.mul_add,Int.mul_one]
  have a : d*q ≤ n := Int.ofNat_le.mp (show Int.ofNat (d*q) ≤ Int.ofNat n by rw [hl]; omega)
  have b : n < d*(q+1) := Int.ofNat_lt.mp (show Int.ofNat n < Int.ofNat (d*(q+1)) by rw [hh]; omega)
  have a' : q ≤ n/d := (Nat.le_div_iff_mul_le pos).mpr (by simpa only [Nat.mul_comm] using a)
  have b' : n/d < q+1 := (Nat.div_lt_iff_lt_mul pos).mpr (by simpa only [Nat.mul_comm] using b)
  omega

#print axioms correctUnit
#print axioms quotient
end PowerSCA.P63ColdIntervalBridge
