# M4 W5: raw-terminal carry step (closed) and the radix2 shared-cone affine rule (precise blocker)

Branch `guangchenli/fix-cert`. Scope: audit items **M4** (counterexample **A**) plus
the W4-reported M3 whole-word carry boundary for `fixed_unsigned(2,3,['a:1=0'])`.

Two independent results:

1. **`emit_terminal_bound` carry step is fixed.** The unsigned-sparse top bit
   (`fixed_unsigned(2,3,['a:1=0'])`, result bit 4) now audits; previously
   `search/emit_terminal_bound.py` ended the carry proof with a bare `omega`
   on a residual goal `omega` cannot discharge, which produced `sorryAx`.
2. **Counterexample A (radix2 wide signed MAC) is a real foundation blocker.**
   The shared `let` encoding makes the term linear, but Lean's `verify`
   (`AffineCertificate.check`) and `Expr.eval` are *non-memoizing* structural
   recursions, so a **single** closed obligation still unfolds the DAG cone
   into its ~`10^10`-node tree.  Closing A needs a new, memoizing/segmented
   soundness for the affine rule; the minimal design is given below.

---

## 1. Raw-terminal carry step (closed)

### Failure

`fixed_unsigned(2, 3, ['a:1=0'])` is M3's unsigned sparse word **without** an
addend.  Its reference word has two constant-zero top bits, so the raw terminal
carry interface (`emit_terminal_bound`) proves

```lean
theorem closedFromCarry (i) (carryExact) :
    (total G i frontier / 2^(cut+d)) % 2 = bitN (source.denote i src)
```

The old emitter ended with

```lean
  have A (b : Bool) : bitN b ≤ 1 := by cases b <;> decide
  simp only [wordTerms,total,weightAt,Nat.reducePow,Nat.add_zero,one_mul]
  have h0 := A (G.denote i 0)
  have h1 := A (G.denote i 0)
  omega
```

After unfolding, the residual goal for bit 4 is

```
⊢ (bitN (G.denote i 0) + 2 * bitN (G.denote i 0)) / 2 % 2 = bitN (G.denote i 0)
```

with only `bitN (G.denote i 0) ≤ 1`.  This is true (`x∈{0,1} ⇒ (3x)/2%2 = x`) but
`omega` cannot linearize the nested `/`/`%` of the bounded `bitN` atom
(`omega could not prove the goal`; `#print axioms` shows `sorryAx`;
`Bit4.RawTerminal: failed`).

### Fix

Add a shared foundation lemma that reads the top digit off a positional
weighted word **once**, by pure arithmetic:

* `lean-foundation/WeightedTraceGeneric.lean`
  * `bitWordVal : List Nat → Nat` (`[] ↦ 0`, `b::bs ↦ b + 2 * bitWordVal bs`);
  * `bitN_le_one : bitN b ≤ 1`;
  * `val_digit : bitWordVal bs / 2^d % 2 = bs[d]` for `bs[j] ≤ 1`;
  * `total_mapIdx_shift : total g i (lits.mapIdx (fun j l => (j+k,l))) = 2^k * bitWordVal (lits.map (fun l => bitN (g.denote i l)))`;
  * `total_mapIdx_digit : (total g i (lits.mapIdx (fun j l => (j,l))) : Nat) / 2^d % 2 = bitN (g.denote i (lits[d]))`.

  `#print axioms total_mapIdx_digit` → `[propext, Classical.choice, Quot.sound]`
  (no `sorryAx`).

* `search/emit_terminal_bound.py` — the carry step now emits

  ```lean
  have hlen : {d} < ({word} : List Nat).length := by decide
  have h := AffinityEngine.WeightedTraceGeneric.total_mapIdx_digit G i ({word} : List Nat) {d} hlen
  simpa [wordTerms, List.mapIdx_cons] using h
  ```

  where `word = r['word']` and `d = r['window_width']-1`.  This is branch-free
  (no 2^pins enumeration) and needs no `omega`.

### Verification (bounded)

* Foundation builds; `total_mapIdx_digit` axiom set above.
* Per-bit Lean `RawTerminal` replay of `fixed_unsigned(2,3,['a:1=0'])` for
  bits 0,1,2,3,4 each compile with **no `sorryAx`**.
* Full certified `run_word` replay of the whole 5-bit word (no aggregate):
  `summary.audited == 5`, each bit `returncode == 0`, top bit audited
  (see `tests/test_m4_w5_terminal.py`).
* Regression `tests/test_m4_w5_terminal.py` (fast emitter-shape test always;
  certified replay under `AE_M4_W5_TERMINAL=1`).
* `AE_WORD_FIX_E2E=1` M3 replay still passes:
  `test_unsigned_sparse_without_addend` (partial 0..3, `conjunction`) and
  `test_unsigned_sparse_recoder_without_addend` (signed `fixed_signed`),
  both `audited`.

### Residual (out of W5 scope, `emit_word_aggregate.py` forbidden here)

The *whole-word aggregate* for this spec still fails, but at a different place:
the degenerate word has two identical source literals (`poLits = [12,14,16,0,0]`),
so the full-word `simp only [..., bit3, bit4]` cannot tell them apart
(`Word.End2End: Type mismatch`).  This is inside `search/emit_word_aggregate.py`
(not an owned file); the M3 contract intentionally used the partial word 0..3
for exactly this degenerate geometry.  The per-bit coverage (the actual carry
blocker W4 reported) is now complete.

---

## 2. Counterexample A — precise blocker

```
spec = mac_signed(2, 2, 2, True, True, 4, 0, signed_c=True); model radix2
```

### Observed (bounded runs, ≤2 cores)

* Generation succeeds (W2 `_shared_ast`): the emitted `CheckedBound_*` modules
  contain the let-shared cone and are ~8–22 KB.
* `run_with_lean.py ... --model radix2` full audit: wall `33m52s`; with
  `--lean-seconds 2000` the two modules
  `CheckedBound_...cut3_3_via2_0_{lower,upper}` time out (`rc=124`);
  `independently_audited=false`.
* Isolating the `reduce` theorem of `CheckedBound_...cut3_3...lower`
  (`AffineCertificate.traceSound F i initial reduced moves (by native_decide) (by native_decide)`)
  compiles in **`35m19s`** (~the same as the whole module).
* Separating the two `native_decide` obligations:
  * `V : run initial (moves moves) = reduced` — **fast** (<1 s);
  * `K : moves.all (fun q => check F q.2) = true` — dominated by
    `check F row129`; **a single bounded compile of that one `check` did not
    return within 30 min** (and was terminated).  The other eight rows'
    `check` are all fast.

So the cost is `AffineCertificate.check`, and specifically a *single* row whose
one term body is the heavy shared cone.

### Mechanism (why `let`-sharing does not help the audit)

`AffineCertificate.check g r = r.terms.all (forms g r.pins) && (allBits r.pins.size).all (fun b => textValue (lookup b) r.terms == 0)`, and

* `forms` calls `verify g pins t.lit t.body`;
* `textValue` calls `t.body.eval env`.

Both `verify` and `Expr.eval` (`FreeCutTruth.lean:14,21`) are **structural
recursions over `Expr` with no memo table**:

```lean
def Expr.eval (x) : Expr → Bool
  | .and p q => p.eval x && q.eval x
```

The W2 `_shared_ast` emits `e350 = (let e14 := …; …; e350)`, i.e. the *term*
is linear (one `let` binding per distinct gate node).  But sharing a value is
**not** the same as memoizing a function: `Expr.eval`/`verify` still make one
recursive call per *occurrence* in the unfolded tree, so the number of
recursive calls equals the tree size (~`10^10` for row129's cone), independent
of the data sharing.  `native_decide` compiles `verify`/`Expr.eval`, but the
compiled functions visit every tree occurrence too; the kernel is not the
bottleneck (the proof is composed from `verifySound`, which is once).

This is row129's `check` alone, so *no* decomposition of the `2^pins`
enumeration helps: for every one of the 128 pin assignments `textValue`
re-walks the tree.  Segmented enumeration leaves the ~`10^10`-node per-assignment
cost unchanged.  The `first | omega | case-split` style fix used for the
terminal section is irrelevant here (the obstacle is evaluation, not `omega`).

### What does **not** work (tried / ruled out)

* W2 shared `let` — fixes generation, not the audit (this section).
* Case-split / `omega` tactics — not an arithmetic-tactic failure.
* Splitting `moves` into several `traceSound` calls — each row's `check` still
  runs the giant body.
* Splitting the `allBits` enumeration — per-assignment body cost is unchanged.

### Minimal foundation change to close A

The affine rule's soundness needs a **memoizing / per-node** semantics instead
of `Expr.eval`/`verify` on the tree.  Concretely:

1. New certificate payload (foundation, `AffineCertificate.lean`):
   a `Dag` per term body — a **topological list** of gate definitions
   `node : List (Nat × Nat × Nat)` with `(lit, left, right)`, each `left/right`
   being a pin index, a literal constant, or the id of an *earlier* node —
   plus a root id.
2. New evaluator/checker (foundation):
   * `dagVerify : Aig → Array Nat → List … → Bool` — checks each node's local
     cut once against `a.ands` (O(#nodes));
   * `dagEval : (Nat → Bool) → List … → Nat → Bool` — a **fold** over the
     node list carrying a `Array Bool`/`List (Nat × Bool)` memo, so each gate
     is evaluated once (O(#nodes));
   * `dagSound`/`valid` lemmas by list induction, reusing `verifySound` per
     node, yielding `eval (valuation g i) (toLinear r) = 0` from the `Dag`
     check — no `native_decide` over the tree.
3. Route over-cap cones to the `Dag` `Rel` in `search/emit_edge_bound.py`
   (`generate`), keeping the ≤-cap `Expr` path byte-identical.

Blocker for W5 to implement this alone: step 1/3 must consume the cone that
`search/emit_booth_math._shared_ast` produces (the body format), and
`emit_booth_math.py` is **outside W5's owned file set** (`emit_booth_math.py`,
`emit_math_join.py` … are explicitly excluded).  The `Dag` payload must therefore
either be emitted by `emit_booth_math` (coordinator decision) or by a new generic
cone walker in `emit_edge_bound.py` reusing the already-random-access `G`
(`emit_edge_bound.generate` already has `n, G` and can produce the topological
node list itself).  The latter is feasible and stays in W5's files: `generate`
would emit `Dag` bodies for the three rule rows instead of calling
`emit_booth_math.ast`.

Given the size/risk (new foundation inductive + memoized-eval soundness proof +
emitter format change touching a hot, heavily-consumed certificate path) this
exceeds the W5 budget and is handed to the coordinator with the design above,
rather than attempted partially.

## Axioms (`#print axioms`)

* `AffinityEngine.WeightedTraceGeneric.total_mapIdx_digit`
  → `[propext, Classical.choice, Quot.sound]` (no `sorryAx`).
* `AffinityEngine.RawTerminal.closedFromCarry` (replayed, all bits)
  → `propext, Classical.choice, Quot.sound` + approved
  `*._native.native_decide.ax_*` stubs (no `sorryAx`).

---

## 3. Counterexample A closed (M4 W6): memoized `Dag` certificate

W6 implements the design in section 2 on branch `guangchenli/fix-dag` (main
`f186136`).  The blocker was that sharing a **value** (the W2 `let` cone) is not
the same as memoizing a **function**: `AffineCertificate.check`'s `verify` and
`Expr.eval` were structural recursions over the `Expr` *tree*, so a single row
still unfolded the cone into its ~`10^10`-node tree.  `native_decide` compiles
those recursions but the compiled functions visit every tree occurrence too.

### Foundation (`lean-foundation/AffineCertificate.lean`)

* `DagRef` (`ff`/`tt`/`pin j`/`npin j`/`node k`/`neg k`), `DagNode` (`lit`,
  `left`, `right`), `Dag := List DagNode`, `nodeLit`, `DagRef.getLit`,
  `DagRef.ok`.
* `dagVerifyGo`/`dagVerify` check each node's local cut against `a.ands` once and
  require every reference to name an *earlier* node (`k < p`) and a smaller
  literal; `dagEvalGo`/`dagEval` fold a **list memo** — each distinct gate is
  evaluated once and read back by index.  (A closure/`Nat → Bool` memo was tried
  first; under Lean's eager evaluation `f k` re-walks the chain and re-unfolds
  the cone, so the list memo is required.)
* `dagSound` is proved by list induction over `dagVerifyGo`, sustaining the
  invariant `memo k = g.denote i (nodeLit nodes k)` and closing each node with
  `Aig.denote_and_lit`, reusing `Ref.eval_sound` per reference.  `DagT`/`DagRel`/
  `dagToLinear`/`dagForms`/`dagTextValue`/`dagCheck`/`dagValid`/`dagMoves`/
  `dagTraceSound` mirror the affine rule on `DagT` bodies.

### Emitter (`search/emit_edge_bound.py`)

* `dag_cone(n, G, pins, lit)` builds the topological node list + root reference
  for a cone (post-order, one node per distinct gate literal).
* `generate` scans each rule row's terms; if any cone takes the shared `let`
  branch (`ast(...)` starts with `(let `), the **whole module** is emitted with
  `DagRel` rows and `dagTraceSound`.  The under-cap path (`Rel` +
  `traceSound`) is byte-identical — verified on the radix2 `cut2` module.

### Verification (≤2 cores, Lean calls `timeout`-bounded)

* Counterexample A `mac_signed(2,2,2,True,True,4,0,signed_c=True)`, model
  `radix2`: end-to-end `run_with_lean.py` now finishes in **40.5 s** wall (was
  `33m52s` and `independently_audited=false`); `status.lean_end_to_end=audited`,
  `audit_theorem=AffinityEngine.End2End.mac`, audit index
  `independently_audited=true`, `blocked={}`.
* `#print axioms`:
  * `AffinityEngine.AffineCertificate.dagSound`
    → `[propext, Classical.choice, Quot.sound]`;
  * `dagValid`, `dagTraceSound` → same;
  * the concrete `CheckedBound_...cut3_3_via2_0_lower.bound` → `propext`,
    `Classical.choice`, `Quot.sound` + approved `*._native.native_decide.ax_*`
    stubs.  No `sorryAx` in any audit log.
* Regression: `python3 -m unittest discover -s tests` → 362 tests, OK
  (28 skipped, all opt-in).  `tests/test_m4_w6_dag.py` pins the `Dag` cone shape
  (fast) and the certified replay (opt-in `AE_M4_W6_DAG=1`).

### Secondary (whole-word aggregate of the degenerate spec)

`emit_word_aggregate.py` (temporarily owned here) now disambiguates the pasted
bits with `nth_rewrite 1 [bit{k} i]` instead of `simp only [..., bit3, bit4]`.
For `fixed_unsigned(2,3,['a:1=0'])` the two constant-zero top bits share the
source literal `0`, so a set-based rewrite applied one bit's equation to both
positions and the assembled list could not match `mod_pow_eq_wordOfBits`
(`Word.End2End: Type mismatch`).  With per-position `nth_rewrite` the full 5-bit
word aggregates and audits (5/5 bits + `AffinityEngine.Word.End2End.word`,
`aggregate.status=audited`, no `sorryAx`).
