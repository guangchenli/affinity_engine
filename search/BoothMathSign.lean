import P63ColdFiniteMux
open PacSat PowerSCA.FreeCutTruth
open PowerSCA.P63ColdFreshBoothBase PowerSCA.P63ColdFiniteMux

namespace PowerSCA.BoothMathSign

def sign (q : Quad) : Bool := decide (code q < 0)

def muxMath (q t : Quad) : Bool := Bool.xor (choose q t) (sign q)

theorem pickWordMath (q : Quad) (ls : List Quad) (B : Int)
    (H1 : vw ls Quad.p0 = B) (H2 : vw ls Quad.p1 = 2*B)
    (H3 : vw ls Quad.p2 = 3*B) (H4 : vw ls Quad.p3 = 4*B) :
    vw ls (muxMath q) + bi (sign q) - (2:Int)^ls.length * bi (sign q) = code q * B := by
  have s := valSign (ls.map (choose q)) (sign q)
  simp only [List.map_map,List.length_map,Function.comp_def] at s
  change vw ls (muxMath q) + bi (sign q) - (2:Int)^ls.length * bi (sign q) =
    (if sign q then -vw ls (choose q) else vw ls (choose q)) at s
  rw [s,vwChoose]
  rcases q with ⟨a,b,c,d⟩
  cases a <;> cases b <;> cases c <;> cases d <;>
    norm_num [sign,code,mag,bitN] <;>
    simp only [H1,H2,H3,H4]

def compatibleMath (r : Local) (b : List Bool) : Bool :=
  r.body.eval (lookup b) == muxMath (r.ctl.eval (lookup b)) (r.data.eval (lookup b))

def checkLocal (g : Aig) (r : Local) : Bool :=
  verify g r.pins r.out r.body && (allBits r.pins.size).all (compatibleMath r)

theorem localMath (g : Aig) (i : Nat → Bool) (r : Local) (ok : checkLocal g r = true) :
      g.denote i r.out =
        muxMath (r.ctl.eval (fun j => g.denote i (r.pins[j]?.getD 0)))
            (r.data.eval (fun j => g.denote i (r.pins[j]?.getD 0))) := by
  simp only [checkLocal,Bool.and_eq_true] at ok
  let b := r.pins.toList.map (g.denote i)
  have M : b.length = r.pins.size := by simp [b]
  have H : b ∈ allBits r.pins.size := M ▸ enumerate b
  have B := List.all_eq_true.mp ok.2 b H
  have T : lookup b = fun j => g.denote i (r.pins[j]?.getD 0) := by
    funext j
    simp only [b,lookup,List.getElem?_map,Array.getElem?_toList]
    cases A : r.pins[j]? <;> simp [Aig.denote_zero]
  simp only [compatibleMath,T,beq_iff_eq] at B
  exact (verifySound g r.pins i r.body r.out ok.1).symm.trans B

def checkMathRow (g : Aig) (ctl : QuadLit) : List QuadLit → List Nat → List Local → Bool
  | [], [], [] => true
  | b::bs, o::os, c::cs =>
    checkLocal g c && (c.out == o) && c.ctl.binds g c.pins ctl &&
      c.data.binds g c.pins b && checkMathRow g ctl bs os cs
  | _, _, _ => false

theorem mathRowSound (g : Aig) (i : Nat → Bool) (ctl : QuadLit)
    (ls : List QuadLit) (outs : List Nat) (cert : List Local)
    (H : checkMathRow g ctl ls outs cert = true) :
    outs.map (g.denote i) = (ls.map (QuadLit.read g i)).map (muxMath (ctl.read g i)) := by
  induction ls generalizing outs cert with
  | nil => cases outs <;> cases cert <;> simp [checkMathRow] at H ⊢
  | cons x xs ih =>
    cases outs with
    | nil => simp [checkMathRow] at H
    | cons o os =>
      cases cert with
      | nil => simp [checkMathRow] at H
      | cons c cs =>
        simp only [checkMathRow,Bool.and_eq_true,beq_iff_eq] at H
        rcases H with ⟨⟨⟨⟨hc,ho⟩,hctl⟩,hd⟩,prev⟩
        have e := localMath g i c hc
        rw [QExpr.bindSound _ _ _ _ i hctl,QExpr.bindSound _ _ _ _ i hd,ho] at e
        simp only [List.map_cons,e,ih os cs prev]

theorem signSound (g : Aig) (i : Nat → Bool) (ctl : QuadLit) (out : Nat) (cert : Local)
    (H : checkMathRow g ctl [⟨0,0,0,0⟩] [out] [cert] = true) :
    sign (ctl.read g i) = g.denote i out := by
  have e := mathRowSound g i ctl [⟨0,0,0,0⟩] [out] [cert] H
  simp only [List.map_cons,List.map_nil,List.cons.injEq,QuadLit.read,Aig.denote_zero] at e
  have chooseZero (q : Quad) : choose q ⟨false,false,false,false⟩ = false := by
    simp only [choose]
    split <;> simp
  simpa only [muxMath,chooseZero,Bool.false_xor,QuadLit.read] using e.1.symm

end PowerSCA.BoothMathSign
