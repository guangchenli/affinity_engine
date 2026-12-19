# M4 第五次复审报告（codex / gpt-6.3-astra）

> 独立复审。复审 HEAD c79a492（W12/W13 合并后）。
> 结论：仍不签收；B1/B3 仍有新反例；M5/条件resume 部分；N2 已修。

原样附下：

---

# M4 fifth independent correctness review

**Reviewed HEAD:** `c79a49231d560a47a00472edd969e2273b02638d`  
**Verdict: NOT SIGNABLE.**

W12/W13 reject the fourth-audit counterexamples. However, I independently reproduced **a new incorrect aggregate attribution and an independently audited proof of `False`** at this HEAD.

## 1. Per-item verdicts

| Finding | Verdict | Evidence |
|---|---|---|
| **B1 — Aggregate attribution** | **Partially** | Original source/olean separation rejected. Source-root shadowing produces a newly audited incorrect attribution. |
| **B3 — Axiom provenance** | **Partially** | Both fourth-audit cases rejected. Private/public name collision still audits `False`. |
| **M5 — Provenance policy** | **Partially** | All requested provenance mutations rejected. Collision index accepted. Policy projection and type checking remain incomplete. |
| **Conditional resume identity** | **Partially** | Contradictory embedded specifications rejected. Two incomplete modern status records still resume successfully. |
| **M6 — Matrix and baseline** | **Partially** | Aggregate timeout forwarding and missing-artifact budget labels fixed. Required coverage and measurement evidence remain incomplete. |
| **N2 — Whitespace** | **Fixed** | Both diff checks pass. Regenerated manifest is byte-identical and LF-only. |

### Verification scope

| Check | Result |
|---|---|
| Lean | 4.31.0 |
| F2 suite including certified replay | 104 passed |
| Other targeted tests | 50 passed, 5 skipped |
| Opt-in representative certificate matrix | Passed |
| Genuine signed 2×2+C2 word | 5/5 bits and aggregate audited |
| Freeze hashes | 27/27 matched |
| Repository modifications | None |

I verified that all 483 tracked files matched the isolated HEAD copy used for testing. Lean calls were timeout-bounded. The skipped aggregate tests include cases exercised separately through the independent experiments below.

## 2. B3 — Private-name collision confirmed

**Severity: Blocker.**

The collision is independently reproducible using ordinary Lean declarations.

`Child.lean`

```lean
private theorem Foo : 1 + 2 = 3 := by native_decide
theorem good : 1 + 2 = 3 := Foo
```

`Trust.lean`

```lean
import Child

axiom Foo._native.native_decide.ax_1_1 : False

theorem bad : False :=
  (fun _ : 1+2=3 => Foo._native.native_decide.ax_1_1) good
```

### Actual audit result

```text
bad : False
'bad' depends on axioms: [Foo._native.native_decide.ax_1_1,
 Foo._native.native_decide.ax_1_1✝]
NATIVE_PROVENANCE Foo._native.native_decide.ax_1_1 fail:parent-Foo-missing
NATIVE_PROVENANCE Foo._native.native_decide.ax_1_1 ok
```

The builder returned **rc=0** and recorded:

```json
{
  "independently_audited": true,
  "audit_theorem_type": "bad : False",
  "verified_axioms": ["Foo._native.native_decide.ax_1_1"],
  "axiom_violations": []
}
```

The recorded native provenance was `ok`. The F2 semantic validator accepted this index.

### Independent declaration inspection

I queried `Lean.collectAxioms` directly and printed the actual environment names and types.

| Actual Lean declaration | Type |
|---|---|
| `Foo._native.native_decide.ax_1_1` | `False` |
| `_private.Child.0.Foo._native.native_decide.ax_1_1` | `decide (1 + 2 = 3) = true` |

They are distinct declarations. Both map to the same `privateToUserName`.

### Controls

| Experiment | Result |
|---|---|
| Genuine native proof | Audited |
| Fourth-audit fabricated `decide False = true` | Rejected |
| Fourth-audit unrelated `Other.Foo` | Rejected |
| Public `False` axiom alone, with `Child` imported | Rejected |
| Both dependencies present | **Audited incorrectly** |
| Four additional proof expressions retaining both dependencies | **Audited incorrectly** |

### Root cause

In [search/lean_build_graph.py](search/lean_build_graph.py#L99):

- Lines 99–104 discard the private identity using `privateToUserName`.
- Lines 174–176 construct a dictionary whose last verdict overwrites earlier verdicts.
- Lines 227–232 strip `✝` and construct a `frozenset`, collapsing the two dependencies.
- Lines 189–191 return the surviving exact match before any ambiguity check.

I also reversed the two provenance lines through the actual parser. The resulting verdict changed from `ok` to `fail:parent-Foo-missing`.

**Required closure:** preserve full Lean declaration identities throughout collection, classification and recording. Require every actual dependency to pass independently. Reject ambiguous or conflicting records before converting them to dictionaries or sets.

The W12 documentation's claim that `privateToUserName` resolves exact declaration identity is disproved.

[Actual audit log](</tmp/ae-r5-check.lZtw9lBH/both/logs/AuditGenerated.log>) · [Accepted index](</tmp/ae-r5-check.lZtw9lBH/both/logs/index.json>)

## 3. B1 — Rebuilding still permits incorrect attribution

**Severity: Blocker.**

### Fourth-audit counterexample

The original synchronized relabel with unchanged oleans is now rejected during recompilation. Lean reports:

```text
Tactic `native_decide` evaluated that the proposition
  canonicalModulo (2 ^ 1) (wpLinear FreshRawInput.start)
    = canonicalModulo (2 ^ 1) full
is false
```

This is a genuine improvement.

### New counterexample — Source-root shadowing

I retained the fourth-audit one-bit conjunction request with `b:0=0`, regenerated its specification-dependent sources and synchronized the corresponding identity records.

The genuine manifest already contains these ordered roots:

```text
proof-source/
proof-source/rows/
```

I placed the four original, genuine modules in the first root under `Bit0/`, leaving the regenerated modules in the second root under `Bit0/`.

- `FreshWord.lean`
- `FreshRow0.lean`
- `FreshRow1.lean`
- `FreshRow2.lean`

No additional changes to the manifest root ordering were necessary.

I repeated the experiment with an empty aggregate output directory to exclude stale aggregate artifacts.

**Both runs returned:**

```json
{
  "status": "audited",
  "theorem": "AffinityEngine.Word.End2End.conjunction",
  "claim": "conjunction",
  "returncode": 0
}
```

### Direct evidence of the mismatch

| Module | Verified source SHA256 prefix | Rebuilt source SHA256 prefix |
|---|---|---|
| FreshWord | `63b62fb7eb193d1` | `729488422e97fe0` |
| FreshRow0 | `796e854deb880c5` | `0b5c1422a7a8776` |
| FreshRow1 | `d09ce22caefe7ec` | `4730ddacc87d0fc` |
| FreshRow2 | `1e76146c17bd8a8` | `13591906643050d` |

The rebuild index itself establishes that the builder compiled different sources from those the verifier checked.

For physical inputs `[1,0,1,0,0,0]`:

| Object | Value |
|---|---:|
| Requested fixed-layout result bit | **0** |
| Actual AIG output | **1** |
| Verified `FreshWord.w1` source | `[0,8]` |
| Imported Lean `FreshWord.w1` | `[6,8]` |
| Lean `outputWord reqSource poLits` | 1 |
| Lean `ReqInputSpec.resultNat` | 1 |

Exhaustive independent evaluation found **16 mismatches among all 64 physical input assignments**.

All six applicable F2 checks passed, including the original per-bit index, the rebuilt per-bit index and the aggregate index.

### Root cause

- [emit_word_aggregate.py:139–155](search/emit_word_aggregate.py#L139) verifies modules at a fixed `proof-source/rows` location.
- [emit_word_aggregate.py:178–196](search/emit_word_aggregate.py#L178) recompiles using manifest roots and checks the resulting audit Boolean.
- [lean_build_graph.py:238–242](search/lean_build_graph.py#L238) resolves the first existing source in root order.
- [emit_word_aggregate.py:526–556](search/emit_word_aggregate.py#L526) still shares imported operand definitions between the reference specifications.

The verified source and the resolved compilation source can differ.

**Required closure:** reject duplicate module resolution, bind the actual build plan to the verified source paths and hashes, and compare rebuilt artifact source hashes against the regenerated expectations. Independently encoding the requested operand semantics in Lean would provide stronger protection.

[Rebuilt index](</tmp/ae-r5-check.lZtw9lBH/clean/aggregate/rebuild-logs/Bit0/index.json>) · [Aggregate index](</tmp/ae-r5-check.lZtw9lBH/clean/aggregate-logs/index.json>)

## 4. M5 — Provenance policy and freeze

**Verdict: Partially.**

I mutated a genuine audited Bit0 index containing 31 native provenance entries.

| Mutation | Result |
|---|---|
| Genuine index | Accepted |
| Provenance requirement `false` | Rejected |
| Provenance requirement omitted | Rejected |
| Empty provenance map | Rejected |
| Missing provenance map | Rejected |
| Every verdict `fail` | Rejected |
| Extra unrelated provenance entry | Rejected |
| Zero or incorrect nonzero policy hash | Rejected |
| `reject_all_other=false` | **Accepted** |
| `native_decide_provenance_required=1` | **Accepted** |
| `policy_version=true` | **Accepted** |
| Genuine B3 collision index | **Accepted** |

The fourth-audit mutation requirements are fixed at [validator.py:675–703](tests/schema/validator.py#L675).

Remaining limitations include the omission of `reject_all_other` from the policy projection and Python's Boolean/integer equality during field comparison. These are record-validation deficiencies. The B3 collision is the demonstrated soundness failure.

**Freeze integrity is fixed.** All 27 recorded SHA256 values match HEAD.

## 5. Conditional resume identity

**Verdict: Partially.**

I resumed a genuine certified signed 2×2+C2 conditional MAC with `a:0=0`.

| Saved cofactor search status | Return code |
|---|---:|
| Genuine | 0, audited |
| `sha256` zeroed | 2 |
| `raw_sha256` zeroed | 2 |
| `spec_sha256` zeroed | 2 |
| Embedded `b.signed` flipped | 2 |
| Signedness flipped and both spec identity fields removed | 2 |
| Only `spec_sha256` removed | 2 |
| `spec`, `spec_sha256`, `spec_version` removed together | **0, audited** |
| Only `raw_sha256` removed | **0, audited** |

Both newly accepted incomplete records were independently rejected by `validate_status()` as incomplete proof identities.

The issue is in [input_spec.py:654–680](search/input_spec.py#L654). The raw identity can fall back to `sha256`, and removing all specification fields selects the legacy branch.

[contract-v1.json:94–98](schemas/contract-v1.json#L94) requires the complete identity triple for status records. Its legacy receipt profile applies to carry indexes and receipts.

Conditional resume should enforce that complete status identity before applying generic compatibility logic.

These experiments establish inconsistent evidence acceptance. They do not establish a false conditional arithmetic theorem.

## 6. M6 — Certificate matrix and baseline

**Verdict: Partially.**

### Fixed

- [run_word.py:53–67](search/run_word.py#L53) forwards the requested Lean timeout to the emitter and aggregate builder.
- [emit_word_aggregate.py:181–185](search/emit_word_aggregate.py#L181) forwards it to the per-bit rebuild.
- The timeout-forwarding regression passed with 123 seconds.
- Missing child reports and statuses now produce `budget_source=requested`.
- The representative opt-in certificate matrix test passed.

### Remaining evidence gaps

My independent enumeration reproduced the historical counts.

| Metric | Count |
|---|---:|
| Catalog | 339 |
| Summary records | 64 |
| Measured records | 49 |
| History-only records | 15 |
| Audited | 35 |
| L3-marked cases | 68 |
| L3 cases absent from summary | 20 |
| Summary records containing `budget_source` | 0 |

The summary still identifies `2dcd60a` as its generation-worktree revision. W13 accurately documents the historical snapshot, but there is no corresponding measurement of the reviewed HEAD.

The fixed-MAC and signed-assumed front-end tests still use `--no-cert` and accept rc=2. Required per-model certificate coverage, same-budget legacy comparison, full catalog measurement and the dedicated enhanced-literal negative control remain outstanding under [M4-plan.md](docs/M4-plan.md#L236).

## 7. N2 — Whitespace fixed

Both checks returned rc=0.

```text
git diff --check 8cd6a8f..HEAD
git diff --check a1efc7d..HEAD
```

The checked-in manifest contains five LF characters and zero CR characters. Regeneration with the HEAD generator produced byte-identical CSV content.

## 8. Sign-off recommendation

**Do not sign M4 or re-freeze F2 for the M5 handoff at `c79a492`.**

Priority order:

1. **B3** — Preserve actual Lean declaration identities and reject conflicting provenance.
2. **B1** — Bind verified sources to the modules actually resolved and compiled.
3. **Conditional resume** — Require complete modern status identity.
4. **M5** — Enforce strict policy field types and complete provenance representation.
5. **M6** — Complete the required certificate and baseline evidence on the measured revision.

The decisive result is that **both blocker classes still have executable counterexamples**, even though the fourth-audit reproductions are now rejected.

The repository remains clean. No files were modified, committed or pushed in the reviewed worktree.
