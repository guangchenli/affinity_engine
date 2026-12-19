# M4 第四次复审报告（codex / gpt-6.3-astra）

> 独立复审（review-only）。复审 HEAD 58e3a50（W10/W11 合并后）。
> 结论：仍不签收；B1/B3 仍有新可执行反例；M5/M6/条件resume 部分。

原样附下（未编辑）：

---

# M4 fourth independent correctness review — `58e3a50`

**Verdict: NOT SIGNABLE.**

W10 and W11 close both previously reported B1 counterexamples and the simplest B3 counterexample. However, I independently reproduced **a new incorrect aggregate attribution and two ways to audit a handwritten proof of `False`**.

Both blocker findings remain open.

## 1. Review scope

| Item | Result |
|---|---|
| Reviewed HEAD | `58e3a50685fc32980b65878019e50019ab398650` |
| Lean | 4.31.0 |
| PacSat | Existing build reused after source comparison |
| Foundation | Rebuilt successfully from HEAD |
| F2 tests, including certified replay | 96 passed |
| Other targeted tests | 83 passed, 7 skipped |
| Separate opt-in certificate matrix test | Passed |
| Signed word positive control | 5/5 bits and aggregate audited |
| Repository modifications | None. Final working tree clean |

All experiments used isolated `/tmp` copies with timeout-bounded Lean calls. I did not commit or push anything.

## 2. Per-item verdicts

| Finding | Verdict | Evidence |
|---|---|---|
| **B1 — Aggregate identity** | **Partially** | Both previous counterexamples rejected. New incorrect layout attribution reproduced with genuine, unchanged oleans. |
| **B3 — Axiom provenance** | **Partially** | Bare stub rejected in isolation. Two handwritten proofs of `False` independently audited. |
| **M5 — F2 validation and freeze** | **Partially** | Requested hash and geometry mutations rejected. All 27 freeze hashes match. Native provenance validation remains incomplete. |
| **M6 — Matrix and baseline** | **Partially** | Budget labeling improved. Aggregate timeout forwarding, assertions, measurement identity and coverage remain incomplete. |
| **Conditional resume identity** | **Partially** | Original zero-hash mutation rejected. Contradictory embedded cofactor specification still accepted. |
| **m2 — Explicit `--fixed` + `--assume`** | **Fixed** | Original disjoint combination rejected before execution, including `--no-cert`. |
| **N2 — Whitespace** | **Partially** | Python whitespace fixed. Five CSV whitespace diagnostics remain. |

## 3. B1 — Incorrect aggregate attribution remains reproducible

**Severity: Blocker. G5 and G7 remain open.**

### Previous counterexamples

| Experiment | Independent result |
|---|---|
| Genuine signed 2×2+C2 full word | Audited |
| Internal gate changed, input count/output literals preserved, identity metadata synchronized | Rejected, rc=2 |
| Operand layout changed to `b:0=0`, arithmetic rows removed | Rejected |
| Changed layout with original arithmetic rows retained | Rejected |
| Entry `End2End.olean` content changed | Rejected |
| Dependency `FreshWord.olean` content changed by appending one byte | **Audited** |

### A. Requested raw circuit binding works

The requested circuit is freshly embedded at `search/emit_word_aggregate.py:185-206`.

The generated aggregate contains:

```lean
theorem reqSourceEq : reqSource = source :=
  aigEq_sound (by native_decide)
```

Both full-word and conjunction proofs rewrite with this equation at `search/emit_word_aggregate.py:717-734,746-751`.

`toolchain/PacSat/Aiger.lean:205-213` confirms that `aigEq` compares the complete AND network, input count, outputs and operand arrays.

My changed circuit preserved six inputs and output literals `[171,179,193,211,229]`. Its all-zero evaluation changed from 0 to 1.

The actual failure was:

```text
Tactic `native_decide` evaluated that the proposition
  aigEq reqSource source = true
is false
```

**The original B1/A counterexample is fixed.** This check still depends on the approved native evaluator trust boundary discussed under B3.

### B. Mandatory evidence works

Removing `arithmetic-rows.json` produced the expected rejection at `search/emit_word_aggregate.py:103-115`.

```text
Bit0: the saved search evidence arithmetic-rows.json is missing
```

The old fallback is gone.

### C. New counterexample — Regenerated sources with unchanged compiled dependencies

I retained the genuine audited Bit0 certificate and requested a one-bit conjunction with `b:0=0`.

I then:

1. Synchronized the requested specification in the copied status and manifest.
2. Recomputed the arithmetic reference rows using the repository's own `make_rows`.
3. Regenerated the requested specification-dependent Lean sources using the existing emitters.
4. Updated the corresponding source hashes in the copied audit index.
5. Retained **every original compiled olean and every original olean hash**.

Only four generated Lean sources differed:

- `FreshWord.lean`
- `FreshRow0.lean`
- `FreshRow1.lean`
- `FreshRow2.lean`

The aggregate returned:

```json
{
  "status": "audited",
  "theorem": "AffinityEngine.Word.End2End.conjunction",
  "returncode": 0
}
```

The aggregate index recorded `independently_audited=true`.

For the assignment corresponding to original A=B=1, C=0:

| Object | Independent evaluation |
|---|---:|
| Original circuit output | 1 |
| Newly requested fixed-layout specification | **0** |
| Lean `outputWord reqSource poLits` | **1** |
| Lean `ReqInputSpec.resultNat` | **1** |

I also directly evaluated the imported Lean operand definition.

| Definition | Value |
|---|---|
| Newly regenerated on-disk `FreshWord.w1` | `[0,8]` |
| Actually imported Lean `FreshWord.w1` | `[6,8]` |

The audit proves an equality using the old operand interpretation while the manifest identifies the new one.

The reproduced bundle passed all five applicable F2 checks: status, build manifest, per-bit audit index, aggregate manifest and aggregate audit index.

### Root cause

- `search/lean_build_graph.py:295-302` records compiled content hashes. I independently recomputed all **122 per-bit module hashes** in the genuine five-bit run. All matched.
- `search/emit_word_aggregate.py:278-295` verifies the entry olean only.
- `search/emit_word_aggregate.py:133-155` compares regenerated source bytes against editable sources and index records.
- `search/emit_word_aggregate.py:487-520` shares the imported `FreshWord` and `FreshRow` definitions between the two specifications.
- `search/emit_math_join.py:99-103` constructs the reference operands using imported `wRec` and `w1`.

There is no independently established relationship between the regenerated specification sources and the compiled definitions actually imported.

**Required closure:** independently define the requested operand semantics in Lean, and establish their equality to the imported definitions. Rebuilding the relevant dependencies from verified sources would also close the demonstrated source/olean separation. Checking additional hashes alone would not close my synchronized relabel counterexample.

## 4. B3 — Provenance introspection remains bypassable

**Severity: Blocker.**

### Independent results

| Lean case | Return code | Result |
|---|---:|---|
| Bare handwritten `Foo._native.native_decide.ax_1_1 : False` | 2 | Rejected |
| Same stub with a parent proving `False` directly | 2 | Rejected |
| Unicode handwritten axiom | 2 | Rejected |
| Genuine `by native_decide` | 0 | Audited |
| Handwritten `decide False = true` with matching parent | **0** | **Audited incorrectly** |
| Bare handwritten `False` stub with unrelated genuine suffixed parent | **0** | **Audited incorrectly** |

### Counterexample A — Handwritten matching parent and equation

The complete source was:

```lean
axiom Foo._native.native_decide.ax_1_1 :
  decide False = true

theorem Foo : False :=
  of_decide_eq_true Foo._native.native_decide.ax_1_1

theorem bad : False := Foo
```

The auditor reported:

```text
bad : False
'bad' depends on axioms: [Foo._native.native_decide.ax_1_1]
NATIVE_PROVENANCE Foo._native.native_decide.ax_1_1 ok
```

The index recorded `independently_audited=true` and no violations.

At `search/lean_build_graph.py:62-83`, introspection verifies that the parent has a proof value using the axiom and that the axiom has the expected Boolean equation shape.

Those properties can be constructed manually. The check never establishes that the trusted evaluator actually performed the evaluation.

**The documented theoretical residual is therefore an executable counterexample.**

### Counterexample B — Incorrect provenance transferred between namespaces

This case preserves the exact bare `False` axiom from the third audit.

```lean
theorem Other.Foo : 1 + 2 = 3 := by native_decide

axiom Foo._native.native_decide.ax_1_1 : False

theorem bad : False :=
  Foo._native.native_decide.ax_1_1
```

The real Lean introspection log contained:

```text
NATIVE_PROVENANCE Other.Foo._native.native_decide.ax_1_1 ok
NATIVE_PROVENANCE Foo._native.native_decide.ax_1_1 fail:parent-Foo-missing
```

Nevertheless, the audit index recorded:

```json
{
  "independently_audited": true,
  "audit_theorem_type": "bad : False",
  "axiom_violations": [],
  "native_provenance": {
    "Foo._native.native_decide.ax_1_1": "ok"
  }
}
```

The root cause is `search/lean_build_graph.py:165-176`:

```python
for scanned, verdict in report.items():
    if scanned == name or scanned.endswith('.' + name):
        return verdict
```

The first suffix match wins, including when an exact failing match exists. The outcome depends on environment enumeration order.

I tested several namespace prefixes. `Other.Foo` reproduced the incorrect acceptance on Lean 4.31.0.

**Required closure:** resolve actual Lean declaration identities unambiguously, including private-name handling. Separately, require evidence of genuine evaluator execution or independently recheck the approved native propositions. Exact-name matching alone leaves counterexample A open.

The policy explanation in `docs/M4-audit-native-decide-policy.md:73-83` also needs updating to describe the current implementation and its demonstrated limitations.

## 5. M5 — Validator and freeze

**Verdict: Partially. All specifically requested third-audit mutations are now rejected.**

### Independent mutation results

| Mutation | Result |
|---|---|
| Genuine audited index | Accepted |
| Policy SHA256 replaced with 64 zeroes | Rejected |
| Policy SHA256 replaced with another nonzero hash | Rejected |
| Standalone unsigned manifest with zero `spec_sha256` | Rejected |
| Standalone unsigned manifest with zero `raw_sha256` | Rejected |
| Simple empty required row set | Rejected |
| Radix2 empty set / row 999 | Rejected |
| Radix4 empty set / row 999 | Rejected |
| Radix8 empty set / row 999 | Rejected |
| Genuine producer receipts for all four models | Accepted |
| `native_decide_provenance_required=false` with approved policy hash | **Accepted incorrectly** |
| Empty native provenance map | **Accepted incorrectly** |
| Every native provenance verdict replaced with `fail` | **Accepted incorrectly** |

Relevant implementation:

- Identity validation: `tests/schema/validator.py:259-281,600-607`.
- Geometry validation: `tests/schema/validator.py:395-419`.
- Policy validation: `tests/schema/validator.py:188-205,648-676`.

The approved policy projection omits `native_decide_provenance_required`. An independently audited index can therefore contradict the applied native provenance requirement while retaining the correct policy file hash.

### Freeze integrity

I independently recomputed every SHA256 in `docs/M4-F2-freeze.md:50-81`.

**27/27 matched.**

The two stale entries from the third audit are resolved.

| File | Verified SHA256 prefix |
|---|---|
| `schemas/axiom-policy.json` | `95444df3994a` |
| `search/lean_build_graph.py` | `ed59060f3314` |
| `tests/schema/validator.py` | `e724e95934b1` |

The freeze record is internally consistent. Semantic acceptance remains blocked by B1, B3 and the provenance validation omission.

## 6. M6 — Certificate matrix and baseline

**Verdict: Partially.**

### Aggregate timeout forwarding — Not fixed

I requested `--lean-seconds 123` and captured the actual aggregate builder command. It included `--jobs 1 --cpus 4` and omitted `--seconds`.

- `search/run_word.py:57-64` omits the aggregate timeout argument.
- `search/run_word.py:114,148-150` defines and forwards the per-bit timeout.
- `search/lean_build_graph.py:255,291` uses the default 220-second timeout.

The aggregate still receives 220 seconds regardless of the requested 123 seconds. The word report records the requested budget.

### Regression budget labels — Improved

With genuine child artifacts, `tests/regression.py:375-414` returned:

| Artifact | `budget_source` | `budget_requested_fields` |
|---|---|---|
| Word report | `report+requested` | `["jobs"]` |
| Single-bit status | `status+requested` | `["cpus","jobs"]` |

These labels correctly disclose the missing CPU/thread fields for normal runs.

However, an entirely missing status or report still produces `status+requested` or `report+requested`. The documented plain `requested` fallback is unreachable through these branches.

Additionally, **none of the 64 checked-in summary records contains `budget_source`**, despite the statement at `docs/M4-D-baseline-report.md:227-240`.

### Skips and assertions — Partially

Both newly paired corpus tests executed and passed on this checkout.

- `tests/test_fixed_mac_certificate.py:73-106` uses checked-in examples, but accepts rc=2 and performs its positive status assertions only for rc=0. The invocation uses `--no-cert`.
- `tests/test_signed_assumed_mac.py:48-83` verifies the assumption artifact and signed specification, but also accepts rc=2 and exercises only the front end.
- `tests/test_m4_matrix.py:138-171` correctly fails an unsuccessful certified run. I enabled and independently passed this test.

The improvements remove the previous unconditional absence of suitable corpus examples. They do not establish the required per-model certificate matrix.

### Measurement SHA and coverage

`tests/baseline_summary.json:1324-1326` now accurately describes `2dcd60a` as the generation worktree HEAD. That is a useful clarification. There is still no measurement of the reviewed revision.

My independent catalog and summary enumeration yielded:

| Metric | Count |
|---|---:|
| Catalog denominator | 339 |
| Summary records | 64 |
| Measured records | 49 |
| History-only records | 15 |
| Audited | 35 |
| Solver-only | 10 |
| No proof | 3 |
| Timeout | 1 |
| L3-marked cases | 68 |
| L3 cases absent from summary | 20 |

These agree with `tests/baseline_summary.json:1373-1409`.

The certificate artifact index, full catalog search evidence, same-budget legacy comparison and dedicated enhanced-literal fault injection remain outstanding under `docs/M4-plan.md:236,242,250-254,281-283`.

## 7. Conditional resume identity

**Verdict: Partially.**

I generated a genuine certified signed 2×2+C2 conditional MAC with `a:0=0`, then resumed it with independent mutations.

| Saved cofactor search status | Return code |
|---|---:|
| Genuine status | 0, audited |
| All three hashes zeroed | 2 |
| Only `sha256` zeroed | 2 |
| Only `raw_sha256` zeroed | 2 |
| Only `spec_sha256` zeroed | 2 |
| Embedded `spec.b.signed` changed to false, original hash retained | **0, audited** |
| Contradictory embedded specification with `spec_sha256` and `spec_version` removed | **0, audited** |

The original zero-hash counterexample is fixed at `search/run_with_lean.py:149-169`.

The remaining issue is `search/input_spec.py:641-674`. `identity_matches()` compares the recorded identity fields to the requested specification without recomputing the embedded specification. Removing both specification identity fields also selects the legacy fallback.

Both successful mutated runs audited `AffinityEngine.End2EndAssuming.macAssuming`.

The underlying arithmetic evidence remained genuine in these experiments. This establishes acceptance of inconsistent conditional evidence, without demonstrating a false conditional arithmetic theorem.

## 8. Deferred combinations and whitespace

### Explicit `--fixed` + `--assume` — Fixed

The original command combining:

```text
--fixed a:0=0 --assume b:0=0 --model simple --no-cert
```

now returns rc=2. The certified variant also returns rc=2. Neither creates an output directory.

The check at `search/run_with_lean.py:336-341` precedes tool resolution.

One boundary remains worth documenting. Supplying the equivalent fixed layout through `--input-spec`, together with `--assume b:0=0 --no-cert`, still completed the cofactor search with rc=0. The explicit flag combination is fixed. A broader prohibition on sparse conditional search would require checking the resolved operand layout at `search/run_with_lean.py:133-136,452-454`.

### N2 — Partially

```text
git diff --check d4cb4cc..HEAD      → rc=0
git diff --check 8cd6a8f..HEAD      → rc=2
```

Five diagnostics remain at `examples/signed_mac/manifest.csv:1-5`.

I confirmed that all five lines use CRLF. `scripts/make_signed_mac_examples.py:61-64` still uses the default CSV line terminator.

The earlier trailing whitespace in `search/emit_cofactor_transfer.py:314` is fixed.

## 9. Final gate assessment

| Gate | Assessment | Reason |
|---|---|---|
| G0 Compatibility | Retain previous positive evidence | No new compatibility regression established |
| G1 Reference mathematics | Retain previous positive evidence | No new arithmetic discrepancy established |
| G2 Signed MAC | **Not accepted** | B3 |
| G3 Fixed/sparse | **Not accepted** | Incomplete certificate matrix and B3 |
| G4 Conditional | **Not accepted** | B3 and inconsistent resume evidence |
| G5 Whole-word | **Not accepted** | New B1 counterexample |
| G6 Integration | **Not accepted** | Same-budget regression evidence incomplete |
| G7 F2 | **Not accepted** | B1, B3 and missing provenance validation |
| G8 Python baseline | **Not accepted** | Aggregate budget, revision and coverage deficiencies |

I retained the third review's positive conclusions for unrelated arithmetic and legacy-byte fixes. I did not repeat the entire 339-case catalog, PO31/PO63 proofs or exhaustive arithmetic enumeration.

## 10. Sign-off recommendation

**Do not sign M4 or re-freeze F2 for the M5 handoff at `58e3a50`.**

The highest-priority remaining work is:

1. **B1:** Bind requested operand semantics independently of imported proof definitions.
2. **B3:** Eliminate ambiguous suffix matching and establish genuine native evaluator provenance.
3. **M5:** Enforce the complete applied policy and native provenance evidence.
4. **Conditional resume:** Recompute embedded specification identity and prevent unintended legacy downgrade.
5. **M6:** Forward aggregate timeouts and regenerate the required evidence at the actual measurement revision.

The raw circuit binding, mandatory evidence checks, geometry validation, standalone zero-hash checks and freeze hash refresh should be retained.

The decisive finding is that **both blocker classes still have independently executable counterexamples at the exact requested HEAD**.
