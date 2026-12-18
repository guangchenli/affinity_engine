import Mathlib.Algebra.BigOperators.Group.Finset.Basic
import Mathlib.Tactic.Ring
import Mathlib.Tactic.NormNum
open scoped BigOperators

namespace AffinityEngine.BoothArithmetic

def bval (x : Nat → Bool) (j : Nat) : Int := if x j then 1 else 0
def overlap (x : Nat → Bool) : Nat → Int
  | 0 => 0
  | j+1 => bval x (3*j+2)
def block (x : Nat → Bool) (j : Nat) : Int :=
  bval x (3*j) + 2*bval x (3*j+1) + 4*bval x (3*j+2)
def digit (x : Nat → Bool) (j : Nat) : Int :=
  overlap x j + bval x (3*j) + 2*bval x (3*j+1) - 4*bval x (3*j+2)
def word (x : Nat → Bool) (n : Nat) : Int :=
  ∑ j ∈ Finset.range n, bval x j * (2:Int)^j

theorem oneDigit (x : Nat → Bool) (j : Nat) :
    digit x j * (8:Int)^j =
      block x j * (8:Int)^j + overlap x j * (8:Int)^j -
        overlap x (j+1) * (8:Int)^(j+1) := by
  simp only [digit,block,overlap,pow_succ]
  ring

theorem packed (x : Nat → Bool) (k : Nat) :
    (∑ j ∈ Finset.range k, digit x j * (8:Int)^j) =
      (∑ j ∈ Finset.range k, block x j * (8:Int)^j) - overlap x k * (8:Int)^k := by
  induction k with
  | zero => simp [overlap]
  | succ k ih =>
    rw [Finset.sum_range_succ, Finset.sum_range_succ, ih, oneDigit]
    ring

theorem wordBlocks (x : Nat → Bool) (k : Nat) :
    (∑ j ∈ Finset.range k, block x j * (8:Int)^j) = word x (3*k) := by
  induction k with
  | zero => simp [word]
  | succ k ih =>
    have E : 3*(k+1) = ((3*k+1)+1)+1 := by omega
    rw [Finset.sum_range_succ,ih]
    change word x (3*k) + block x k * (8:Int)^k = word x (3*(k+1))
    rw [E]
    simp only [word, Finset.sum_range_succ]
    have powBlock : (2:Int)^(3*k) = (8:Int)^k := by
      rw [pow_mul]
      norm_num
    rw [pow_succ, pow_succ, pow_succ]
    simp only [powBlock, block]
    have s1 : 3*k+1+1 = 3*k+2 := by omega
    rw [s1]
    ring

theorem decode (x : Nat → Bool) (k : Nat) (padded : overlap x k = 0) :
    (∑ j ∈ Finset.range k, digit x j * (8:Int)^j) = word x (3*k) := by
  rw [packed, wordBlocks, padded]
  ring

theorem productColumns (x : Nat → Bool) (y : Int) (k : Nat)
    (padded : overlap x k = 0) :
    (∑ j ∈ Finset.range k, (digit x j * (8:Int)^j) * y) = word x (3*k) * y := by
  have distribution (n : Nat) :
      (∑ j ∈ Finset.range n, (digit x j * (8:Int)^j) * y) =
      (∑ j ∈ Finset.range n, digit x j * (8:Int)^j) * y := by
    induction n with
    | zero => simp
    | succ n ih =>
      rw [Finset.sum_range_succ, Finset.sum_range_succ, ih, add_mul]
  rw [distribution, decode x k padded]

/-- A sign-controlled ones' complement row followed by its correction is signed magnitude.
    This includes the negative representation of zero. -/
theorem correctInvertedRow (neg : Bool) (mag : Int) :
    (if neg then -mag-1 else mag) + (if neg then 1 else 0) =
    (if neg then -mag else mag) := by
  cases neg <;> simp

/-- The signed word value ``S_w(x) = x - 2^w x_{w-1}``. -/
def wordS (x : Nat → Bool) (n : Nat) : Int := word x n - (2:Int)^n * bval x (n-1)

theorem wordS_eq (x : Nat → Bool) (n : Nat) :
    wordS x n = word x n - (2:Int)^n * bval x (n-1) := rfl

theorem overlapSucc (x : Nat → Bool) (k : Nat) :
    overlap x (k+1) = bval x (3*k+2) := rfl

/-- Under the MSB-extended recoder the Booth digits decode to the *signed* operand
    value: ``Σ digit_j 8^j = S_{3k}(x)``. -/
theorem decodeS (x : Nat → Bool) (k : Nat) (hk : 1 ≤ k) :
    (∑ j ∈ Finset.range k, digit x j * (8:Int)^j) = wordS x (3*k) := by
  rw [packed, wordBlocks]
  have hov : overlap x k = bval x (3*k-1) := by
    cases k with
    | zero => omega
    | succ m => rw [overlapSucc]; congr 1
  rw [hov]
  have hpow : (8:Int)^k = (2:Int)^(3*k) := by
    rw [show (8:Int) = 2^3 by norm_num, ← pow_mul]
  unfold wordS
  rw [hpow]
  ring

theorem productColumnsS (x : Nat → Bool) (y : Int) (k : Nat) (hk : 1 ≤ k) :
    (∑ j ∈ Finset.range k, (digit x j * (8:Int)^j) * y) = wordS x (3*k) * y := by
  have distribution (n : Nat) :
      (∑ j ∈ Finset.range n, (digit x j * (8:Int)^j) * y) =
      (∑ j ∈ Finset.range n, digit x j * (8:Int)^j) * y := by
    induction n with
    | zero => simp
    | succ n ih =>
      rw [Finset.sum_range_succ, Finset.sum_range_succ, ih, add_mul]
  rw [distribution k, decodeS x k hk]

/-- MSB extension of the signed word: if every bit from ``n`` up repeats the
    bit ``n-1`` (the operands are sign-extended to ``N ≥ n``), then the ``N``-bit
    signed word equals the ``n``-bit signed word. This lets a sparse recoder
    relate its Booth word (width ``stride * n_rows``) to the ``nr``-bit operand
    value ``S_nr``. -/
theorem wordS_extend (x : Nat → Bool) (n N : Nat)
    (hn : 0 < n) (hN : n ≤ N)
    (hx : ∀ k, n ≤ k → x k = x (n-1)) :
    wordS x N = wordS x n := by
  have hstep : ∀ m, n ≤ m → wordS x (m+1) = wordS x m := by
    intro m hm
    have hlast : x (m-1) = x (n-1) := by
      by_cases he : m = n
      · subst m; rfl
      · exact hx (m-1) (by omega)
    have hbit : bval x m = bval x (m-1) := by
      simp only [bval, hx m hm, hlast]
    simp only [wordS, word, Finset.sum_range_succ, Nat.add_sub_cancel, pow_succ]
    rw [hbit]; ring
  obtain ⟨d, rfl⟩ := Nat.exists_eq_add_of_le hN
  induction d with
  | zero => simp
  | succ d ih =>
    rw [show n + (d+1) = (n+d)+1 by omega, hstep (n+d) (by omega), ih (by omega)]

/-- Zero extension of the unsigned word: if every bit from ``n`` up is ``false``
    (the operand is zero-extended to ``N ≥ n``), the ``N``-bit word equals the
    ``n``-bit word. The unsigned counterpart of ``wordS_extend``, used to relate
    a padded Booth recoder word to its logical ``na``-bit operand. -/
theorem word_extend (x : Nat → Bool) (n N : Nat)
    (hN : n ≤ N) (hx : ∀ k, n ≤ k → x k = false) :
    word x N = word x n := by
  have hstep : ∀ m, n ≤ m → word x (m+1) = word x m := by
    intro m hm
    have hb : bval x m = 0 := by simp only [bval, hx m hm]; rfl
    simp only [word, Finset.sum_range_succ, hb, zero_mul, add_zero]
  obtain ⟨d, rfl⟩ := Nat.exists_eq_add_of_le hN
  induction d with
  | zero => simp
  | succ d ih =>
    rw [show n + (d+1) = (n+d)+1 by omega, hstep (n+d) (by omega), ih (by omega)]

#print axioms decodeS
#print axioms productColumnsS
#print axioms wordS_extend
#print axioms word_extend
end AffinityEngine.BoothArithmetic
