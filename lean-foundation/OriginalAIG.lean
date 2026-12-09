import PacSat.Aiger

open PacSat
namespace AffinityEngine.Original

/-- An arithmetic extension has exactly the same primary input and gate prefix. -/
def prefixCheck (a b : Aig) : Bool :=
  (a.ninputs == b.ninputs) &&
  ((List.range a.ands.size).all fun k => a.ands[k]? == b.ands[k]?)

theorem prefixDenote {a b : Aig} (h : prefixCheck a b = true)
    (i : Nat → Bool) (l : Nat) (hl : l < 2 * a.M) :
    a.denote i l = b.denote i l := by
  simp only [prefixCheck, Bool.and_eq_true, beq_iff_eq, List.all_eq_true] at h
  obtain ⟨hn, hg⟩ := h
  induction l using Nat.strongRecOn with
  | ind l ih =>
    conv_lhs => rw [Aig.denote]
    conv_rhs => rw [Aig.denote]
    by_cases odd : l % 2 = 1
    · simp [odd, ih (l - 1) (by omega) (by omega)]
    by_cases zero : l = 0
    · simp [odd, zero]
    by_cases input : l ≤ 2 * a.ninputs
    · simp [odd, zero, ← hn, input]
    simp only [odd, zero, ← hn, input, dite_false, ite_false]
    have hk : l / 2 - a.ninputs - 1 < a.ands.size := by
      unfold Aig.M at hl
      omega
    rw [← hg _ (List.mem_range.mpr hk)]
    split
    · rfl
    · rename_i rr hr
      by_cases h0 : rr.1 < l <;> by_cases h1 : rr.2 < l
      · rw [dif_pos h0, dif_pos h1, dif_pos h0, dif_pos h1, ih _ h0 (by omega), ih _ h1 (by omega)]
      · simp [h0, h1]
      · simp [h0]
      · simp [h0]

end AffinityEngine.Original
