import P63ColdBoothArithmetic
import P63ColdCarryArithmetic
import P63ColdModularWeights
open scoped BigOperators
open PacSat PowerSCA.FreeCutTruth PowerSCA.P63WeightedTraceGeneric
open PowerSCA.P63ColdCarryArithmetic PowerSCA.P63ColdBoothArithmetic
namespace PowerSCA.P63ColdFreshBoothBase

abbrev bi (b : Bool) : Int := Int.ofNat (bitN b)

def val : List Bool → Int
  | [] => 0
  | x::xs => bi x + 2 * val xs

def cols : List Nat → Nat → List Term
  | [], _ => []
  | x::xs, k => (k,x) :: cols xs (k+1)

private theorem cAdd (a b : Nat) : Int.ofNat (a+b) = Int.ofNat a + Int.ofNat b := rfl
private theorem cMul (a b : Nat) : Int.ofNat (a*b) = Int.ofNat a * Int.ofNat b := rfl
private theorem cPow (k : Nat) : Int.ofNat (2^k) = (2:Int)^k := by exact Int.natCast_pow _ _

theorem valTotal (g : Aig) (i : Nat → Bool) (ls : List Nat) (k : Nat) :
    Int.ofNat (total g i (cols ls k)) = 2^k * val (ls.map (g.denote i)) := by
  induction ls generalizing k with
  | nil => simp [cols,total,val]
  | cons x xs ih =>
    simp only [cols,total,weightAt,cAdd,cMul,cPow,List.map_cons,val,ih,pow_succ]
    ring

def wh (g : Aig) (i : Nat → Bool) (ls : List Nat) : Int :=
  val (ls.map (g.denote i))

theorem valLT (l : List Bool) : 0 ≤ val l ∧ val l < 2^l.length := by
  induction l with
  | nil => simp [val]
  | cons h t ih =>
    simp only [List.length_cons,pow_succ,val]
    cases h <;> norm_num [bitN] <;> omega

theorem valSign (l : List Bool) (s : Bool) :
    val (l.map (fun v => Bool.xor v s)) + bi s - (2:Int)^l.length * bi s =
      if s then -val l else val l := by
  cases s
  · simp [bitN]
  · have V : ∀ p : List Bool, val (p.map (fun v => Bool.xor v true)) =
        2^p.length - 1 - val p := by
      intro p
      induction p with
      | nil => decide
      | cons h p ih =>
        simp only [List.map_cons,List.length_cons,pow_succ,val,ih]
        cases h <;> simp [Bool.xor,bitN] <;> ring
    rw [V]
    simp [bitN]
    ring

structure Quad where
  p0 : Bool
  p1 : Bool
  p2 : Bool
  p3 : Bool

def code (q : Quad) : Int := bi q.p0 + bi q.p1 + 2*bi q.p2 - 4*bi q.p3
def mag (q : Quad) : Nat := (code q).natAbs

def choose (q t : Quad) : Bool :=
  if mag q = 1 then t.p0 else
  if mag q = 2 then t.p1 else
  if mag q = 3 then t.p2 else
  if mag q = 4 then t.p3 else false

def mux (q t : Quad) : Bool := Bool.xor (choose q t) q.p3

def vw (ls : List Quad) (f : Quad → Bool) : Int := val (ls.map f)

theorem zeroVal (l : List α) : val (l.map fun _ => false) = 0 := by
  induction l with
  | nil => rfl
  | cons x xs ih =>
    simp only [List.map_cons,val,ih]
    decide

theorem vwChoose (q : Quad) (ls : List Quad) :
  vw ls (choose q) = (if mag q = 1 then vw ls Quad.p0 else
    if mag q = 2 then vw ls Quad.p1 else
    if mag q = 3 then vw ls Quad.p2 else
    if mag q = 4 then vw ls Quad.p3 else 0) := by
  by_cases a : mag q = 1
  · have e : choose q = Quad.p0 := by funext t; simp [choose,a]
    simp [a,e]
  by_cases b : mag q = 2
  · have e : choose q = Quad.p1 := by funext t; simp [choose,a,b]
    simp [a,b,e]
  by_cases c : mag q = 3
  · have e : choose q = Quad.p2 := by funext t; simp [choose,a,b,c]
    simp [a,b,c,e]
  by_cases d : mag q = 4
  · have e : choose q = Quad.p3 := by funext t; simp [choose,a,b,c,d]
    simp [a,b,c,d,e]
  · have e : choose q = fun _ => false := by funext t; simp [choose,a,b,c,d]
    simp only [a,b,c,d,if_false,e,vw,zeroVal]

def rawOr (a b : Bool) : Bool := !(!a && !b)
def rawXor (a b : Bool) : Bool := rawOr (a && !b) (!a && b)
theorem rawXor_eq (a b : Bool) : rawXor a b = Bool.xor a b := by cases a <;> cases b <;> decide
theorem rawOr_eq (a b : Bool) : rawOr a b = (a || b) := by cases a <;> cases b <;> decide

theorem muxAndOr (q t : Quad) :
  rawXor (rawOr (rawOr (rawOr (rawOr false (decide (mag q = 1) && t.p0))
    (decide (mag q = 2) && t.p1)) (decide (mag q = 3) && t.p2))
    (decide (mag q = 4) && t.p3)) q.p3 = mux q t := by
  simp only [rawXor_eq,rawOr_eq,mux,choose]
  by_cases a : mag q = 1 <;> by_cases b : mag q = 2 <;>
    by_cases c : mag q = 3 <;> by_cases d : mag q = 4 <;>
    first | (exfalso; omega) | simp [a,b,c,d]

theorem pickWord (q : Quad) (ls : List Quad) (B : Int)
    (H1 : vw ls Quad.p0 = B) (H2 : vw ls Quad.p1 = 2*B)
    (H3 : vw ls Quad.p2 = 3*B) (H4 : vw ls Quad.p3 = 4*B) :
    vw ls (mux q) + bi q.p3 - (2:Int)^ls.length * bi q.p3 = code q * B := by
  have s := valSign (ls.map (choose q)) q.p3
  simp only [List.map_map,List.length_map,Function.comp_def] at s
  change vw ls (mux q) + bi q.p3 - (2:Int)^ls.length * bi q.p3 =
    (if q.p3 then -vw ls (choose q) else vw ls (choose q)) at s
  rw [s,vwChoose]
  rcases q with ⟨a,b,c,d⟩
  cases a <;> cases b <;> cases c <;> cases d <;>
    norm_num [code,mag,bitN] <;>
    (try simp only [H1,H2,H3,H4]) <;> ring

open PowerSCA.P63ColdLinearTrace

def signedLinear (j s : Nat) (ls : List Nat) : Linear :=
  wpLinear ([(j,s)] ++ cols ls j) ++ scale (-(2:Int)^(j+ls.length)) (wpLinear [(0,s)])

private theorem sing (g : Aig) (i : Nat → Bool) (k l : Nat) :
    Int.ofNat (total g i [(k,l)]) = (2:Int)^k * bi (g.denote i l) := by
  simp only [total,weightAt,Nat.add_zero,cMul,cPow]

theorem signedValue (g : Aig) (i : Nat → Bool) (j s : Nat) (ls : List Nat) :
  eval (valuation g i) (signedLinear j s ls) =
    2^j * (wh g i ls + bi (g.denote i s) - 2^ls.length * bi (g.denote i s)) := by
  simp only [signedLinear,evalAppend,evalScale,wpSound,totalAppend,cAdd,sing,valTotal,wh,
    pow_add,pow_zero,one_mul]
  ring

end PowerSCA.P63ColdFreshBoothBase
