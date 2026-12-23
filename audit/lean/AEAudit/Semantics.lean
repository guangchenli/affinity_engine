/-
AEAudit: the auditor-owned canonical semantics (M5 design decision §1–§3).

This module is part of the *trusted installation*: it is shipped with the
out-of-library audit package, never with the generator.  It fixes the one and
only interpretation of a trusted request `R` (the raw AIG plus the
specification), so a delivered `AffinityEngine.[P.]End2End.mult` / `.mac` can
only be signed off when its kernel type is exactly `AEAudit.Claim R`.

The elements are:

* `Bit`, `Operand`, `Request` — pure data, built by the auditor from the two
  trusted byte strings (`--raw`, `--spec`); the package never re-derives them
  from a producer-controlled manifest.
* `bitValue`, `u`, `v`, `result`, `bit`, `po`, `Claim` — the mathematical
  semantics of the design document §1 (verbatim), reading the graph through the
  trusted `PacSat.Aig.denote`.
* `bit_eq_of_mod` — the low-bit congruence the composition lemma `finish`
  needs: the `k`-th bit depends only on the value modulo `2^(k+1)`.
-/
import PacSat.Aig

namespace AEAudit

/-- A specification bit: a primary-input read (`pi p` reads `i (2*(p+1))`) or a
tied constant.  The primary-input encoding matches `PacSat.Aig.denote`. -/
inductive Bit where
  | pi (index : Nat)
  | const (value : Bool)
  deriving DecidableEq, Repr, Inhabited

/-- One operand of the specification: its signedness, width, and LSB-first bit
list.  `width` is always the length of `bits` (checked by the auditor). -/
structure Operand where
  signed : Bool
  width  : Nat
  bits   : List Bit
  deriving Repr, Inhabited

/-- A trusted request: the raw AIG (`graph`), the result window, and the two
(or three) operands.  `aBits`/`bBits` of `graph` are deliberately empty — the
operand layout lives here, where the auditor put it. -/
structure Request where
  graph       : PacSat.Aig
  resultWidth : Nat
  resultBit   : Nat
  outputIndex : Nat
  a           : Operand
  b           : Operand
  c           : Option Operand
  deriving Inhabited

/-- `Bool` as `Nat`. -/
def boolToNat (b : Bool) : Nat := if b then 1 else 0

/-- Value of one specification bit under an input assignment. -/
def bitValue (i : Nat → Bool) : Bit → Bool
  | .pi p    => i (2 * (p + 1))
  | .const t => t

/-- The unsigned value `u(X,i) = Σ_j 2^j * bitValue(X.bits[j], i)`. -/
def u (i : Nat → Bool) (x : Operand) : Nat :=
  (List.range x.width).foldl
    (fun acc j =>
      acc + 2 ^ j * boolToNat (((x.bits[j]?).map (bitValue i)).getD false)) 0

/-- The (signed) value `v(X,i)`; a signed operand subtracts `2^width` times its
sign bit. -/
def v (i : Nat → Bool) (x : Operand) : Int :=
  (u i x : Int) -
    (if x.signed then
       (2 : Int) ^ x.width *
         (boolToNat (((x.bits[x.width - 1]?).map (bitValue i)).getD false) : Int)
     else 0)

/-- The addend value (0 when absent). -/
def addendValue (i : Nat → Bool) (c : Option Operand) : Int :=
  match c with
  | none   => 0
  | some x => v i x

/-- `result(R,i) = toNat ((v(A,i) * v(B,i) + v(C,i)) mod 2^W)`. -/
def result (R : Request) (i : Nat → Bool) : Nat :=
  Int.toNat ((v i R.a * v i R.b + addendValue i R.c) % (2 : Int) ^ R.resultWidth)

/-- The requested result bit `bit(x,k) = (x / 2^k) % 2 = 1`. -/
def bit (x k : Nat) : Bool := x.testBit k

/-- The selected raw-AIG output, kept as an `Option` so an out-of-range index
cannot silently fall back to `false`. -/
def po (R : Request) (i : Nat → Bool) : Option Bool :=
  (R.graph.outputs[R.outputIndex]?).map (PacSat.Aig.denote R.graph i)

/-- The closed, canonical target of a trusted request. -/
def Claim (R : Request) : Prop :=
  ∀ i : Nat → Bool, po R i = some (bit (result R i) R.resultBit)

/-- The `k`-th bit depends only on the value modulo `2^(k+1)`. -/
theorem testBit_of_mod_eq {x y k : Nat} (h : x % 2 ^ (k + 1) = y % 2 ^ (k + 1)) :
    x.testBit k = y.testBit k := by
  have hx : x.testBit k = (x % 2 ^ (k + 1)).testBit k := by
    rw [Nat.testBit_mod_two_pow]; simp
  have hy : y.testBit k = (y % 2 ^ (k + 1)).testBit k := by
    rw [Nat.testBit_mod_two_pow]; simp
  rw [hx, hy, h]

/-- `bit` version of `testBit_of_mod_eq` (the public name the composition lemma
uses). -/
theorem bit_eq_of_mod {x y k : Nat} (h : x % 2 ^ (k + 1) = y % 2 ^ (k + 1)) :
    bit x k = bit y k := testBit_of_mod_eq h

end AEAudit
