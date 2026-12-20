# M4 第九次复审报告（codex 失败→kimi-k3.1-pro）

> 独立复审。复审 HEAD e32e2cb（W17/W18 合并后）。
> 结论：**NOT SIGNABLE**；B1/B3/算术/legacy 全 Fixed；剩 3 个 F2/身份绑定缺陷。

原样附下：

---

# Independent M4 correctness review

**Reviewed HEAD:** `e32e2cb8efa1390b5726a3eb696e20068fe496aa`
**Verdict: NOT SIGNABLE**

B1 and B3 are fixed, and all requested reaudit8 mutations are rejected. However, I reproduced **two residual F2 attribution defects** and **one conditional-resume identity bypass**. These are code-level defects, not environment problems.

## Summary

| Item | Assessment | Evidence |
|---|---|---|
| **B1 — namespace shadowing / aggregate attribution** | **Fixed** | Root qualification and namespace guard at `search/emit_word_aggregate.py:38-112`, `:930-964` |
| **B3 — parser ambiguity / axiom identity** | **Fixed** | Structured axiom channel at `search/lean_build_graph.py:126-166`, `:373-433`, authoritative use at `:583-647` |
| **Conditional resume** | **Partially fixed** | Requested mutations rejected, but explicit `"c": null` bypasses canonical embedded-spec identity at `search/input_spec.py:719-720` |
| **F2 / M5** | **Partially fixed; new regression** | All reaudit8 mutations fixed and freeze 27/27, but conflicting theorem fields and unbound scenario-B assumptions remain |
| **Signed MAC / whole-word / fixed-sparse arithmetic** | **Fixed** | Exhaustive model checks and certified representative cases passed |
| **Legacy unsigned byte compatibility** | **Fixed** | All compared Lean sources byte-identical to M3 |

---

## 1. New F2 regression: conflicting theorem fields defeat index binding

**Location:** `tests/schema/validator.py:696-707`
**Contributing schema behavior:** `schemas/build-manifest.schema.json:22-27`

The validator selects `aggregate_theorem` whenever that field is present, even in a build manifest whose authoritative field is `audit_theorem`. Build manifests permit additional properties, so an attacker can add a conflicting field.

Starting with the genuine certified conditional manifest/index for `macAssuming`, I used:

```python
manifest["audit_theorem"] =
    "AffinityEngine.End2EndAssuming.resultBridge"
manifest["aggregate_theorem"] =
    "AffinityEngine.End2EndAssuming.macAssuming"
```

`resultBridge` and `macAssuming` are both real, distinct declarations in the generated module at:

- `/tmp/ae-r9.zZA9atjy/resume2/run/proof-source/End2EndAssuming.lean:104`
- `/tmp/ae-r9.zZA9atjy/resume2/run/proof-source/End2EndAssuming.lean:110`

Results:

```text
validate_document("build-manifest", mutated_manifest)                 -> accepted
validate_document("audit-index", genuine_macAssuming_index,
                  manifest=mutated_manifest)                          -> accepted
```

Thus a manifest requesting `resultBridge` can be paired with an index that audited `macAssuming`.

**Reproduction:** `/tmp/ae-r9.zZA9atjy/residual_probe.py`
**Recorded evidence:** `/tmp/ae-r9.zZA9atjy/residual/summary.json:2-5`
**Mutated artifact:** `/tmp/ae-r9.zZA9atjy/residual/confused-build-manifest.json`

The binding should be manifest-kind-aware, or documents carrying conflicting theorem fields must be rejected.

## 2. Scenario-B assumption is not bound to the outer status identity

**Location:** `tests/schema/validator.py:338-388`

W18 correctly derives `cofactor.spec` from `assumption.base`, but it never binds:

- `assumption.base` to the outer status `spec`;
- `assumption.raw_sha256` to the outer/raw AIG identity;
- `assumption.cofactor_sha256` to the outer cofactor identity.

From a genuine status whose outer specification selects result bit 4, I changed only:

```python
status["assumption"]["base"]["result_bit"] = 3
status["cofactor"]["spec"]["result_bit"] = 3
```

I then recomputed the local cofactor-spec and assumption hashes. The outer specification and its identity remained unchanged. The validator **accepted** the status.

Two further accepted mutations:

```text
assumption.raw_sha256 = 0…0, outer raw identity genuine       -> accepted
assumption.cofactor_sha256 = 0…0, outer cofactor genuine      -> accepted
```

In each case I recomputed only `assumption_sha256`.

**Recorded evidence:** `/tmp/ae-r9.zZA9atjy/residual/summary.json:6-9`
**Example mutated status:** `/tmp/ae-r9.zZA9atjy/residual/wrong-assumption-bit-status.json`

This permits conditional evidence for one specification or circuit identity to be attached to a different outer status. The three assumption-to-outer bindings need to be enforced explicitly.

## 3. Conditional resume still accepts noncanonical `"c": null`

**Locations:**

- `search/input_spec.py:719-720`
- `search/input_spec.py:769-784`
- normalization in `InputSpec.from_obj` at `search/input_spec.py:188-193`
- production gate at `search/run_with_lean.py:160-173`

For a no-addend specification, adding an explicit null addend:

```python
record["spec"]["c"] = None
```

produces:

```text
identity_matches(...)         = True
status_identity_matches(...)  = True
raw embedded hash != recorded spec_sha256
```

The schema does not permit null for `c` (`schemas/input-spec.schema.json:17`), but `_embedded_spec_types_ok` treats null exactly like an absent field and `InputSpec.from_obj` normalizes it away.

I also confirmed this through the **production resume path**, not just the helper:

```text
returncode          = 0
lean_end_to_end     = audited
audit_theorem       = AffinityEngine.End2EndAssuming.multAssuming
raw embedded hash   = aa0e0911…
recorded hash       = cc14f16e…
```

**Evidence:**

- `/tmp/ae-r9.zZA9atjy/residual/summary.json:10-16`
- `/tmp/ae-r9.zZA9atjy/residual/c-null-production-resume.json`

This is an identity/canonicalization defect, not by itself a false arithmetic proof. Nevertheless, it leaves conditional resume only partially fixed.

---

## Requested controls that now pass

### B1 — Fixed

Using the reaudit8 gate mutation and synchronized raw hashes:

| Probe | Result |
|---|---|
| Genuine signed full `wordMac` | **rc 0, independently audited** |
| Changed circuit without shadow | **rc 2**, `aigEq reqSource source = true` is false |
| Changed circuit plus original `AffinityEngine.Word.End2End.ReqSource.source` shadow | **rc 2**, `AE_AGGREGATE_NAMESPACE_SHADOW` |
| Changed circuit plus new shadow in opened `AffinityEngine.FreeCutTruth` namespace | **rc 2**, root-qualified request still fails `aigEq` |

Evidence:

- `/tmp/ae-r9.zZA9atjy/b1/summary.json`
- `/tmp/ae-r9.zZA9atjy/b1/changed_exact_shadow-agg/audit-logs/Word.End2End.log:623`
- `/tmp/ae-r9.zZA9atjy/b1/changed_open_namespace_shadow-agg/audit-logs/Word.End2End.log:1-3`
- Genuine index: `/tmp/ae-r9.zZA9atjy/b1/runs/aggregate-logs/index.json:20-39`

### B3 — Fixed

| Probe | Result |
|---|---|
| `«extra trust»` plus report-like theorem type | **rc 2**, violation records `«extra trust»` |
| Fabricated `[propext]` variant | **rc 2** |
| Literal `«propext✝»` | **rc 2** |
| Injected early `AE_AXIOM_END 0` | Rejected as incomplete |
| Theorem-type `NATIVE_PROVENANCE … ok` spoof | Rejected as conflicting/ambiguous |
| Genuine core `propext` | **rc 0**, F2 accepted |
| Genuine public `native_decide` | **rc 0**, F2 accepted |
| Genuine private `native_decide` | **rc 0**, full private identity/provenance accepted |

Evidence: `/tmp/ae-r9.zZA9atjy/b3/summary.json`.

### Requested conditional-resume mutations — Fixed

A genuine certified signed `macAssuming` run and genuine resume both returned rc 0 and passed F2. Each requested mutation returned **rc 2, “different specification”**:

- embedded `spec_version=true`;
- embedded `spec_version=1.9`;
- embedded `a.signed="false"`;
- outer `spec_version=true`;
- deletion of `spec` plus identity fields;
- deletion of identity fields with embedded `spec`;
- deletion of `raw_sha256`.

Evidence: `/tmp/ae-r9.zZA9atjy/resume2/summary.json`.

### Reaudit8 F2 mutations and freeze — Fixed for the requested cases

The following were all rejected against genuine HEAD-produced artifacts:

- aggregate theorem mismatch;
- leading-whitespace native name with empty provenance;
- padded native provenance key;
- `contract_version=true`;
- cofactor `spec_version=true`;
- free-input cofactor substitution with recomputed local hash;
- status and per-bit `output_index=99`;
- row `sign=999999`;
- per-bit deletion of `raw_sha256`, `spec_sha256`, or `spec_version`.

Additional newline-padded native names and `contract_version=1.0` were also rejected.

**Freeze:** **27/27 hashes match.**
Evidence: `/tmp/ae-r9.zZA9atjy/f2/summary.json`.

### Arithmetic and compatibility — Fixed

- Six shipped signed full-word netlists: **2,320 assignments passed**.
- Additional fixed/sparse, mixed-signedness, narrow/wide cases: **1,920 model/order cases, 122,880 assignments passed**.
- Certified both-signed wide MAC: passed.
- Certified signed sparse MAC: passed.
- All four certified C-bit conditional variants: passed.
- Certified compact radix-8 fixed MAC: passed.
- Full seven-bit signed fixed/sparse `wordMac`: **7/7 bits and aggregate audited**.
- Legacy unsigned whole-word aggregate: passed.
- Legacy unsigned Lean regeneration versus M3 `f786547`:
  - automatic PO0: **10/10 files identical**;
  - automatic PO5: **29/29 identical**;
  - simple PO0: **13/13 identical**;
  - empty-prefix conditional top: identical SHA-256.

Evidence: `/tmp/ae-r9.zZA9atjy/legacy/summary.json` and `/tmp/ae-r9.zZA9atjy/word-fixed/runs/word-report.json`.

## Validation and environment

With Lean 4.31.0 and CaDiCaL 2.1.3, using timeout-bounded calls in the isolated HEAD archive:

- Main suite: **531 tests OK, 40 opt-in skipped**.
- `AE_F2_REPLAY=1` schema suite: **122 tests OK**.
- Differential suite: **17 tests OK**.
- Four additional certified arithmetic tests: **4 OK**.
- `git diff --check 8cd6a8f..HEAD`: clean.

The checkout initially lacked `PacSat.olean`; I built PacSat successfully in `/tmp` (**1561 jobs**) and built the foundation there. Five initial conditional failures were traced to test invocation with relative `LEAN=lean`, producing a nonexistent `/tmp/.../repo/lean` command. Supplying `LEAN=/usr/bin/lean` made all five pass. These setup issues are **not** counted against sign-off.

The original checkout remains clean and unchanged. No files were modified, committed, or pushed.

## Final verdict

**NOT SIGNABLE at `e32e2cb`.**

B1, B3, arithmetic, legacy compatibility, and every specifically requested reaudit8 control pass. Sign-off is blocked by the two reproducible **F2 attribution defects** above; the conditional-resume `"c": null` acceptance should also be closed before declaring strict embedded-spec identity complete.
