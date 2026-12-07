import P63ColdLinearBinding
open PacSat PowerSCA.P63WeightedTraceGeneric
open PowerSCA.P63ColdLinearTrace
namespace PowerSCA.P63ColdModularWeights

def coefficientModulo (modulus : Int) (l : Linear) : Linear :=
  (l.map (fun (k,c) => (k,c % modulus))).filter (fun t => t.2 != 0)

def canonicalModulo (modulus : Int) (l : Linear) : Linear :=
  coefficientModulo modulus (normal l)

private theorem modProduct (n x c : Int) : (c % n * x) % n = (c*x) % n := by
  rw [Int.mul_emod (c % n) x n, Int.emod_emod, ← Int.mul_emod]

private theorem modMap (f : Value) (n : Int) (a : Linear) :
    eval f (coefficientModulo n a) % n = eval f a % n := by
  unfold coefficientModulo
  rw [evalFilter]
  induction a with
  | nil => rfl
  | cons x xs ih =>
    rcases x with ⟨k,c⟩
    simp only [List.map_cons,eval]
    rw [Int.add_emod (c % n * f k) _ n, modProduct, ih, ← Int.add_emod]

theorem canonicalModuloSound (f : Value) (n : Int) (a b : Linear)
    (proof : canonicalModulo n a = canonicalModulo n b) : eval f a % n = eval f b % n := by
  have E := congrArg (fun x => eval f x % n) proof
  simp only [canonicalModulo,modMap,evalNormal] at E
  exact E

theorem totalMod (g : Aig) (i : Nat → Bool) (n : Nat) (a b : List Term)
    (H : canonicalModulo (Int.ofNat n) (wpLinear a) = canonicalModulo (Int.ofNat n) (wpLinear b)) :
    total g i a % n = total g i b % n := by
  have E := canonicalModuloSound (valuation g i) (Int.ofNat n) (wpLinear a) (wpLinear b) H
  simp only [wpSound] at E
  apply Int.ofNat_inj.mp
  exact E

theorem p63mod (a b : Nat) (H : a % 18446744073709551616 = b % 18446744073709551616) :
    (a/9223372036854775808)%2 = (b/9223372036854775808)%2 := by
  omega

#print axioms totalMod
#print axioms p63mod
end PowerSCA.P63ColdModularWeights
