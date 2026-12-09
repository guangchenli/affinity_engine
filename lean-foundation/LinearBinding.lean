import OriginalAIG
import LinearTrace
open PacSat AffinityEngine.Original AffinityEngine.WeightedTraceGeneric AffinityEngine.LinearTrace
namespace AffinityEngine.LinearBinding
theorem sameTotal (g : Aig) (i : Nat → Bool) (a b : List Term)
    (h : normal (wpLinear a) = normal (wpLinear b)) :
    total g i a = total g i b := by
  have z := (evalNormal (valuation g i) (wpLinear a)).symm.trans
    ((congrArg (eval (valuation g i)) h).trans (evalNormal _ _))
  simp only [wpSound] at z
  exact Int.ofNat_inj.mp z

theorem signedCoefficients (g : Aig) (i : Nat → Bool) (a b bits : List Term) (d c : Int)
    (h : normal (wpLinear a ++ scale (-d) (wpLinear b)) = normal (wpLinear bits ++ [(0,c)])) :
    Int.ofNat (total g i a) - d * Int.ofNat (total g i b) =
    Int.ofNat (total g i bits) + c := by
  have Z := wpPack g i bits c _ h.symm
  simp only [evalNormal,evalAppend,evalScale,wpSound,Int.neg_mul] at Z
  simpa only [Int.sub_eq_add_neg] using Z

#print axioms sameTotal
#print axioms signedCoefficients
end AffinityEngine.LinearBinding
