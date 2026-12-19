import OriginalAIG
import FreeCutTruth

open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth
namespace AffinityEngine.WeightedTraceGeneric
set_option maxHeartbeats 0
set_option maxRecDepth 100000
abbrev Term := Nat × Nat -- column, AIG literal
abbrev Move := Nat × Nat -- certified row index, column

def weightAt (aig : Aig) (i : Nat → Bool) (p : Term) : Nat :=
  2^p.1 * bitN (aig.denote i p.2)
def total (aig : Aig) (i : Nat → Bool) : List Term → Nat
  | [] => 0
  | a::as => weightAt aig i a + total aig i as

-- Zero literal is a semantic padding term, not an actual token.
def removeLive (a : Term) : List Term → Option (List Term)
  | [] => none
  | x::xs => if a == x then some xs else (removeLive a xs).map (x::·)
def remove (a : Term) (xs : List Term) : Option (List Term) :=
  if a.2 == 0 then some xs else removeLive a xs

theorem liveSound (aig : Aig) (i : Nat → Bool) (a : Term) (xs ys : List Term) (h : removeLive a xs = some ys) :
    total aig i xs = weightAt aig i a + total aig i ys := by
  induction xs generalizing ys with
  | nil => simp [removeLive] at h
  | cons x xs ih =>
    simp only [removeLive] at h
    split at h
    · rename_i e
      have J := beq_iff_eq.mp e
      simp only [Option.some.injEq] at h
      subst x
      subst ys
      rfl
    · cases ht : removeLive a xs with
      | none => simp [ht] at h
      | some u =>
        simp only [ht,Option.map_some,Option.some.injEq] at h
        subst ys
        simp [total,ih u ht,Nat.add_assoc,Nat.add_left_comm]

theorem removeSound (aig : Aig) (i : Nat → Bool) (a : Term) (xs ys : List Term) (h : remove a xs = some ys) :
    total aig i xs = weightAt aig i a + total aig i ys := by
  unfold remove at h
  split at h
  · rename_i e
    have H := beq_iff_eq.mp e
    simp only [Option.some.injEq] at h
    subst ys
    simp [weightAt,H,bitN]
  · exact liveSound aig i a xs ys h

def take (r : Row) (b : Nat) (xs : List Term) : Option (List Term) := do
  let s ← remove (b,r.pins[0]?.getD 0) xs
  let t ← remove (b,r.pins[1]?.getD 0) s
  remove (b,r.pins[2]?.getD 0) t

def move (rows : List Row) (s : Move) (xs : List Term) : Option (List Term) := do
  let r ← rows[s.1]?
  let ys ← take r s.2 xs
  return (s.2,r.sumRoot) :: (s.2+1,r.carryRoot) :: ys

theorem moveSound (aig : Aig) (rows : List Row)
    (valid : ∀ r ∈ rows, Row.check aig r = true) (i : Nat → Bool) (s : Move) (xs ys : List Term) (h : move rows s xs = some ys) :
    total aig i xs = total aig i ys := by
  cases hr : rows[s.1]? with
  | none => simp [move,hr] at h
  | some r =>
    have M : r ∈ rows := List.mem_of_getElem? hr
    have F := rowSound aig r i (valid r M)
    cases h0 : remove (s.2,r.pins[0]?.getD 0) xs with
    | none => simp [move,take,hr,h0] at h
    | some xs0 =>
      cases h1 : remove (s.2,r.pins[1]?.getD 0) xs0 with
      | none => simp [move,take,hr,h0,h1] at h
      | some xs1 =>
        cases h2 : remove (s.2,r.pins[2]?.getD 0) xs1 with
        | none => simp [move,take,hr,h0,h1,h2] at h
        | some xs2 =>
          simp [move,take,hr,h0,h1,h2] at h
          subst ys
          rw [removeSound aig i _ _ _ h0,removeSound aig i _ _ _ h1,removeSound aig i _ _ _ h2]
          simp only [total,weightAt,Nat.pow_succ]
          have M := congrArg ((2^s.2 : Nat) * ·) F
          simp only [Nat.mul_add,← Nat.mul_assoc] at M
          omega

-- Digit extraction for a positional word. ``val`` is the binary value of a
-- list of (bounded) bit coefficients; ``total`` of a positional term list
-- (weights ``0,1,2,...``) is exactly ``val`` of the coefficient list, so the
-- ``d``-th bit of the word can be read off by pure arithmetic without
-- enumerating the 2^#pins input assignments (which is what made the raw
-- terminal carry route unfold into a giant ``native_decide`` term for
-- unsigned/sparse top bits).
def bitWordVal : List Nat → Nat
  | [] => 0
  | b::bs => b + 2 * bitWordVal bs

theorem bitN_le_one (b : Bool) : bitN b ≤ 1 := by cases b <;> decide

theorem val_digit (bs : List Nat) (hb : ∀ b ∈ bs, b ≤ 1) (d : Nat) (hd : d < bs.length) :
    bitWordVal bs / 2^d % 2 = bs[d]'hd := by
  induction bs generalizing d with
  | nil => simp at hd
  | cons b bs ih =>
    cases d with
    | zero =>
      have hb0 : b ≤ 1 := hb b (by simp)
      simp only [bitWordVal, List.getElem_cons_zero, Nat.pow_zero, Nat.div_one]
      omega
    | succ d =>
      have hb0 : b ≤ 1 := hb b (by simp)
      have hbs : ∀ x ∈ bs, x ≤ 1 := fun x hx => hb x (by simp [hx])
      have hd' : d < bs.length := by simpa using hd
      simp only [bitWordVal, List.getElem_cons_succ]
      rw [Nat.pow_succ, Nat.mul_comm (2^d) 2, ← Nat.div_div_eq_div_mul,
          show (b + 2 * bitWordVal bs) / 2 = bitWordVal bs from by omega]
      exact ih hbs d hd'

theorem total_mapIdx_shift (g : Aig) (i : Nat → Bool) (lits : List Nat) (k : Nat) :
    total g i (lits.mapIdx (fun j l => (j + k, l))) =
      2^k * bitWordVal (lits.map (fun l => bitN (g.denote i l))) := by
  induction lits generalizing k with
  | nil => simp [total, bitWordVal]
  | cons a as ih =>
    rw [List.mapIdx_cons]
    simp only [total, weightAt, bitWordVal, List.map_cons]
    rw [show (fun i l => ((i + 1) + k, l)) = (fun i l => (i + (k+1), l)) from by
          funext i l; congr 1; omega]
    rw [ih (k+1)]
    ring

theorem total_mapIdx_digit (g : Aig) (i : Nat → Bool) (lits : List Nat) (d : Nat)
    (hd : d < lits.length) :
    (total g i (lits.mapIdx (fun j l => (j, l))) : Nat) / 2^d % 2
      = bitN (g.denote i (lits[d]'hd)) := by
  rw [show lits.mapIdx (fun j l => (j, l)) = lits.mapIdx (fun j l => (j + 0, l)) from rfl,
      total_mapIdx_shift g i lits 0]
  simp only [Nat.pow_zero, one_mul]
  have hb1 : ∀ b ∈ lits.map (fun l => bitN (g.denote i l)), b ≤ 1 := by
    intro b hb
    obtain ⟨l, hl, rfl⟩ := List.mem_map.mp hb
    exact bitN_le_one _
  have hlen : d < (lits.map (fun l => bitN (g.denote i l))).length := by rwa [List.length_map]
  have := val_digit (lits.map (fun l => bitN (g.denote i l))) hb1 d hlen
  simpa [List.getElem_map] using this

#print axioms total_mapIdx_digit

def replay (rows : List Row) : List Move → List Term → Option (List Term)
  | [], xs => some xs
  | m::ms, xs => (move rows m xs).bind (replay rows ms)

theorem replaySound (aig : Aig) (rows : List Row)
    (valid : ∀ r ∈ rows, Row.check aig r = true) (i : Nat → Bool) (rs : List Move) (xs ys : List Term)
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
      simp only [hx,Option.bind_some] at h
      exact (moveSound aig rows valid i m xs out hx).trans (ih _ h)
#print axioms replaySound
end AffinityEngine.WeightedTraceGeneric
