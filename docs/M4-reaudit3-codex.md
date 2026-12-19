# M4 第三次复审报告（codex / gpt-6.3-astra）

> 独立复审（review-only）。复审 HEAD d4cb4cc（W7/W8/W9 合并后）。
> 结论：**仍不签收**；10 Fixed / 7 Partially / 0 Not fixed；**B1、B3 两个 Blocker 仍有可复现反例**。

原样附下（未编辑）：

---

# M4 independent correctness review — `d4cb4cc`

**Verdict: Do not sign off M4 yet.** Two blockers remain reproducible. B1 permits an audited aggregate to be attributed to an incorrect circuit or specification. B3 permits a handwritten axiom proving `False` to pass the independent audit.

The arithmetic and certificate-generation fixes have substantially improved. All six previously failing arithmetic certificate cases passed my independent reruns.

## 1. Review scope

| Item | Result |
|---|---|
| Reviewed HEAD | `d4cb4ccac90398a3478895d8cfcc21767f942a35` |
| Original audit | `290afd7` |
| Previous re-audit | `4532c2e` |
| Lean | 4.31.0 |
| Foundation | Rebuilt successfully from HEAD |
| Targeted unit tests | 117 executed, 108 passed, 9 skipped, 0 failures |
| Independent positive certificate runs | 12/12 successful |
| Repository changes | None. Final working tree clean |

I used isolated `/tmp` copies of HEAD and `8cd6a8f`, with an existing PacSat build whose source I verified matched the repository. No repository files were modified, committed, or pushed.

## 2. Per-item verdicts

The following covers all 14 numbered original findings, both re-audit regressions, and the additional radix8 finding.

| Finding | Verdict | Current evidence |
|---|---|---|
| **B1** Aggregate identity binding | **Partially** | `search/emit_word_aggregate.py:89-106,163-241,432-445,683-701`. Original signed-C relabel rejected. Two other incorrect identity bindings independently reproduced. |
| **B2** Signedness flags and legacy resume | **Fixed** | `search/run_with_lean.py:54-94,344-368,395-405,500-506`. Explicit-spec, modern resume and simulated legacy resume conflicts all returned rc=2 before rebuilding. |
| **B3** Executable axiom whitelist | **Partially** | `search/lean_build_graph.py:44-93,100-126,265-281`. Unicode, primed names and the previous stub example rejected. A handwritten matching native stub still proves `False` with rc=0. |
| **M1** Missing intermediate correction rows | **Fixed** | `search/prepare_lean.py:23-40,119-124`, `search/emit_frontier_bound.py:75-85`. Both simple and radix4 counterexamples audited successfully. |
| **M2** Unsigned sparse recoder | **Fixed** | `search/emit_word_aggregate.py:338-354`. Unsigned branch uses `hd k`. Independently audited all four bits and the full aggregate. |
| **M3** Unsigned sparse aggregate without C | **Fixed** | `search/emit_word_aggregate.py:270-292,495-505,646-661`, `search/emit_terminal_bound.py:110-123`. All five bits, including the repeated-zero highest carry, and the full aggregate audited. |
| **M4** AST size cap | **Fixed** | `search/emit_edge_bound.py:188-226`, `lean-foundation/AffineCertificate.lean:338-346`. Both original counterexamples audited. Verified generated radix2 proofs use `dagTraceSound`. |
| **M5** F2 semantic validation and freeze | **Partially** | `tests/schema/validator.py:257-286,333-367,470-517,520-603`. Several important mutations now rejected. Policy identity, geometry and freeze integrity remain incomplete. |
| **M6** Certificate matrix and baseline | **Partially** | `tests/regression.py:351-394`, `tests/baseline_summary.json:1372-1408`, `search/run_word.py:57-64`. Reproduction commands improved. Coverage, artifact retention and budget recording remain incomplete. |
| **m1** Legacy unsigned conditional bytes | **Fixed** | `search/emit_cofactor_transfer.py:489-535,546-553`. Independently compared the empty-prefix unsigned conditional emitter with M3. Identical bytes. |
| **m2** Parse-time rejection of deferred cases | **Partially** | `search/run_with_lean.py:316-329`, `search/emit_word_aggregate.py:53-69,594-601`. Missing model metadata now rejected. Original disjoint fixed/assume counterexample still returns rc=0. Cross-model rejection remains late. |
| **m3** Mixed-signedness swap coverage | **Fixed** | `tests/test_conditional_end_to_end.py:421-443`. Both A-only and B-only signed cases are now present. Independently audited both with `swap_operands=true`. |
| **N1** Obsolete signed guard | **Partially** | `search/run_with_lean.py:30-47`. Docstring now explains the permissive behavior, but the guard remains an unconditional no-op. |
| **N2** Schema count and whitespace | **Partially** | `docs/M4-final-result.md:86` correctly states 16 schemas. `git diff --check 8cd6a8f..HEAD` still reports six whitespace errors. |
| **R1** Legacy unsigned RawTerminal bytes | **Fixed** | `search/emit_terminal_bound.py:103-126`. Same-path M3 comparisons produced zero differences across 13 PO0 and 29 PO5 Lean files. |
| **R2** Legal low-bit sparse rows rejected | **Fixed** | `tests/schema/validator.py:333-367`, `schemas/row-aliases.schema.json:10-14`. Both real one-row Bit0 receipts accepted against their two-row and five-row complete geometries. |
| **Additional radix8 fixed compact MAC** | **Fixed** | `search/column_peel.py:24-48,94`, `search/run_raw_frontier.py:67-81`. Shared token construction resolves the alias mismatch. Exact counterexample independently audited. |

**Total: 10 Fixed / 7 Partially / 0 Not fixed** among these 17 tracked findings. Two partial findings retain blocker severity.

## 3. Remaining blockers

### B1 — Incorrect aggregate attribution remains possible

**Severity: Blocker. G5 and G7 remain open.**

The changes correctly reject the previous synchronized signed-C substitution. I reproduced that test against a freshly audited five-bit `word-s-2x2-c2-full` run.

The emitter rejected it with:

```text
Bit0: the audited InputSpec source was built for a different
specification than the requested word spec
```

The stale-index issue is also corrected at `search/run_word.py:64-70`, which now requires a successful current builder return code.

However, two other incorrect bindings still succeed.

#### Counterexample A — Different raw AIG, complete word audited

I used the five freshly audited per-bit certificates and changed one internal gate in a temporary copy of the requested AIG, preserving its input count and output literal numbers.

I updated the raw identity fields in the copied per-bit statuses and manifests, retaining the original proof sources, search evidence, oleans and audit indices.

| Evidence | Result |
|---|---|
| Original AIG SHA256 prefix | `4146c8a0bc3b` |
| Changed AIG SHA256 prefix | `f36e2dfc80b6` |
| WordSpec SHA256 prefix | `0931ac381d53`, unchanged |
| Aggregate theorem | `AffinityEngine.Word.End2End.wordMac` |
| Aggregate return code | **0** |
| `independently_audited` | **true** |
| `blocked` | `{}` |

Independent evaluation at all-zero inputs:

| Evaluated object | Result |
|---|---:|
| Changed requested AIG | **1** |
| Requested InputSpec oracle | **0** |
| Imported Lean `outputWord` | **0** |
| Lean `ReqInputSpec.resultNat` | **0** |

The aggregate therefore receives an audited manifest identifying a circuit that violates the specification.

**Root cause**

- `search/emit_word_aggregate.py:186-208` compares the requested raw hash against editable status and manifest fields.
- `search/emit_word_aggregate.py:102-133` regenerates selected specification modules using the saved augmented graph.
- `search/emit_word_aggregate.py:235-240` checks entry source identity and olean existence.
- `search/emit_word_aggregate.py:683-684` defines the aggregate source using the previously imported `WeightedChain.source`.
- `search/lean_build_graph.py:217-218` records source hashes without recording compiled olean hashes.

The requested raw circuit's actual gate definitions are never established as equal to the imported circuit.

#### Counterexample B — Different operand layout, partial aggregate audited

I retained the original signed MAC circuit and its audited Bit0 proof, changed the requested layout to fix `b:0=0`, synchronized the specification metadata, and removed the copied `arithmetic-rows.json`.

The resulting one-bit conjunction received:

```json
{
  "status": "audited",
  "theorem": "AffinityEngine.Word.End2End.conjunction",
  "returncode": 0
}
```

For original inputs A=B=1 and C=0:

| Evaluated object | Result |
|---|---:|
| Original circuit output | **1** |
| New fixed-layout oracle | **0** |
| Lean `ReqInputSpec.resultNat` | **1** |
| Lean `outputWord` | **1** |

The corresponding full-word layout mutation failed during Lean compilation. The partial conjunction nevertheless establishes a genuine remaining bypass.

The critical code is `search/emit_word_aggregate.py:103-106`:

```python
if not ar.is_file() or not ir.is_file():
    return
```

The fallback Lean equation shares the imported `FreshWord` and `FreshRow` definitions, as explicitly documented at `search/emit_word_aggregate.py:438-445`. The requested operand definitions at `search/emit_math_join.py:99-103` still reference imported `wRec` and `w1`.

**Both incorrectly attributed bundles also passed the current F2 per-bit status, manifest, audit-index and aggregate-manifest validation.**

B1 requires mandatory evidence checks, binding of the actual imported circuit and compiled dependencies, and an independently defined requested-specification reference.

### B3 — Handwritten native axiom still accepted

**Severity: Blocker. All certified gates are affected.**

I compiled independent Lean modules with the current `lean_build_graph.py` and repository axiom policy.

| Actual dependency | Return code | Audit result |
|---|---:|---|
| `extraTrust` | 2 | Rejected |
| `α` | 2 | Rejected |
| `propext'` | 2 | Rejected |
| `Foo._native.native_decide.ax_1` | 2 | Rejected |
| `Foo._native.native_decide.ax_1_1` | **0** | **Accepted** |

The successful negative case contained:

```lean
axiom Foo._native.native_decide.ax_1_1 : False
theorem bad : False := Foo._native.native_decide.ax_1_1
```

The actual generated audit index recorded:

```json
{
  "independently_audited": true,
  "blocked": {},
  "audit_theorem": "bad",
  "audit_theorem_type": "bad : False",
  "verified_axioms": [
    "Foo._native.native_decide.ax_1_1"
  ],
  "axiom_violations": []
}
```

The pattern was narrowed at `schemas/axiom-policy.json:7`. Approval still relies on the declaration name at `search/lean_build_graph.py:83-93`.

The previous Unicode and prime truncation defects are fixed. The environment-policy override defect is also addressed at `search/lean_build_graph.py:44-66`.

The remaining issue is provenance. A matching name establishes no evidence that Lean's trusted native evaluator generated the declaration. This limitation is acknowledged in `docs/M4-audit-native-decide-policy.md:71-80`.

The current implementation does not satisfy the re-audit's requirement to distinguish genuine generated native stubs from handwritten matching axioms.

## 4. Remaining major issues

### M5 — F2 is still unsuitable for re-freezing

Several substantive fixes work.

| Validation case | Independent result |
|---|---|
| Entire manifest identity removed | Rejected by current validation |
| Contradictory embedded and supplied specification | Rejected |
| Forged transfer chain and root | Rejected |
| Genuine three-assumption producer chain | Accepted |
| Reordered genuine transfer chain | Rejected |
| Real signed and Booth reference-sign literals | Accepted |
| Sparse low-bit row receipts | Accepted |
| Replaced audit policy SHA256 | **Accepted incorrectly** |
| Unsigned standalone manifest with zero specification hash | **Accepted incorrectly** |
| Empty simple row set with required contributing rows | **Accepted incorrectly** |
| Radix4 row ID 999 | **Accepted incorrectly** |

#### Transfer-chain fix verified

The exact three-assumption case from the previous re-audit produced a `rup_checked` receipt containing:

```json
[[362, 3, 360], [360, 6, 12]]
```

It passed validation. Both the forged root and reversed chain were rejected.

Relevant implementation: `tests/schema/validator.py:415-439,498-516`.

#### Policy identity remains unchecked

At `tests/schema/validator.py:583-602`, the validator checks recorded axiom names against the loaded policy but never compares the recorded `axiom_policy.sha256` with the approved repository policy.

I replaced the hash with 64 zeroes in genuine audit indices. Validation succeeded even with the original manifest supplied.

#### Geometry is still under-validated

`tests/schema/validator.py:352-366` checks row membership only for `simple`. The default sparse mode accepts arbitrary sorted subsets.

I confirmed an empty row list was accepted for the real M1 simple case requiring rows `[0,1,2,4]`. A radix4 receipt naming row 999 was also accepted.

R2's false rejection is resolved. Complete geometry validation remains unfinished.

#### Freeze hashes are still inconsistent

I recomputed all 27 hashes listed in `docs/M4-F2-freeze.md:39-70`.

**25 matched, 2 differed.**

| File | Freeze record | Actual HEAD |
|---|---|---|
| `schemas/axiom-policy.json` | `ff84142d2af5…` | `0bbbe092843f…` |
| `search/lean_build_graph.py` | `4767d244ed4f…` | `f9199cd91b40…` |

The earlier validator hash mismatch is fixed. The latest audit-policy changes introduced two new stale entries at `docs/M4-F2-freeze.md:56,64`.

### M6 — Baseline evidence remains incomplete

I independently enumerated `tests.regression.denominator()` and counted the current summary.

| Metric | Current result |
|---|---:|
| Catalog denominator | 339 |
| Summary records | 64 |
| Measured records | 49 |
| History-only records | 15 |
| Audited | 35 |
| Solver-only | 10 |
| No proof | 3 |
| Timeout | 1 |
| L3-marked catalog cases | 68 |
| L3-marked cases missing from summary | 20 |

These counts agree with `tests/baseline_summary.json:1372-1408`.

**Improvements verified**

- PO63 reproduction now includes `--l3-all` at `docs/M4-D-baseline-report.md:285`.
- All 35 audited reproduction commands have CPU counts matching stored metadata.
- Certified failure now calls `self.fail()` at `tests/test_m4_matrix.py:158-164`.
- The misleading self-constructed aggregate rewrite test was removed.
- Conditional and single-bit theorem names were corrected at `docs/M4-D-baseline-report.md:208-210`.

**Remaining deficiencies**

1. `search/run_word.py:57-64` still omits `--seconds` from the aggregate build command. The aggregate uses 220 seconds by default, while the per-bit default is 225 seconds.
2. `tests/regression.py:351-394` still relies on requested budget values. Word metadata labels its source `report` even though `search/run_word.py:204-207` omits `jobs`.
3. `tests/test_fixed_mac_certificate.py:59-82` and `tests/test_signed_assumed_mac.py:31-54` still have corpus-dependent skips and insufficient success assertions.
4. `tests/baseline_summary.json:1324-1325` identifies the measurement HEAD as `2dcd60a`.
5. The required complete certificate artifact index, same-budget legacy comparison and full catalog search evidence remain unavailable.
6. The dedicated enhanced-literal fault-injection case remains explicitly absent at `docs/M4-final-result.md:138`.

The acceptance requirements at `docs/M4-plan.md:236,242,250-254,281-283` remain unmet.

## 5. Independent positive certificate evidence

These results were generated from the reviewed HEAD during this review.

| Finding | Exact case | Result |
|---|---|---|
| B1 positive control | `word-s-2x2-c2-full` | 5/5 bits + `wordMac` audited |
| M1 | 3×2+C2 signed, bit2, simple | `mac` audited |
| M1 | 4×2+C2 signed, bit2, radix4 | `mac` audited |
| M2 | `fixed_signed(2,2,['a:1=0'],False,True)` | 4/4 bits + `word` audited |
| M3 | `fixed_unsigned(2,3,['a:1=0'])` | 5/5 bits + `word` audited |
| M4 A | 2×2+C2 signed, bit4, radix2 | `mac` audited |
| M4 B | Signed 2×2+C2, only `c:1=1` | `macAssuming` audited |
| m3 | A-only signed, 4×1, radix4, swapped | `multAssuming` audited |
| m3 | B-only signed, 4×1, radix4, swapped | `multAssuming` audited |
| R1 | `mac-u-2x3-c4` PO0 | `mac` audited |
| R1 | `mac-u-2x3-c4` PO5 | `mac` audited |
| Additional | Radix8 compact fixed 2×2+C2 | `mac` audited |

The nonmonotone row reconstruction produced exactly:

| Model | Search rows | Reconstructed proof rows |
|---|---|---|
| simple | `[0,1,2,4]` | `[0,1,2,3,4,5]` |
| radix4 | `[0,1,3]` | `[0,1,2,3,4]` |

The M3 highest-bit proof used the repeated literal word `[0,0]` and successfully selected `total_mapIdx_digit`.

The failure descriptions at `docs/M4-final-result.md:140` and `tests/test_word_aggregate_identity.py:233-240` are consequently obsolete.

### Legacy byte compatibility

I regenerated Lean sources using identical search receipts and identical logical output paths under M3 and HEAD.

| Case | Compared Lean files | Differences |
|---|---:|---:|
| Unsigned MAC PO0 | 13 | 0 |
| Unsigned MAC PO5 | 29 | 0 |
| Empty-prefix unsigned conditional top | 1 | 0 |

The m1 and R1 counterexamples are resolved.

## 6. Other outstanding audit observations

### Conditional resume identity — Not fixed

The original audit's additional conditional-evidence concern remains valid.

At `search/run_with_lean.py:144-157`, resumed conditional runs read the cofactor search status without performing the full identity comparison used by fresh runs at lines 175-179.

I replaced `sha256`, `raw_sha256` and `spec_sha256` in a copied genuine conditional search status with zeroes. The resumed run returned rc=0 and audited `macAssuming`.

The underlying proof evidence remained genuine in this experiment. This demonstrates an unchecked identity mutation, without establishing a false conditional arithmetic theorem.

`search/prepare_lean_assumed.py:49-69` also continues to populate transfer identity directly from the supplied assumption.

### Deferred combinations — Original counterexample still works

The original command combining:

```text
--fixed a:0=0 --assume b:0=0 --model simple --no-cert
```

returned rc=0, closed the cofactor search and explicitly skipped transfer.

This remains inconsistent with `docs/M4-final-result.md:129-133`. The implementation now explicitly permits disjoint combinations at `search/run_with_lean.py:316-329`.

### Whitespace

`git diff --check 8cd6a8f..HEAD` still reports:

- `examples/signed_mac/manifest.csv:1-5`
- `search/emit_cofactor_transfer.py:314`

## 7. Final gate assessment

| Gate | Assessment | Main reason |
|---|---|---|
| G0 Compatibility | **Positive for reviewed cases** | Signedness and specified byte regressions resolved |
| G1 Reference mathematics | **Positive evidence retained** | No new arithmetic discrepancy identified |
| G2 Signed MAC | **Not accepted** | B3 remains reproducible |
| G3 Fixed/sparse | **Not accepted** | Radix8 counterexample resolved, evidence matrix incomplete |
| G4 Conditional | **Not accepted** | B3 and conditional resume identity |
| G5 Whole-word | **Not accepted** | B1 incorrect aggregate attribution reproduced |
| G6 Integration | **Not accepted** | Missing complete same-budget regression evidence |
| G7 F2 | **Not accepted** | B1, B3, validator deficiencies and two stale hashes |
| G8 Python baseline | **Not accepted** | Coverage, budget and artifact-index deficiencies |

I did not rerun the entire 339-case catalog, the complete PO31/PO63 proofs, or the original 21,168-configuration arithmetic enumeration. These conclusions distinguish newly executed evidence from retained evidence and source inspection.

**Recommendation:** Retain the arithmetic, row reconstruction, DAG, terminal and radix8 fixes. Close B1 and B3 before re-freezing F2 or accepting the M5 entry gate. Both blockers have independently reproducible counterexamples at the exact requested HEAD.
