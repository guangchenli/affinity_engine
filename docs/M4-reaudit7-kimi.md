# M4 第七次复审报告（kimi-k3.1-pro）

> 独立复审（review-only）。复审 HEAD 80ad4da（W16 + 协调者修复后）。
> 结论：**SIGNABLE**（本次复审范围内全部 Fixed，无新阻塞/回归）。

原样附下：

---

# Independent correctness review

**Reviewed HEAD:** `80ad4da780562c006458e7b0516d5a4b418d5584`
**Verdict: SIGNABLE for the requested M4 re-review scope.**

All requested findings are **Fixed**. I found no new blocker or regression in the surrounding fix quadrant.

| Item | Result | Implementation evidence |
|---|---|---|
| **B3 — axiom identity** | **Fixed** | `search/lean_build_graph.py:116-141`, `:258-346`, `:520-555` |
| **Conditional resume** | **Fixed** | `search/input_spec.py:661-681`, `:684-746`; `search/run_with_lean.py:160-173` |
| **B1 — source-root shadowing** | **Fixed** | `search/lean_build_graph.py:348-397`; `search/emit_word_aggregate.py:148-170`, `:176-234` |
| **M5 — policy projection/types** | **Fixed** | `search/lean_build_graph.py:509-514`; `tests/schema/validator.py:197-224`, `:698-734` |
| **N2 — whitespace** | **Fixed** | `docs/M4-reaudit5-codex.md:12`; exact diff check returned 0 |
| **New regressions** | **None found** | Targeted, schema, differential, and identity suites passed |

## 1. B3 — Fixed

The exact requested attack:

```lean
axiom «propext✝» : False
theorem bad : False := «propext✝»
```

now produces:

```text
returncode = 2
independently_audited = false
verified_axioms = ["propext✝"]
axiom_violations = ["propext✝"]
```

The audit log binds the dependency to its literal environment identity:

```text
'bad' depends on axioms: [propext✝]
AE_AXIOM propext✝	propext✝
```

Thus it is no longer folded onto core `propext`. The binding requires a bijection between printed tokens and `Lean.collectAxioms` environment identities at `search/lean_build_graph.py:321-346`; classification and rejection use those bound environment names at `:520-555`.

Controls:

- Genuine core `propext`: **rc 0**, audited, `verified_axioms=["propext"]`, no violations; F2 validator accepted.
- Genuine private `native_decide`: **rc 0**, audited, full private identity recorded, provenance `ok`; F2 validator accepted.
- Genuine public `native_decide`: **rc 0**, audited, provenance `ok`.
- Earlier W14 private/public collision: **rc 2**, with:

  ```text
  native_decide stub Foo._native.native_decide.ax_1_1
    has no verified origin (ambiguous)
  ```

Additional identity probes were also rejected:

- `propext✝✝`
- `Classical.choice✝`
- a dagger-suffixed fake native stub
- a private unapproved axiom
- a public literal-dagger declaration and genuine private declaration that print as the **same** token; this fails the exact-identity bijection rather than collapsing either declaration

I found no new identity-collapsing bypass in these paths.

## 2. Conditional resume — Fixed

Runtime results on the certified signed 2×2+C2 conditional-MAC fixture:

| Saved cofactor-search status | Runtime result |
|---|---|
| Genuine | **0**, independently audited |
| `spec_version: true` | **2**, different-specification error |
| Delete `spec`, `spec_sha256`, `spec_version` | **2**, different-specification error |
| Delete `raw_sha256` | **2**, different-specification error |
| `spec_version: 1.0` | **2**, rejected |
| Boolean `spec_sha256` / `raw_sha256` | **2**, rejected |

The genuine resume rebuilt and audited:

```text
lean_end_to_end = audited
external_terminal = screened
audit_theorem = AffinityEngine.End2EndAssuming.macAssuming
```

Its audit index also passed the semantic validator.

The exact-type guard excludes Boolean-as-integer equality at `search/input_spec.py:673-681`; the complete modern-status gate applies it at `:741-746`, and the production resume path invokes that gate at `search/run_with_lean.py:170-173`.

## 3. B1 — Fixed

I reproduced the prior arrangement with:

- original genuine modules under the first root,
- regenerated, specification-changed modules under `proof-source/rows`,
- synchronized status/manifest/index identities,
- retained original artifacts,
- an empty aggregate output directory.

`FreshWord` and `FreshRow0`–`FreshRow2` had the expected differing hashes. The aggregate emitter rejected the arrangement before rebuilding:

```text
returncode = 1
Bit0: the module Bit0.FreshWord resolves to 2 sources
[.../proof-source/Bit0/FreshWord.lean,
 .../proof-source/rows/Bit0/FreshWord.lean];
one logical module must resolve to exactly one source
```

Unique resolution is enforced at `search/lean_build_graph.py:358-372` and used in build planning at `:387-397`. The aggregate verifier checks resolved-source content at `search/emit_word_aggregate.py:148-170`, with fresh rebuilding and source-hash binding at `:176-234`.

## 4. M5 — Fixed

Using a genuine native-proof index generated at this HEAD:

| Mutation | Result |
|---|---|
| Genuine | Accepted |
| `reject_all_other=false` | Rejected: policy disagreement |
| `reject_all_other=1` | Rejected: strict type disagreement |
| `native_decide_provenance_required=1` | Rejected |
| `policy_version=true` | Rejected |
| `reject_all_other` omitted | Rejected: required field missing |

The producer records `reject_all_other: true` at `search/lean_build_graph.py:509-514`. Required projection and exact-type comparison are at `tests/schema/validator.py:197-224`; enforcement is at `:698-734`.

The coordinator’s freeze update is consistent: **27/27** hashes in `docs/M4-F2-freeze.md:60-93` match HEAD, including `search/lean_build_graph.py` at `:87`.

## 5. N2 — Fixed

The exact requested command completed with **rc 0 and no output**:

```bash
git diff --check 8cd6a8f..HEAD
```

## Regression scope

Using Lean **4.31.0**, timeout-bounded Lean calls, the isolated HEAD archive `/tmp/ae-independent-r7.pB2gJR/repo`, and a matching-source PacSat build:

- W12/W14/W16 targeted suites: **52 passed, 4 opt-in skipped**
- Schema suite: **110 passed, 3 opt-in skipped**
- Differential suite: **17 passed**
- Additional identity/receipt tests: **43 passed**
- Independent B3, resume, B1, M5, and freeze probes: passed

Artifacts include:

- `/tmp/ae-independent-r7.pB2gJR/b3-summary.json`
- `/tmp/ae-independent-r7.pB2gJR/resume-summary.json`
- `/tmp/ae-independent-r7.pB2gJR/b1/summary.json`
- `/tmp/ae-independent-r7.pB2gJR/m5-summary.json`

The original worktree remains clean and unchanged; no files were committed or pushed.

**Final recommendation: SIGNABLE at `80ad4da`.**
