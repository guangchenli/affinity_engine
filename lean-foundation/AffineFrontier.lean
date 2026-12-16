import WeightedTraceGeneric
import FiniteMux

open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric
open AffinityEngine.FiniteMux
namespace AffinityEngine.AffineFrontier

/-- A weighted-frontier compressor step with separated arithmetic operands and
verification leaves.

The terms are the frontier tokens consumed at a column (their literal plus an
expression over the pins that computes it); `sumRoot`/`carryRoot` are the
produced literals with their expressions over the pins. `check` proves the
full-adder relation by exhaustive truth table over the pins, so the operands may
be reassociated by synthesis without a structural cut ending on them. -/
structure Rel where
  pins : Array Nat
  terms : List (Nat × Expr)
  sumRoot : Nat
  carryRoot : Nat
  sumExpr : Expr
  carryExpr : Expr
  deriving Inhabited

def Rel.check (a : Aig) (r : Rel) : Bool :=
  verify a r.pins r.sumRoot r.sumExpr &&
  verify a r.pins r.carryRoot r.carryExpr &&
  r.terms.all (fun q => verify a r.pins q.1 q.2) &&
  (allBits r.pins.size).all (fun x =>
    (r.terms.map (fun q => bitN (q.2.eval (lookup x)))).sum
      == bitN (r.sumExpr.eval (lookup x)) + 2 * bitN (r.carryExpr.eval (lookup x)))

private theorem mapSum_congr (g : Nat → Bool) (i : Nat → Bool) (a : Aig) :
    ∀ (l : List (Nat × Expr)),
      (∀ q ∈ l, bitN (q.2.eval g) = bitN (a.denote i q.1)) →
      (l.map (fun q => bitN (q.2.eval g))).sum = (l.map (fun q => bitN (a.denote i q.1))).sum
  | [], _ => rfl
  | q :: qs, h => by
    have hq := h q (by simp)
    have hqs : ∀ x ∈ qs, bitN (x.2.eval g) = bitN (a.denote i x.1) := fun x hx => h x (by simp [hx])
    simp only [List.map_cons, List.sum_cons]
    rw [hq, mapSum_congr g i a qs hqs]

theorem relSound (a : Aig) (i : Nat → Bool) (r : Rel) (h : r.check a = true) :
    (r.terms.map (fun q => bitN (a.denote i q.1))).sum =
    bitN (a.denote i r.sumRoot) + 2 * bitN (a.denote i r.carryRoot) := by
  simp only [Rel.check, Bool.and_eq_true, List.all_eq_true] at h
  obtain ⟨⟨⟨hs, hc⟩, hall⟩, htruth⟩ := h
  let g : Nat → Bool := fun j => a.denote i (r.pins[j]?.getD 0)
  let bb : List Bool := r.pins.toList.map (a.denote i)
  have Mb : bb.length = r.pins.size := by simp [bb]
  have Hb : bb ∈ allBits r.pins.size := Mb ▸ enumerate bb
  have Ht : ((r.terms.map (fun q => bitN (q.2.eval (lookup bb)))).sum
      == bitN (r.sumExpr.eval (lookup bb)) + 2 * bitN (r.carryExpr.eval (lookup bb))) = true :=
    htruth bb Hb
  have Tg : lookup bb = g := by
    funext j
    simp only [bb, lookup, List.getElem?_map, Array.getElem?_toList, g]
    cases A : r.pins[j]? <;> simp [A, Aig.denote_zero]
  have Ht2 : (r.terms.map (fun q => bitN (q.2.eval g))).sum =
      bitN (r.sumExpr.eval g) + 2 * bitN (r.carryExpr.eval g) := by
    rw [Tg] at Ht
    simpa only [beq_iff_eq] using Ht
  have Hsum : r.sumExpr.eval g = a.denote i r.sumRoot := verifySound a r.pins i r.sumExpr r.sumRoot hs
  have Hcar : r.carryExpr.eval g = a.denote i r.carryRoot := verifySound a r.pins i r.carryExpr r.carryRoot hc
  rw [Hsum, Hcar] at Ht2
  have Htok : ∀ q ∈ r.terms, bitN (q.2.eval g) = bitN (a.denote i q.1) := by
    intro q hq
    exact congrArg bitN (verifySound a r.pins i q.2 q.1 (hall q hq))
  have HM := mapSum_congr g i a r.terms Htok
  rw [← HM]
  exact Ht2

def removeAll (b : Nat) : List Nat → List Term → Option (List Term)
  | [], xs => some xs
  | t :: ts, xs => (remove (b, t) xs).bind (fun ys => removeAll b ts ys)

def take (r : Rel) (b : Nat) (xs : List Term) : Option (List Term) :=
  removeAll b (r.terms.map (fun q => q.1)) xs

def move (rows : List Rel) (s : Move) (xs : List Term) : Option (List Term) :=
  (rows[s.1]?).bind (fun r => (take r s.2 xs).bind (fun ys =>
    some ((s.2, r.sumRoot) :: (s.2 + 1, r.carryRoot) :: ys)))

theorem removeAllSound (aig : Aig) (i : Nat → Bool) (b : Nat) :
    ∀ (ts : List Nat) (xs ys : List Term),
      removeAll b ts xs = some ys →
      total aig i xs = (ts.map (fun t => weightAt aig i (b, t))).sum + total aig i ys
  | [], xs, ys, h => by simp [removeAll] at h; subst ys; simp
  | t :: ts, xs, ys, h => by
    simp only [removeAll] at h
    cases h0 : remove (b, t) xs with
    | none => simp [h0] at h
    | some xs1 =>
      simp only [h0, Option.bind_some] at h
      rw [removeSound aig i (b, t) xs xs1 h0, removeAllSound aig i b ts xs1 ys h]
      simp only [List.map_cons, List.sum_cons]
      omega

private theorem sum_weight_nat (aig : Aig) (i : Nat → Bool) (b : Nat) (ls : List Nat) :
    (ls.map (fun t => weightAt aig i (b, t))).sum
      = 2 ^ b * (ls.map (fun t => bitN (aig.denote i t))).sum := by
  have hmap : ls.map (fun t => weightAt aig i (b, t))
      = ls.map (fun t => 2 ^ b * bitN (aig.denote i t)) := by
    apply List.map_congr_left
    intro t _
    rfl
  rw [hmap, List.sum_map_mul_left]

theorem moveSound (aig : Aig) (rows : List Rel)
    (valid : ∀ r ∈ rows, Rel.check aig r = true) (i : Nat → Bool) (s : Move) (xs ys : List Term)
    (h : move rows s xs = some ys) : total aig i xs = total aig i ys := by
  cases hr : rows[s.1]? with
  | none => simp [move, hr] at h
  | some r =>
    have M : r ∈ rows := List.mem_of_getElem? hr
    have RS := relSound aig i r (valid r M)
    simp only [move, take, hr, Option.bind_some] at h
    cases h0 : removeAll s.2 (r.terms.map (fun q => q.1)) xs with
    | none =>
      rw [h0] at h
      simp only [Option.bind_none] at h
      cases h
    | some xs2 =>
      rw [h0] at h
      simp only [Option.bind_some, Option.some.injEq] at h
      subst ys
      have HR := removeAllSound aig i s.2 (r.terms.map (fun q => q.1)) xs xs2 h0
      have hls : (r.terms.map (fun q => q.1)).map (fun t => bitN (aig.denote i t))
          = r.terms.map (fun q => bitN (aig.denote i q.1)) := by
        rw [List.map_map]; rfl
      rw [HR, sum_weight_nat aig i s.2 (r.terms.map (fun q => q.1))]
      rw [hls, RS]
      simp only [total, weightAt, Nat.pow_succ]
      ring

def replay (rows : List Rel) : List Move → List Term → Option (List Term)
  | [], xs => some xs
  | m :: ms, xs => (move rows m xs).bind (replay rows ms)

theorem replaySound (aig : Aig) (rows : List Rel)
    (valid : ∀ r ∈ rows, Rel.check aig r = true) (i : Nat → Bool) (rs : List Move) (xs ys : List Term)
    (h : replay rows rs xs = some ys) : total aig i xs = total aig i ys := by
  induction rs generalizing xs with
  | nil =>
    simp only [replay, Option.some.injEq] at h
    exact congrArg (total aig i) h
  | cons m ms ih =>
    unfold replay at h
    cases hx : move rows m xs with
    | none => simp [hx] at h
    | some out =>
      simp only [hx, Option.bind_some] at h
      exact (moveSound aig rows valid i m xs out hx).trans (ih _ h)
#print axioms replaySound
end AffinityEngine.AffineFrontier
