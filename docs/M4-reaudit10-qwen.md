# M4 第十次复审报告（codex 失败→qwen4-max）

> 独立复审。复审 HEAD 5fd84e8（W19 + freeze 刷新后）。
> 结论：**SIGNABLE**（W19 三缺陷全闭，B1/B3/F2/算术/legacy 无回归；环境问题按维护者指示不计入）。

原样附下：

---

# Independent M4 correctness review — tenth re-audit

**Reviewed HEAD:** `5fd84e855b8823a61fd883d00402c700ad2fc6b2` (W19 + freeze refresh)
**Verdict: SIGNABLE**

All three W19 residual defects are closed; B1/B3 remain closed against fresh bypass attempts; F2/M5 bindings, freeze 27/27, arithmetic and legacy byte-compat show no regression. Evidence is in the isolated copy `/tmp/ae-r10` (consolidated `r10-evidence.json`); the original checkout is clean and unchanged.

## Per-item findings

| Item | Assessment | Key evidence |
|---|---|---|
| W19-1 kind-scoped manifest theorem binding | **Fixed** | `tests/schema/validator.py:726-733`; `schemas/build-manifest.schema.json:23`; `schemas/word-aggregate-manifest.schema.json:13` |
| W19-2 scenario-B assumption ↔ outer identity | **Fixed** | `tests/schema/validator.py:369-384` |
| W19-3 noncanonical `"c": null` | **Fixed** | `search/input_spec.py:194-195,726-733`; `search/run_with_lean.py:172-173,361` |
| B1 aggregate attribution / namespace shadow | **Fixed** | `search/emit_word_aggregate.py:50-112,930-963` |
| B3 structured axiom identity + policy | **Fixed** | `search/lean_build_graph.py:126-154,373-416,609-645` |
| F2/M5 bindings + freeze | **Fixed** | 27/27 hashes match; `AE_F2_REPLAY=1` schema suite 122 OK |
| Arithmetic / whole-word / fixed-sparse | **Fixed** | 145/145 netlist checks, 40,320 assignments |
| Legacy unsigned byte compat | **Fixed** | 10/10, 29/29, 13/13 identical vs M3 `f786547`; conditional top identical SHA |

### W19-1 — Fixed
The reaudit9 §1 counterexample (build manifest `audit_theorem=…resultBridge` + added `aggregate_theorem=…macAssuming`, index auditing `macAssuming`) is now rejected both by the index binding (`manifest carries conflicting theorem fields`) and by the schema (`False schema does not allow …`). 13/13 validator probes behaved correctly (`probe_w19.py`), including new attempts: same-value dual fields refused, null/empty foreign field refused by schema, foreign `audit_theorem` on aggregate refused, missing `audit_theorem` refused, single-field theorem mismatch refused. A null foreign field that survives the index filter still binds the genuine `audit_theorem` (no misattribution).

### W19-2 — Fixed
All three reaudit9 §2 mutations rejected: assumption base bit-3 vs outer bit-4 (`assumption base disagrees with the outer status specification`), zeroed `assumption.raw_sha256`, zeroed `assumption.cofactor_sha256`. New attempts also rejected: base `output_index` flip, base signedness flip, deleted outer `raw_sha256`/`spec`, coerced `base.spec_version=true`, free-input cofactor substitution. Production resume rejects picks-flip and cofactor-hash relabel via the file-binding gates (`run_with_lean.py:153,155`).

### W19-3 — Fixed
`"c": null` refused by `InputSpec.from_obj`, `_embedded_spec_types_ok`, `identity_matches`, `status_identity_matches`, the input-spec schema, and the production resume path in **both** scenarios (B: rc 2 "different specification"; A: `ValueError` at `run_with_lean.py:361`). Close variants (`c={}/[]/0/false/"x"`, extra/missing embedded fields, MAC `c:null`) all refused. 4/4 production probes + 16/16 `test_m4_w19_fixes` pass.

### B1 — Fixed
Genuine signed full `wordMac` aggregate: rc 0, audited (5/5 bits). Three mutations all rc 2 / not audited: changed circuit → `aigEq reqSource source = true is false`; exact `AffinityEngine.Word.End2End.ReqSource.source` shadow → `AE_AGGREGATE_NAMESPACE_SHADOW`; shadow in opened `AffinityEngine.FreeCutTruth` → root-qualified request still fails `aigEq` (`b1/summary.json`).

### B3 — Fixed
All 8 reaudit9 cases reproduce (5 negatives rejected, 3 positives accepted + F2). 8 **new** bypass attempts all correct (`b3-new/summary.json`): namespaced `Foo.propext`, public/private native collision (`ambiguous`), native stub with axiom parent (`fail:parent-…-has-no-value`), `sorry`, Greek-rho confusable `ρropext`, false-proposition stub (`fail:proposition-false`) all rejected; genuine `Classical.choice` and genuine `native_decide` accepted.

### Residual observation (not a blocker)
`validate_status` alone accepts a *fully consistent* document-level relabel of the cofactor identity / picks (no cofactor-file parameter). This is inherent to document-only validation and is closed in production by the cofactor/assumption file-hash gates (`run_with_lean.py:153-159`), which I confirmed reject both. No exploitable attribution gap.

## Validation & environment
- Full suite: **547 OK, 40 opt-in skipped** (was 531 pre-W19; +16 W19 tests). Differential: 17 OK. `AE_F2_REPLAY=1` schema: 122 OK (both certified Lean replays ran). `git diff --check 8cd6a8f..HEAD`: clean.
- The single first-pass failure (`test_signed_negative.SignedResumeTest`) was **environment-only** (toolchain unbuilt → `resolve_tools` errored before the signedness gate); it passes once the toolchain is built. Not counted against sign-off.
- Built PacSat (1561 jobs) + 22 foundation oleans. The mathlib cache hit the 16 G `/tmp` tmpfs quota (`EDQUOT`); I relocated the toolchain to `/home/phil/ae-r10-toolchain` (symlinked back) and resumed — an environment fix, not a code change. All `lean` calls timeout-bounded; all artifacts under `/tmp` (proof outputs) and `/home` (toolchain).

**Final verdict: SIGNABLE at `5fd84e8`.** The three W19 fixes are complete, B1/B3/arithmetic/legacy are closed with no regression, and no new unconstrained binding was found that survives the production gates.
