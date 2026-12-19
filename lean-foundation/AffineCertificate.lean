import FiniteMux
import LinearTrace
open PacSat AffinityEngine.FreeCutTruth AffinityEngine.LinearTrace
open AffinityEngine.FiniteMux AffinityEngine.FreshBoothBase
namespace AffinityEngine.AffineCertificate

structure T where
  lit : Nat       -- 0 is the affine constant, not the zero AIG wire.
  coef : Int
  body : Expr

structure Rel where
  pins : Array Nat
  terms : List T

def toLinear (r : Rel) : Linear :=
  r.terms.map fun t => (t.lit,t.coef)

def textValue (env : Nat → Bool) : List T → Int
  | [] => 0
  | t::ts => t.coef * (if t.lit=0 then 1 else bi (t.body.eval env)) + textValue env ts

def forms (g : Aig) (pins : Array Nat) (t : T) : Bool :=
  if t.lit=0 then true else verify g pins t.lit t.body

def check (g : Aig) (r : Rel) : Bool :=
  r.terms.all (forms g r.pins) &&
  (allBits r.pins.size).all (fun b => textValue (lookup b) r.terms == 0)

private theorem valOf (g : Aig) (i : Nat → Bool) (pins : Array Nat) (ts : List T)
    (ok : ts.all (forms g pins) = true) :
    eval (valuation g i) (ts.map (fun t => (t.lit,t.coef))) =
    textValue (fun k => g.denote i (pins[k]?.getD 0)) ts := by
  induction ts with
  | nil => rfl
  | cons t ts ih =>
    simp only [List.all_cons,Bool.and_eq_true] at ok
    simp only [List.map_cons,eval,textValue,ih ok.2]
    by_cases H : t.lit=0
    · simp [valuation,H]
    · have V : verify g pins t.lit t.body = true := by simpa [forms,H] using ok.1
      have P := verifySound g pins i t.body t.lit V
      simp only [valuation,H,if_false,P]

theorem valid (g : Aig) (i : Nat → Bool) (r : Rel) (ok : check g r = true) :
    eval (valuation g i) (toLinear r) = 0 := by
  simp only [check,Bool.and_eq_true] at ok
  let b := r.pins.toList.map (g.denote i)
  have M : b.length = r.pins.size := by simp [b]
  have H : b ∈ allBits r.pins.size := M ▸ enumerate b
  have B := List.all_eq_true.mp ok.2 b H
  have T : lookup b = fun j => g.denote i (r.pins[j]?.getD 0) := by
    funext j
    simp only [b,lookup,List.getElem?_map,Array.getElem?_toList]
    cases A : r.pins[j]? <;> simp [A,Aig.denote_zero]
  simpa only [toLinear,valOf g i r.pins r.terms ok.1,T,beq_iff_eq] using B

def moves (rs : List (Int × Rel)) : List Move :=
  rs.map (fun (c,x) => (c,toLinear x))

theorem traceSound (g : Aig) (i : Nat → Bool) (initial final : Linear)
    (rs : List (Int × Rel)) (K : rs.all (fun q=>check g q.2) = true)
    (V : run initial (moves rs) = final) :
    eval (valuation g i) initial = eval (valuation g i) final := by
  apply sound _ _ _ _ _ V
  intro m hm
  unfold moves at hm
  obtain ⟨q,hq,rfl⟩ := List.mem_map.mp hm
  exact valid g i q.2 (List.all_eq_true.mp K q hq)
/-- A reference into a `Dag` cone: a constant, a pin, or the value of an earlier node. -/
inductive DagRef where
  | ff
  | tt
  | pin  (j : Nat)
  | npin (j : Nat)
  | node (k : Nat)
  | neg  (k : Nat)
  deriving Inhabited

/-- One gate definition: its AIG literal and the two references its AND reads. -/
structure DagNode where
  lit : Nat
  left : DagRef
  right : DagRef
  deriving Inhabited

abbrev Dag := List DagNode

def nodeLit (nodes : Dag) (k : Nat) : Nat := (nodes[k]?.map DagNode.lit).getD 0

def DagRef.getLit (nodes : Dag) (pins : Array Nat) : DagRef → Nat
  | .ff => 0
  | .tt => 1
  | .pin j => (pins[j]?).getD 0
  | .npin j => AffinityEngine.OrTree.negLit ((pins[j]?).getD 0)
  | .node k => nodeLit nodes k
  | .neg k => AffinityEngine.OrTree.negLit (nodeLit nodes k)

def DagRef.ok (pins : Array Nat) (p : Nat) : DagRef → Bool
  | .ff => true
  | .tt => true
  | .pin j => decide (j < pins.size)
  | .npin j => decide (j < pins.size)
  | .node k => decide (k < p)
  | .neg k => decide (k < p)

def envOf (g : Aig) (i : Nat → Bool) (pins : Array Nat) : Nat → Bool :=
  fun j => g.denote i (pins[j]?.getD 0)

/-- Memoized value lookup: index ``k`` reads the stored value of node ``k``. -/
def DagRef.val (env : Nat → Bool) (acc : List Bool) : DagRef → Bool
  | .ff => false
  | .tt => true
  | .pin j => env j
  | .npin j => !env j
  | .node k => acc.getD k false
  | .neg k => !acc.getD k false

def DagNode.val (env : Nat → Bool) (acc : List Bool) (nd : DagNode) : Bool :=
  nd.left.val env acc && nd.right.val env acc

def dagVerifyGo (g : Aig) (pins : Array Nat) (nodes : Dag) (p : Nat) : Dag → Bool
  | [] => true
  | nd :: rest =>
      (nd.lit % 2 == 0) && decide (2 * g.ninputs < nd.lit) &&
      nd.left.ok pins p && nd.right.ok pins p &&
      decide (nd.left.getLit nodes pins < nd.lit) &&
      decide (nd.right.getLit nodes pins < nd.lit) &&
      (g.ands[nd.lit / 2 - g.ninputs - 1]? ==
        some (nd.left.getLit nodes pins, nd.right.getLit nodes pins)) &&
      dagVerifyGo g pins nodes (p + 1) rest

def dagVerify (g : Aig) (pins : Array Nat) (root : DagRef) (lt : Nat) (nodes : Dag) : Bool :=
  dagVerifyGo g pins nodes 0 nodes && root.ok pins nodes.length &&
    (root.getLit nodes pins == lt)

/-- Fold that stores each node's value in a list memo, so every distinct gate is
    evaluated once and read back by index (a closure memo would re-walk the chain
    and unfold the cone into a tree again). -/
def dagEvalGo (env : Nat → Bool) (acc : List Bool) : Dag → List Bool
  | [] => acc
  | nd :: rest => dagEvalGo env (acc ++ [nd.val env acc]) rest

def dagEval (env : Nat → Bool) (nodes : Dag) : List Bool :=
  dagEvalGo env [] nodes

-- equation lemmas (definitional; keep `simp` from unfolding the whole list)
theorem dagVerifyGo_nil (g pins nodes p) : dagVerifyGo g pins nodes p ([] : Dag) = true := rfl
theorem dagVerifyGo_cons (g pins nodes p nd rest) :
    dagVerifyGo g pins nodes p (nd :: rest) =
      ((nd.lit % 2 == 0) && decide (2 * g.ninputs < nd.lit) &&
      nd.left.ok pins p && nd.right.ok pins p &&
      decide (nd.left.getLit nodes pins < nd.lit) &&
      decide (nd.right.getLit nodes pins < nd.lit) &&
      (g.ands[nd.lit / 2 - g.ninputs - 1]? ==
        some (nd.left.getLit nodes pins, nd.right.getLit nodes pins)) &&
      dagVerifyGo g pins nodes (p + 1) rest) := rfl

theorem nodeLit_append_cons (pre : Dag) (nd : DagNode) (rest : Dag) :
    nodeLit (pre ++ nd :: rest) pre.length = nd.lit := by
  unfold nodeLit
  rw [List.getElem?_append_right (by simp), Nat.sub_self]
  rfl

theorem getD_append_left' {acc tail : List Bool} {k : Nat} (hk : k < acc.length) :
    (acc ++ tail).getD k false = acc.getD k false := by
  simp only [List.getD_eq_getElem?_getD, List.getElem?_append_left hk]

theorem getD_append_self {acc : List Bool} {v : Bool} {k : Nat} (hk : k = acc.length) :
    (acc ++ [v]).getD k false = v := by
  subst hk
  rw [List.getD_eq_getElem?_getD, List.getElem?_append_right (Nat.le_refl _), Nat.sub_self]
  rfl

theorem dagEvalGo_append (env : Nat → Bool) (acc : List Bool) (nodes : Dag) :
    ∃ tail, dagEvalGo env acc nodes = acc ++ tail := by
  induction nodes generalizing acc with
  | nil => exact ⟨[], by simp [dagEvalGo]⟩
  | cons nd rest ih =>
      obtain ⟨tail, ht⟩ := ih (acc ++ [nd.val env acc])
      exact ⟨[nd.val env acc] ++ tail, by rw [dagEvalGo, ht, List.append_assoc, List.singleton_append]⟩

theorem Ref.eval_sound (g : Aig) (pins : Array Nat) (i : Nat → Bool) (all : Dag)
    (acc : List Bool) (p : Nat)
    (hacc : ∀ k, k < p → acc.getD k false = g.denote i (nodeLit all k))
    (r : DagRef) (hok : r.ok pins p = true) :
    r.val (envOf g i pins) acc = g.denote i (r.getLit all pins) := by
  cases r with
  | ff => simp [DagRef.val, DagRef.getLit, Aig.denote_zero]
  | tt => simp [DagRef.val, DagRef.getLit, Aig.denote_one]
  | pin j => simp [DagRef.val, DagRef.getLit, envOf]
  | npin j =>
      simp only [DagRef.val, DagRef.getLit, envOf]
      exact (AffinityEngine.OrTree.negVal g i ((pins[j]?).getD 0)).symm
  | node k =>
      have hk : k < p := by simpa [DagRef.ok] using hok
      simp only [DagRef.val, DagRef.getLit]
      exact hacc k hk
  | neg k =>
      have hk : k < p := by simpa [DagRef.ok] using hok
      simp only [DagRef.val, DagRef.getLit]
      rw [hacc k hk]
      exact (AffinityEngine.OrTree.negVal g i (nodeLit all k)).symm

theorem dagEvalGo_sound (g : Aig) (pins : Array Nat) (i : Nat → Bool) (all : Dag) :
    ∀ (pre nodes : Dag) (acc : List Bool) (p : Nat),
      all = pre ++ nodes →
      p = pre.length →
      acc.length = p →
      (∀ k, k < p → acc.getD k false = g.denote i (nodeLit all k)) →
      dagVerifyGo g pins all p nodes = true →
      ∃ tail, dagEvalGo (envOf g i pins) acc nodes = acc ++ tail ∧
        tail.length = nodes.length ∧
        (∀ j, j < nodes.length → tail.getD j false = g.denote i (nodeLit all (p + j))) := by
  intro pre nodes
  induction nodes generalizing pre with
  | nil =>
      intro acc p hpre hp hlen hacc hv
      exact ⟨[], by simp [dagEvalGo], rfl, by intro j hj; simp at hj⟩
  | cons nd rest ih =>
      intro acc p hpre hp hlen hacc hv
      rw [dagVerifyGo_cons] at hv
      simp only [Bool.and_eq_true, beq_iff_eq, decide_eq_true_eq] at hv
      obtain ⟨⟨⟨⟨⟨⟨⟨heven, hgt⟩, hokl⟩, hokr⟩, hltl⟩, hltr⟩, hcut⟩, hrest⟩ := hv
      have hpnd : nodeLit all p = nd.lit := by
        rw [hpre, hp]; exact nodeLit_append_cons pre nd rest
      have hval : nd.val (envOf g i pins) acc = g.denote i nd.lit := by
        have hl := Ref.eval_sound g pins i all acc p hacc nd.left hokl
        have hr := Ref.eval_sound g pins i all acc p hacc nd.right hokr
        have hand := Aig.denote_and_lit g i (l := nd.lit) heven (by omega) hgt hcut hltl hltr
        unfold DagNode.val
        rw [hl, hr, hand]
      obtain ⟨tail, htail, hlen2, hsound⟩ :=
        ih (pre ++ [nd]) (acc ++ [nd.val (envOf g i pins) acc]) (p + 1)
          (by rw [hpre, List.append_assoc]; rfl) (by simp [hp]) (by simp [hlen])
          (by
            intro k hk
            by_cases hkp : k = p
            · rw [getD_append_self (by omega), hval, hkp, hpnd]
            · rw [getD_append_left' (by simp [hlen]; omega)]
              exact hacc k (by omega))
          hrest
      refine ⟨nd.val (envOf g i pins) acc :: tail, ?_, ?_, ?_⟩
      · rw [dagEvalGo, htail, List.append_assoc, List.singleton_append]
      · rw [List.length_cons, hlen2, List.length_cons]
      · intro j hj
        cases j with
        | zero => simp [List.getD_cons_zero, hval, hpnd]
        | succ m =>
            rw [List.getD_cons_succ]
            rw [hsound m (by rw [List.length_cons] at hj; omega)]
            have he : (p + 1) + m = p + (m + 1) := by omega
            rw [he]

theorem dagEval_sound (g : Aig) (pins : Array Nat) (i : Nat → Bool) (nodes : Dag)
    (hgo : dagVerifyGo g pins nodes 0 nodes = true) :
    ∀ k, k < nodes.length →
      (dagEval (envOf g i pins) nodes).getD k false = g.denote i (nodeLit nodes k) := by
  intro k hk
  obtain ⟨tail, htail, hlen, hsound⟩ :=
    dagEvalGo_sound g pins i nodes [] nodes [] 0 (by simp) rfl rfl (by intro k hk; omega) hgo
  have h := hsound k hk
  simpa [dagEval, htail, List.length_nil, Nat.zero_add] using h

theorem dagSound (g : Aig) (pins : Array Nat) (i : Nat → Bool) (nodes : Dag)
    (root : DagRef) (lt : Nat) (h : dagVerify g pins root lt nodes = true) :
    root.val (envOf g i pins) (dagEval (envOf g i pins) nodes) = g.denote i lt := by
  simp only [dagVerify, Bool.and_eq_true, beq_iff_eq] at h
  obtain ⟨⟨hgo, hok⟩, hlit⟩ := h
  have hfs : ∀ k, k < nodes.length →
      (dagEval (envOf g i pins) nodes).getD k false = g.denote i (nodeLit nodes k) :=
    dagEval_sound g pins i nodes hgo
  have hr := Ref.eval_sound g pins i nodes (dagEval (envOf g i pins) nodes) nodes.length hfs root hok
  rw [hr, hlit]



structure DagT where
  lit : Nat
  coef : Int
  nodes : Dag
  root : DagRef

structure DagRel where
  pins : Array Nat
  terms : List DagT

def dagToLinear (r : DagRel) : Linear :=
  r.terms.map fun t => (t.lit, t.coef)

def dagForms (g : Aig) (pins : Array Nat) (t : DagT) : Bool :=
  if t.lit = 0 then true else dagVerify g pins t.root t.lit t.nodes

def dagTermVal (env : Nat → Bool) (t : DagT) : Int :=
  t.coef * (if t.lit = 0 then 1 else bi (t.root.val env (dagEval env t.nodes)))

def dagTextValue (env : Nat → Bool) : List DagT → Int
  | [] => 0
  | t :: ts => dagTermVal env t + dagTextValue env ts

def dagCheck (g : Aig) (r : DagRel) : Bool :=
  r.terms.all (dagForms g r.pins) &&
  (allBits r.pins.size).all (fun b => dagTextValue (lookup b) r.terms == 0)

private theorem dagValOf (g : Aig) (i : Nat → Bool) (pins : Array Nat) (ts : List DagT)
    (ok : ts.all (dagForms g pins) = true) :
    eval (valuation g i) (ts.map (fun t => (t.lit,t.coef))) =
    dagTextValue (fun k => g.denote i (pins[k]?.getD 0)) ts := by
  induction ts with
  | nil => rfl
  | cons t ts ih =>
    simp only [List.all_cons,Bool.and_eq_true] at ok
    simp only [List.map_cons,eval,dagTextValue,ih ok.2]
    by_cases H : t.lit=0
    · simp [valuation,H,dagTermVal]
    · have V : dagVerify g pins t.root t.lit t.nodes = true := by simpa [dagForms,H] using ok.1
      have P : t.root.val (fun k => g.denote i (pins[k]?.getD 0))
          (dagEval (fun k => g.denote i (pins[k]?.getD 0)) t.nodes) = g.denote i t.lit :=
        dagSound g pins i t.nodes t.root t.lit V
      simp only [valuation,H,if_false,P,dagTermVal]

theorem dagValid (g : Aig) (i : Nat → Bool) (r : DagRel) (ok : dagCheck g r = true) :
    eval (valuation g i) (dagToLinear r) = 0 := by
  simp only [dagCheck,Bool.and_eq_true] at ok
  let b := r.pins.toList.map (g.denote i)
  have M : b.length = r.pins.size := by simp [b]
  have H : b ∈ allBits r.pins.size := M ▸ enumerate b
  have B := List.all_eq_true.mp ok.2 b H
  have T : lookup b = fun j => g.denote i (r.pins[j]?.getD 0) := by
    funext j
    simp only [b,lookup,List.getElem?_map,Array.getElem?_toList]
    cases A : r.pins[j]? <;> simp [A,Aig.denote_zero]
  simpa only [dagToLinear,dagValOf g i r.pins r.terms ok.1,T,beq_iff_eq] using B

def dagMoves (rs : List (Int × DagRel)) : List Move :=
  rs.map (fun (c,x) => (c,dagToLinear x))

theorem dagTraceSound (g : Aig) (i : Nat → Bool) (initial final : Linear)
    (rs : List (Int × DagRel)) (K : rs.all (fun q=>dagCheck g q.2) = true)
    (V : run initial (dagMoves rs) = final) :
    eval (valuation g i) initial = eval (valuation g i) final := by
  apply sound _ _ _ _ _ V
  intro m hm
  unfold dagMoves at hm
  obtain ⟨q,hq,rfl⟩ := List.mem_map.mp hm
  exact dagValid g i q.2 (List.all_eq_true.mp K q hq)

end AffinityEngine.AffineCertificate
