import P63ColdFreshBoothBase
open PacSat PowerSCA.FreeCutTruth
open PowerSCA.P63ColdFreshBoothBase
namespace PowerSCA.P63ColdFiniteMux

def allBits : Nat → List (List Bool)
  | 0 => [[]]
  | n+1 => (allBits n).flatMap (fun xs => [false::xs,true::xs])

theorem enumerate (a : List Bool) : a ∈ allBits a.length := by
  induction a with
  | nil => decide
  | cons b t ih =>
    simp only [List.length_cons,allBits,List.mem_flatMap]
    refine ⟨t, ih, ?_⟩
    cases b <;> simp

structure QExpr where
  p0 : Expr
  p1 : Expr
  p2 : Expr
  p3 : Expr

def QExpr.eval (env : Nat → Bool) (q : QExpr) : Quad :=
  ⟨q.p0.eval env,q.p1.eval env,q.p2.eval env,q.p3.eval env⟩

structure Local where
  pins : Array Nat
  out : Nat
  body : Expr
  ctl : QExpr
  data : QExpr

def lookup (b : List Bool) (j : Nat) : Bool := (b[j]?).getD false

def compatible (r : Local) (b : List Bool) : Bool :=
  r.body.eval (lookup b) == mux (r.ctl.eval (lookup b)) (r.data.eval (lookup b))

def check (g : Aig) (r : Local) : Bool :=
  verify g r.pins r.out r.body && (allBits r.pins.size).all (compatible r)

theorem localEval (g : Aig) (i : Nat → Bool) (r : Local) (ok : check g r = true) :
      g.denote i r.out =
        mux (r.ctl.eval (fun j => g.denote i (r.pins[j]?.getD 0)))
            (r.data.eval (fun j => g.denote i (r.pins[j]?.getD 0))) := by
  simp only [check,Bool.and_eq_true] at ok
  let b := r.pins.toList.map (g.denote i)
  have M : b.length = r.pins.size := by simp [b]
  have H : b ∈ allBits r.pins.size := M ▸ enumerate b
  have B := List.all_eq_true.mp ok.2 b H
  have T : lookup b = fun j => g.denote i (r.pins[j]?.getD 0) := by
    funext j
    simp only [b,lookup,List.getElem?_map,Array.getElem?_toList]
    cases A : r.pins[j]? <;> simp [A,Aig.denote_zero]
  simp only [compatible,T,beq_iff_eq] at B
  exact (verifySound g r.pins i r.body r.out ok.1).symm.trans B
end PowerSCA.P63ColdFiniteMux

namespace PowerSCA.P63ColdFiniteMux
open PacSat PowerSCA.FreeCutTruth PowerSCA.P63ColdFreshBoothBase

structure QuadLit where
  p0 : Nat
  p1 : Nat
  p2 : Nat
  p3 : Nat

def QuadLit.read (g : Aig) (i : Nat → Bool) (q : QuadLit) : Quad :=
  ⟨g.denote i q.p0,g.denote i q.p1,g.denote i q.p2,g.denote i q.p3⟩

def QExpr.binds (g : Aig) (pins : Array Nat) (q : QExpr) (l : QuadLit) : Bool :=
  ((verify g pins l.p0 q.p0 && verify g pins l.p1 q.p1) && verify g pins l.p2 q.p2) &&
    verify g pins l.p3 q.p3

theorem QExpr.bindSound (g : Aig) (pins : Array Nat) (q : QExpr) (l : QuadLit) (i : Nat → Bool)
    (H : q.binds g pins l = true) :
    q.eval (fun k => g.denote i (pins[k]?.getD 0)) = l.read g i := by
  simp only [QExpr.binds,Bool.and_eq_true] at H
  rcases H with ⟨⟨⟨a,b⟩,c⟩,d⟩
  have t0 := verifySound g pins i q.p0 l.p0 a
  have t1 := verifySound g pins i q.p1 l.p1 b
  have t2 := verifySound g pins i q.p2 l.p2 c
  have t3 := verifySound g pins i q.p3 l.p3 d
  simp only [QExpr.eval,QuadLit.read,t0,t1,t2,t3]

def checkRow (g : Aig) (ctl : QuadLit) : List QuadLit → List Nat → List Local → Bool
  | [], [], [] => true
  | b::bs, o::os, c::cs =>
    check g c && (c.out == o) && c.ctl.binds g c.pins ctl &&
      c.data.binds g c.pins b && checkRow g ctl bs os cs
  | _, _, _ => false

theorem checkRowSound (g : Aig) (i : Nat → Bool) (ctl : QuadLit)
    (ls : List QuadLit) (outs : List Nat) (cert : List Local) (H : checkRow g ctl ls outs cert = true) :
    outs.map (g.denote i) = (ls.map (QuadLit.read g i)).map (mux (ctl.read g i)) := by
  induction ls generalizing outs cert with
  | nil => cases outs <;> cases cert <;> simp [checkRow] at H ⊢
  | cons x xs ih =>
    cases outs with
    | nil => simp [checkRow] at H
    | cons o os =>
      cases cert with
      | nil => simp [checkRow] at H
      | cons c cs =>
        simp only [checkRow,Bool.and_eq_true,beq_iff_eq] at H
        rcases H with ⟨⟨⟨⟨hc,ho⟩,hctl⟩,hd⟩,prev⟩
        have e := localEval g i c hc
        rw [QExpr.bindSound _ _ _ _ i hctl,QExpr.bindSound _ _ _ _ i hd,ho] at e
        simp only [List.map_cons,e,ih os cs prev]
end PowerSCA.P63ColdFiniteMux
