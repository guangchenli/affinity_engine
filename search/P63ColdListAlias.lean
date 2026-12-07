import P63ColdPairCheck
open PacSat PowerSCA.P63ColdPairCheck
namespace PowerSCA.P63ColdListAlias

def matchSlot (ps : List Pair) (a b : Nat) : Bool :=
  (a == b) || (ps.any fun q => q.left == a && q.right == b)

def checkList (ps : List Pair) : List Nat → List Nat → Bool
  | [],[] => true
  | a::xs,b::bt => matchSlot ps a b && checkList ps xs bt
  | _,_ => false

theorem slotEq (g : Aig) (i : Nat → Bool) (ps : List Pair) (a b : Nat)
    (sound : ∀ p ∈ ps, g.denote i p.left = g.denote i p.right)
    (h : matchSlot ps a b = true) : g.denote i a = g.denote i b := by
  simp only [matchSlot,Bool.or_eq_true,beq_iff_eq,List.any_eq_true,Bool.and_eq_true] at h
  rcases h with rfl|⟨p,hp,⟨ha,hb⟩⟩
  · rfl
  · exact ha ▸ hb ▸ sound p hp

theorem equals (g : Aig) (i : Nat → Bool) (ps : List Pair) (as bs : List Nat)
    (sound : ∀ p ∈ ps, g.denote i p.left = g.denote i p.right)
    (h : checkList ps as bs = true) :
    as.map (g.denote i) = bs.map (g.denote i) := by
  induction as generalizing bs with
  | nil => cases bs <;> simp [checkList] at h ⊢
  | cons a xs ih =>
    cases bs with
    | nil => simp [checkList] at h
    | cons b bt =>
      simp only [checkList,Bool.and_eq_true] at h
      simp only [List.map_cons,slotEq g i ps a b sound h.1,ih bt h.2]
end PowerSCA.P63ColdListAlias
