import OriginalAIG
import WeightedTraceGeneric
open PacSat AffinityEngine.Original AffinityEngine.FreeCutTruth AffinityEngine.WeightedTraceGeneric
namespace AffinityEngine.LinearTrace
abbrev Coeff := Nat × Int
abbrev Linear := List Coeff
abbrev Value := Nat → Int

def eval (f : Value) : Linear → Int
  | [] => 0
  | (k,c)::xs => c * f k + eval f xs

def insert (t : Coeff) : Linear → Linear
  | [] => [t]
  | u::xs =>
    if t.1 = u.1 then (u.1, t.2 + u.2)::xs
    else if t.1 < u.1 then t::u::xs
    else u::insert t xs

def normal (a : Linear) : Linear :=
  (a.foldr insert []).filter (fun t => t.2 != 0)

def scale (c : Int) (a : Linear) : Linear :=
  a.map (fun (k,x) => (k,c*x))

theorem evalInsert (f : Value) (x : Coeff) (xs : Linear) :
    eval f (insert x xs) = x.2 * f x.1 + eval f xs := by
  induction xs with
  | nil => rfl
  | cons y ys ih =>
    rcases x with ⟨k,c⟩
    rcases y with ⟨l,d⟩
    by_cases hk : k = l
    · subst l
      simp [insert,eval,Int.add_mul,Int.add_assoc]
    · by_cases hl : k < l
      · simp [insert,eval,hk,hl]
      · simp [insert,eval,hk,hl,ih,Int.add_left_comm]

theorem evalFilter (f : Value) (a : Linear) :
    eval f (a.filter (fun t => t.2 != 0)) = eval f a := by
  induction a with
  | nil => rfl
  | cons x xs ih =>
    rcases x with ⟨k,c⟩
    by_cases h : c = 0
    · simp [List.filter_cons,eval,ih,h]
    · simp [List.filter_cons,eval,ih,h]

theorem evalNormal (f : Value) (a : Linear) : eval f (normal a) = eval f a := by
  unfold normal
  rw [evalFilter]
  induction a with
  | nil => rfl
  | cons x xs ih => rw [List.foldr_cons,evalInsert,ih]; cases x; rfl

theorem evalAppend (f : Value) (a b : Linear) :
    eval f (a++b)=eval f a+eval f b := by
  induction a with
  | nil => simp [eval]
  | cons x xs ih => cases x; simp [eval,ih,Int.add_assoc]

theorem evalScale (f : Value) (c : Int) (a : Linear) :
    eval f (scale c a)=c*eval f a := by
  induction a with
  | nil => simp [eval,scale]
  | cons x xs ih =>
    cases x
    simp [eval,scale] at ih ⊢
    rw [ih,Int.mul_add,Int.mul_assoc]

abbrev Move := Int × Linear
def run (start : Linear) (moves : List Move) : Linear :=
  moves.foldl (fun a (c,r) => normal (a++scale c r)) (normal start)

private theorem foldSound (f : Value) (start : Linear) (moves : List Move)
    (zero : ∀ m ∈ moves, eval f m.2=0) :
    eval f (moves.foldl (fun a (c,r) => normal (a++scale c r)) start) = eval f start := by
  induction moves generalizing start with
  | nil => rfl
  | cons m ms ih =>
    rcases m with ⟨c,r⟩
    have hz : eval f r = 0 := zero (c,r) (by simp)
    rw [List.foldl_cons,ih _ (fun m hm => zero m (List.mem_cons_of_mem _ hm)),
      evalNormal,evalAppend,evalScale,hz,Int.mul_zero,Int.add_zero]

theorem sound (f : Value) (start finish : Linear) (moves : List Move)
    (zero : ∀ m ∈ moves, eval f m.2=0) (h : run start moves = finish) :
    eval f start = eval f finish := by
  rw [← h,run,foldSound f _ _ zero,evalNormal]

def valuation (g : Aig) (i : Nat → Bool) (l : Nat) : Int :=
  if l=0 then 1 else Int.ofNat (bitN (g.denote i l))

def low : Linear → Int
  | [] => 0
  | (k,c)::xs => (if k=0 then c else min 0 c)+low xs

def high : Linear → Int
  | [] => 0
  | (k,c)::xs => (if k=0 then c else max 0 c)+high xs

theorem bounds (g : Aig) (i : Nat → Bool) (a : Linear) :
    low a ≤ eval (valuation g i) a ∧ eval (valuation g i) a ≤ high a := by
  induction a with
  | nil => simp [low,high,eval]
  | cons x xs ih =>
    rcases x with ⟨k,c⟩
    by_cases h : k=0
    · subst k
      simp [low,high,eval,valuation,ih.1,ih.2]
    · cases hh : g.denote i k
      · have cmin : min 0 c ≤ (0:Int) := min_le_left _ _
        have cmax : (0:Int) ≤ max 0 c := le_max_left _ _
        simp [low,high,eval,valuation,h,hh,bitN]
        obtain ⟨ih1,ih2⟩ := ih
        exact ⟨by omega,by omega⟩
      · have cmin : min 0 c ≤ c := min_le_right _ _
        have cmax : c ≤ max 0 c := le_max_right _ _
        simp [low,high,eval,valuation,h,hh,bitN]
        obtain ⟨ih1,ih2⟩ := ih
        exact ⟨by omega,by omega⟩

def termLinear (t : Term) : Linear :=
  let (w,l) := t
  let c : Int := Int.ofNat (2^w)
  if l = 0 then [] else if l=1 then [(0,c)]
  else if l%2=1 then [(0,c),(l-1,-c)]
  else [(l,c)]

def wpLinear (ts : List Term) : Linear :=
  ts.flatMap termLinear

private theorem castMul (x y : Nat) : Int.ofNat (x*y) = Int.ofNat x * Int.ofNat y := rfl
theorem termLinearSound (g : Aig) (i : Nat → Bool) (t : Term) :
    eval (valuation g i) (termLinear t) = Int.ofNat (weightAt g i t) := by
  rcases t with ⟨w,l⟩
  have h0 : bitN false = 0 := rfl
  have h1 : bitN true = 1 := rfl
  by_cases z : l=0
  · subst l
    simp [termLinear,eval,weightAt,Aig.denote_zero,h0]
  · by_cases o : l=1
    · subst l
      have h := Aig.denote_odd g i (l:=1) (by decide)
      change g.denote i 1 = !g.denote i 0 at h
      simp [termLinear,eval,valuation,weightAt,h,Aig.denote_zero,h1]
    · by_cases odd : l%2=1
      · have h := Aig.denote_odd g i (l:=l) odd
        have z1 : l-1≠0 := by omega
        cases b : g.denote i (l-1) <;>
          simp [termLinear,eval,valuation,weightAt,z,o,odd,z1,h,b,h0,h1]
      · simp [termLinear,eval,valuation,weightAt,z,o,odd,castMul]

theorem wpSound (g : Aig) (i : Nat → Bool) (ts : List Term) :
    eval (valuation g i) (wpLinear ts) = Int.ofNat (total g i ts) := by
  induction ts with
  | nil => rfl
  | cons t rest ih =>
    simp only [wpLinear,List.flatMap_cons,evalAppend,termLinearSound,
      show eval (valuation g i) (rest.flatMap termLinear) = Int.ofNat (total g i rest) from ih,
      total]
    rfl

theorem wpPack (g : Aig) (i : Nat → Bool) (ts : List Term) (c : Int) (a : Linear)
    (h : normal (wpLinear ts ++ [(0,c)]) = a) :
    eval (valuation g i) a = Int.ofNat (total g i ts) + c := by
  calc
    eval (valuation g i) a = eval (valuation g i) (normal (wpLinear ts ++ [(0,c)])) :=
      congrArg (eval (valuation g i)) h.symm
    _ = eval (valuation g i) (wpLinear ts ++ [(0,c)]) := evalNormal _ _
    _ = Int.ofNat (total g i ts) + c := by rw [evalAppend,wpSound]; simp [valuation,eval]

#print axioms sound
#print axioms bounds
end AffinityEngine.LinearTrace
