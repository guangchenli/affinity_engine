import Mathlib.Algebra.BigOperators.Group.Finset.Basic
import Mathlib.Tactic.Ring
import Mathlib.Tactic.NormNum
open scoped BigOperators

namespace PowerSCA.P63ColdBoothArithmetic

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

#print axioms productColumns
#print axioms correctInvertedRow
end PowerSCA.P63ColdBoothArithmetic
