import BoothMathSign
open scoped BigOperators
open PacSat AffinityEngine.FreshBoothBase AffinityEngine.BoothArithmetic

namespace AffinityEngine.PartialProductModels

def code4 (q : Quad) : Int := bi q.p0 + bi q.p1 - 2 * bi q.p3
def negative4 (mathSign : Bool) (q : Quad) : Bool :=
  if mathSign then decide (code4 q < 0) else q.p3

def choose4 (q t : Quad) : Bool :=
  if (code4 q).natAbs = 1 then t.p0 else
    if (code4 q).natAbs = 2 then t.p1 else false

def mux4 (mathSign : Bool) (q t : Quad) : Bool :=
  Bool.xor (choose4 q t) (negative4 mathSign q)

theorem zero4 (mathSign : Bool) (q : Quad) :
    mux4 mathSign q ⟨false,false,false,false⟩ = negative4 mathSign q := by
  simp only [mux4,choose4]
  split <;> simp

private theorem wordChoose4 (q : Quad) (ls : List Quad) :
    vw ls (choose4 q) =
      if (code4 q).natAbs = 1 then vw ls Quad.p0 else
        if (code4 q).natAbs = 2 then vw ls Quad.p1 else 0 := by
  by_cases h1 : (code4 q).natAbs = 1
  · have e : choose4 q = Quad.p0 := by funext t; simp [choose4,h1]
    simp [h1,e]
  by_cases h2 : (code4 q).natAbs = 2
  · have e : choose4 q = Quad.p1 := by funext t; simp only [choose4,if_neg h1,if_pos h2]
    simp only [if_neg h1,if_pos h2,e]
  · have e : choose4 q = fun _ => false := by funext t; simp [choose4,h1,h2]
    simp only [if_neg h1,if_neg h2,e,vw,zeroVal]

theorem pickWord4 (mathSign : Bool) (q : Quad) (ls : List Quad) (B : Int)
    (H1 : vw ls Quad.p0 = B) (H2 : vw ls Quad.p1 = 2 * B) :
    vw ls (mux4 mathSign q) + bi (negative4 mathSign q) -
      (2:Int)^ls.length * bi (negative4 mathSign q) = code4 q * B := by
  have s := valSign (ls.map (choose4 q)) (negative4 mathSign q)
  simp only [List.map_map,List.length_map,Function.comp_def] at s
  change vw ls (mux4 mathSign q) + bi (negative4 mathSign q) -
    (2:Int)^ls.length * bi (negative4 mathSign q) =
      (if negative4 mathSign q then -vw ls (choose4 q) else vw ls (choose4 q)) at s
  rw [s,wordChoose4]
  rcases q with ⟨a,b,c,d⟩
  cases mathSign <;> cases a <;> cases b <;> cases d <;>
    norm_num [negative4,code4,AffinityEngine.FreeCutTruth.bitN,H1,H2]

def overlap4 (x : Nat → Bool) : Nat → Int
  | 0 => 0
  | j+1 => bval x (2*j+1)

def block4 (x : Nat → Bool) (j : Nat) : Int :=
  bval x (2*j) + 2 * bval x (2*j+1)

def digit4 (x : Nat → Bool) (j : Nat) : Int :=
  overlap4 x j + bval x (2*j) - 2 * bval x (2*j+1)

private theorem oneDigit4 (x : Nat → Bool) (j : Nat) :
    digit4 x j * (4:Int)^j =
      block4 x j * (4:Int)^j + overlap4 x j * (4:Int)^j -
        overlap4 x (j+1) * (4:Int)^(j+1) := by
  simp only [digit4,block4,overlap4,pow_succ]
  ring

private theorem packed4 (x : Nat → Bool) (k : Nat) :
    (∑ j ∈ Finset.range k, digit4 x j * (4:Int)^j) =
      (∑ j ∈ Finset.range k, block4 x j * (4:Int)^j) - overlap4 x k * (4:Int)^k := by
  induction k with
  | zero => simp [overlap4]
  | succ k ih =>
    rw [Finset.sum_range_succ, Finset.sum_range_succ, ih, oneDigit4]
    ring

private theorem wordBlocks4 (x : Nat → Bool) (k : Nat) :
    (∑ j ∈ Finset.range k, block4 x j * (4:Int)^j) = word x (2*k) := by
  induction k with
  | zero => simp [word]
  | succ k ih =>
    have E : 2*(k+1) = (2*k+1)+1 := by omega
    rw [Finset.sum_range_succ,ih,E]
    simp only [word,Finset.sum_range_succ,block4]
    have hl : (2:Int)^(2*k) = (4:Int)^k := by rw [pow_mul]; norm_num
    rw [pow_succ,hl]
    ring

theorem productColumns4 (x : Nat → Bool) (y : Int) (k : Nat)
    (padded : overlap4 x k = 0) :
    (∑ j ∈ Finset.range k, (digit4 x j * (4:Int)^j) * y) = word x (2*k) * y := by
  rw [← Finset.sum_mul, packed4, wordBlocks4, padded]
  ring

def overlap2 (x : Nat → Bool) : Nat → Int
  | 0 => 0
  | j+1 => bval x j

def block2 (x : Nat → Bool) (j : Nat) : Int := bval x j

def digit2 (x : Nat → Bool) (j : Nat) : Int :=
  overlap2 x j + bval x j - 2 * bval x j

private theorem oneDigit2 (x : Nat → Bool) (j : Nat) :
    digit2 x j * (2:Int)^j =
      block2 x j * (2:Int)^j + overlap2 x j * (2:Int)^j -
        overlap2 x (j+1) * (2:Int)^(j+1) := by
  simp only [digit2,block2,overlap2,pow_succ]
  ring

private theorem packed2 (x : Nat → Bool) (k : Nat) :
    (∑ j ∈ Finset.range k, digit2 x j * (2:Int)^j) =
      (∑ j ∈ Finset.range k, block2 x j * (2:Int)^j) - overlap2 x k * (2:Int)^k := by
  induction k with
  | zero => simp [overlap2]
  | succ k ih =>
    rw [Finset.sum_range_succ, Finset.sum_range_succ, ih, oneDigit2]
    ring

private theorem wordBlocks2 (x : Nat → Bool) (k : Nat) :
    (∑ j ∈ Finset.range k, block2 x j * (2:Int)^j) = word x k := by
  induction k with
  | zero => simp [word]
  | succ k ih =>
    rw [Finset.sum_range_succ,ih]
    simp only [word,Finset.sum_range_succ,block2]

theorem productColumns2 (x : Nat → Bool) (y : Int) (k : Nat)
    (padded : overlap2 x k = 0) :
    (∑ j ∈ Finset.range k, (digit2 x j * (2:Int)^j) * y) = word x k * y := by
  rw [← Finset.sum_mul, packed2, wordBlocks2, padded]
  ring

def codeSimple (q : Quad) : Int := bi q.p0
def muxSimple (q t : Quad) : Bool := q.p0 && t.p0

theorem pickWordSimple (q : Quad) (ls : List Quad) :
    vw ls (muxSimple q) = codeSimple q * vw ls Quad.p0 := by
  rcases q with ⟨a,b,c,d⟩
  cases a
  · have h : muxSimple ⟨false,b,c,d⟩ = fun _ => false := by funext t; rfl
    simp only [h,codeSimple,vw,zeroVal,show bi false = 0 by decide,zero_mul]
  · have h : muxSimple ⟨true,b,c,d⟩ = Quad.p0 := by funext t; rfl
    simp only [h,codeSimple,show bi true = 1 by decide,one_mul]

theorem productColumnsSimple (x : Nat → Bool) (y : Int) (k : Nat) :
    (∑ j ∈ Finset.range k, (bval x j * (2:Int)^j) * y) = word x k * y := by
  rw [← Finset.sum_mul]
  rfl

theorem overlap4Succ (x : Nat → Bool) (k : Nat) :
    overlap4 x (k+1) = bval x (2*k+1) := rfl

theorem overlap2Succ (x : Nat → Bool) (k : Nat) :
    overlap2 x (k+1) = bval x k := rfl

/-- Signed radix-4 decode: the MSB-extended recoder digits sum to ``S_{2k}(x)``. -/
theorem decodeS4 (x : Nat → Bool) (k : Nat) (hk : 1 ≤ k) :
    (∑ j ∈ Finset.range k, digit4 x j * (4:Int)^j) = wordS x (2*k) := by
  rw [packed4, wordBlocks4]
  have hov : overlap4 x k = bval x (2*k-1) := by
    cases k with
    | zero => omega
    | succ m => rw [overlap4Succ]; congr 1
  rw [hov]
  have hpow : (4:Int)^k = (2:Int)^(2*k) := by
    rw [show (4:Int) = 2^2 by norm_num, ← pow_mul]
  unfold AffinityEngine.BoothArithmetic.wordS
  rw [hpow]
  ring

theorem productColumnsS4 (x : Nat → Bool) (y : Int) (k : Nat) (hk : 1 ≤ k) :
    (∑ j ∈ Finset.range k, (digit4 x j * (4:Int)^j) * y) = wordS x (2*k) * y := by
  have distribution (n : Nat) :
      (∑ j ∈ Finset.range n, (digit4 x j * (4:Int)^j) * y) =
      (∑ j ∈ Finset.range n, digit4 x j * (4:Int)^j) * y := by
    induction n with
    | zero => simp
    | succ n ih =>
      rw [Finset.sum_range_succ, Finset.sum_range_succ, ih, add_mul]
  rw [distribution k, decodeS4 x k hk]

/-- Signed radix-2 decode: the MSB-extended recoder digits sum to ``S_k(x)``. -/
theorem decodeS2 (x : Nat → Bool) (k : Nat) (hk : 1 ≤ k) :
    (∑ j ∈ Finset.range k, digit2 x j * (2:Int)^j) = wordS x k := by
  rw [packed2, wordBlocks2]
  have hov : overlap2 x k = bval x (k-1) := by
    cases k with
    | zero => omega
    | succ m => rw [overlap2Succ]; simp
  rw [hov]
  unfold AffinityEngine.BoothArithmetic.wordS
  ring

theorem productColumnsS2 (x : Nat → Bool) (y : Int) (k : Nat) (hk : 1 ≤ k) :
    (∑ j ∈ Finset.range k, (digit2 x j * (2:Int)^j) * y) = wordS x k * y := by
  have distribution (n : Nat) :
      (∑ j ∈ Finset.range n, (digit2 x j * (2:Int)^j) * y) =
      (∑ j ∈ Finset.range n, digit2 x j * (2:Int)^j) * y := by
    induction n with
    | zero => simp
    | succ n ih =>
      rw [Finset.sum_range_succ, Finset.sum_range_succ, ih, add_mul]
  rw [distribution k, decodeS2 x k hk]

end AffinityEngine.PartialProductModels
