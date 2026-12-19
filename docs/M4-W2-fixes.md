# M4 W2 fixes: emitter row geometry, AST cap alternative, legacy bytes

Baseline `290afd7` (audit HEAD), branch `guangchenli/fix-emit`.  Independent
audit: `docs/M4-audit-codex.md` (not passing).  W2 scope: audit items **M1**,
**M4**, **m1** (owned emitters only).

## M1 — signed correction rows are not a contiguous prefix (closed)

`signed` correction rows have non-monotone shifts (`corr_recoder` at shift `na`
before `corr_data` at shift `nd`; a Booth `corr_data` after a skipped data row),
so `search/prepare_lean.py` must not assume the recorded alias set is a prefix.

* `search/prepare_lean.py`: new `reconstruct_rows(rows, references)` rebuilds the
  **complete** list indexed by the real row ID (records kept rows, fills the
  rows that vanish modulo `2^(bit+1)` from the reference), rejecting duplicate /
  out-of-range IDs.
* `search/emit_frontier_bound.py`: the frontier start list now reads
  `shifts[row['row']]` instead of `shifts[enumerate index]`, so a middle row
  that was omitted no longer drops a contributed `corr_data` row.
* Regression `tests/test_m4_w2_row_geometry.py` (audit repro
  `mac_signed(3,2,2,T,T,2,0,signed_c=True)` -> rows `[0,1,2,4]`; Booth non-monotone
  `mac_signed(4,2,2,T,T,2,0,signed_c=True)` radix4 -> rows `[0,1,3]`); both audited
  LRAT + independent Lean `End2End.mac` when `AE_M4_ROW_AUDIT=1`.

## M4 — AST_CHAR_CAP blocked necessary small certificates (B closed, A blocked)

`search/emit_booth_math.py` kept `AST_CHAR_CAP=250000` but an over-cap cone is
now emitted with a **shared `let` encoding**: one binding per distinct gate node
(children first), so generation produces a linear-size term instead of an
exponential tree.  The tree path stays byte-identical for every cone under the
cap; budgeted callers are untouched.

* Counterexample **B** (`examples/signed_mac/signed-mac-2x2-c2.aig`,
  `--signed-a --signed-b --signed-c --assume c:1=1 --model simple`) now audits
  `End2EndAssuming.macAssuming`.
* Counterexample **A** (`mac_signed(2,2,2,T,T,4,0,signed_c=True)` radix2) now
  **generates** its certificate (no `size cap` ValueError).
* Regression `tests/test_m4_w2_ast_shared.py`.

### Precise residual blocker (counterexample A)

A's radix2 wide signed-MAC reference is a 284-gate DAG whose output-bit-4 cone
unfolds (relative to its rule cut) to ~`10^10` tree nodes.  The shared term is
now linear, but Lean's `verify`/`Expr.eval` do **not** memoize across a shared
inductive value, so the `by native_decide` in
`search/emit_edge_bound.py::generate` (the affine rule rows feeding
`AffineCertificate.traceSound`) still evaluates ~`10^10` nodes and exceeds the
per-module audit budget.  Closing A needs a *non-structural* / segmented
certificate for `emit_edge_bound` (Lean foundation change), which is outside the
W2 emitter-only scope.  A is therefore added as a **generation** regression and
the Lean audit is documented as blocked.

## m1 — legacy empty-prefix unsigned template bytes restored (closed)

`search/emit_cofactor_transfer.py` now routes the empty-prefix **unsigned `A*B`**
conditional (the exact configuration M3 supported) through the frozen
`_legacy_unsigned_top` / `_legacy_operand_bridge` (verbatim M3 text).  The new
path stays for signed, `macAssuming` (with `C`), and prefixed runs.

Byte check: the generated `proof-source/End2EndAssuming.lean` for
`assumed-simple-4x3-a0` is **2615 bytes**, sha256 `5c881c04…`, identical to the
M3 (`8cd6a8f`) `emit_top` output.

## Verification

* `python3 search/run_with_lean.py` certified replays (LRAT + independent Lean
  audit): M1 simple / radix4 cases -> `audited`; B -> `audited`; legacy unsigned
  conditional -> `audited`.
* `python3 -m unittest tests.test_m4_w2_row_geometry tests.test_m4_w2_ast_shared
  tests.test_signed_mac tests.test_conditional_end_to_end tests.test_cofactor`
  -> OK.
* `ast` byte-identity for the ≤-cap path: cross-checked against the pre-change
  `emit_booth_math.ast` over every literal of a real augmented AIG (267/267
  identical) and `_ast_len` matches the materialised length exactly.
