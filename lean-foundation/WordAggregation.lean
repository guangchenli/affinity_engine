import FreeCutTruth
import OriginalAIG
open PacSat AffinityEngine.FreeCutTruth AffinityEngine.Original

namespace AffinityEngine.WordAggregation

/-- The LSB-first integer value of a list of bits: bit `k` has weight `2^k`.
    This is the "paste the per-position bits into a word" operation used to
    combine the independently proved result bits of a whole word. -/
def wordOfBits : List Bool → Nat
  | [] => 0
  | b :: bs => bitN b + 2 * wordOfBits bs

/-- The whole word read off the AIG `source` at the output literals `poLits`
    (LSB-first), under the input assignment `i`. -/
def outputWord (source : Aig) (poLits : List Nat) (i : Nat → Bool) : Nat :=
  wordOfBits (poLits.map (source.denote i))

theorem wordOfBits_append (xs ys : List Bool) :
    wordOfBits (xs ++ ys) = wordOfBits xs + 2^xs.length * wordOfBits ys := by
  induction xs with
  | nil => simp [wordOfBits]
  | cons b bs ih => simp only [List.cons_append, List.length_cons, wordOfBits, ih, pow_succ]; ring

/-- A single bit of a `0/1` value, as produced by the per-bit end-to-end
    theorems (`decide (n % 2 = 1)`). -/
theorem bitN_decide (m : Nat) (h : m ≤ 1) : bitN (decide (m = 1)) = m := by
  rcases Nat.le_one_iff_eq_zero_or_eq_one.mp h with rfl | rfl <;> decide

/-- Splitting off the top bit of `N % 2^(W+1)`. -/
theorem mod_pow_succ (N W : Nat) :
    N % 2^(W+1) = N % 2^W + 2^W * (N / 2^W % 2) := by
  rw [pow_succ, Nat.mod_mul]

/-- The bit-to-`Nat` pasting lemma: a word assembled from the low `W` bits of
    `N` (LSB-first) is exactly `N % 2^W`, the modular wraparound result. -/
theorem mod_pow_eq_wordOfBits (N W : Nat) :
    wordOfBits ((List.range W).map (fun k => decide ((N / 2^k) % 2 = 1))) = N % 2^W := by
  induction W with
  | zero => simp [wordOfBits, Nat.mod_one]
  | succ W ih =>
    rw [List.range_succ, List.map_append, List.map_cons, List.map_nil]
    rw [wordOfBits_append, ih]
    simp only [List.length_map, List.length_range]
    have hw : wordOfBits [decide ((N / 2^W) % 2 = 1)] =
        bitN (decide ((N / 2^W) % 2 = 1)) := by simp [wordOfBits]
    have hb : bitN (decide ((N / 2^W) % 2 = 1)) = (N / 2^W) % 2 :=
      bitN_decide _ (Nat.le_of_lt_succ (Nat.mod_lt _ (by norm_num)))
    rw [hw, hb, mod_pow_succ]

#print axioms mod_pow_eq_wordOfBits
end AffinityEngine.WordAggregation
