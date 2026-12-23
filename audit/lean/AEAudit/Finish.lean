/-
AEAudit.Finish: the auditor-owned composition lemma (design document §3).

`finish` is the only way a delivered package may bridge its private proof chain
to the canonical target.  It consumes the two facts the design requires and
nothing else:

* `retained`   — the raw request's selected output is the low bit of the
  witness total `T` (`po R i = some (bit (T i) R.resultBit)`);
* `normalized` — `T` agrees with the canonical `result R` on the low
  `resultBit+1` bits.

`finish` derives `Claim R`.  It never inspects the definitions of `T`; a
package's own `product`/`result`/`source` names cannot enter the conclusion.
-/
import AEAudit.Semantics

namespace AEAudit

/-- `x % 2^(k+1) = y % 2^(k+1)` gives the `k`-th bits. -/
theorem finish {T : (Nat → Bool) → Nat} (R : Request)
    (retained : ∀ i : Nat → Bool, po R i = some (bit (T i) R.resultBit))
    (normalized : ∀ i : Nat → Bool,
      T i % 2 ^ (R.resultBit + 1) = result R i % 2 ^ (R.resultBit + 1)) :
    Claim R := by
  intro i
  rw [retained i]
  exact congrArg some (bit_eq_of_mod (normalized i))

end AEAudit
