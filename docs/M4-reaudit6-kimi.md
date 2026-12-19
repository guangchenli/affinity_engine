# M4 第六次复审报告（kimi-k3.1-pro）

> 独立复审（review-only）。复审 HEAD 05b9e24（W14/W15 + 协调者修复后）。
> 结论：仍不签收；B1/M5/M6 Fixed；B3  后缀绕过 + 条件 resume 类型 + N2 待修。

原样附下：

---

# Independent correctness review — HEAD `05b9e2413d0c2dd56af38bfc2ca24d4cf480a6e4`

## Verdict: **NOT SIGNABLE**

The reported B1 shadowing and M5 policy cases are closed, and the requested conditional-resume deletions are rejected. However, **B3 still has an independently audited proof of `False`** through another name-collapsing path. N2 also fails outright.

| Item | Result | Summary |
|---|---|---|
| **B3** | **Partially fixed** | Private/public collision rejected; genuine public/private `native_decide` audits. A new `✝`-suffix collision still audits `False`. |
| **B1** | **Fixed** | Exact source-root shadowing reproduction is rejected with `AmbiguousModule`; genuine 5/5-bit word and aggregate audit. |
| **M5** | **Fixed** | All three requested policy mutations and omission are rejected; genuine index accepted; 27/27 freeze hashes match. |
| **Conditional resume** | **Partially fixed** | Both requested deletions rejected and genuine resume audits. Invalid `spec_version=true` is nevertheless accepted at runtime. |
| **M6** | **Fixed** | Aggregate timeout forwarding and requested/report budget labels verified. |
| **N2** | **Not fixed** | `git diff --check 8cd6a8f..HEAD` returns 2 for trailing whitespace. |

## 1. B3 — original collision fixed, new core-axiom collision remains

### Original reproduction: rejected

The requested private/public pair produced:

```text
bad : False
'bad' depends on axioms: [Foo._native.native_decide.ax_1_1,
 Foo._native.native_decide.ax_1_1✝]
NATIVE_PROVENANCE Foo._native.native_decide.ax_1_1 fail:parent-Foo-missing
NATIVE_PROVENANCE _private.Child.0.Foo._native.native_decide.ax_1_1 ok
```

Builder result:

```text
returncode = 2
independently_audited = false
axiom_violations =
  ["no parsable #print axioms report; cannot verify the trust boundary"]
```

The folded-token rejection is at `search/lean_build_graph.py:228-264`, especially the duplicate check at `:257-259`. Full-name provenance and ambiguity handling are at `:99-109` and `:179-217`.

Genuine controls both returned 0, with no violations, and passed the F2 audit-index validator:

- Public `theorem bad : 1 + 2 = 3 := by native_decide`.
- Private `Foo` imported through public `good`.

### New bypass: explicit `✝` in an axiom name

This ordinary Lean module is still incorrectly audited:

```lean
axiom «propext✝» : False
theorem bad : False := «propext✝»
```

Direct environment inspection confirms that the dagger is part of the actual declaration name, not a private-name printer annotation:

```text
propext✝ : False
FULL_AXIOM propext✝
```

Nevertheless, the builder returned **0** and recorded:

```json
{
  "independently_audited": true,
  "audit_theorem_type": "bad : False",
  "verified_axioms": ["propext"],
  "axiom_violations": [],
  "axiom_policy": {
    "native_provenance": {}
  }
}
```

The F2 semantic validator also accepted this index.

Root cause:

- `search/lean_build_graph.py:252-256` unconditionally removes every trailing `✝`.
- The resulting `propext` is accepted as a core axiom at `search/lean_build_graph.py:155-165`.
- Native provenance does not help because this is not a native stub.
- The semantic validator rechecks only the already-collapsed recorded name at `tests/schema/validator.py:685-691`; its empty native-provenance map is valid at `:721-734`.

Artifacts:

- `/tmp/ae-independent-r6.HBGx3EE7/explicit-marker-core-collision/Trust.lean`
- `/tmp/ae-independent-r6.HBGx3EE7/explicit-marker-core-collision/logs/index.json`

**Required closure:** do not interpret arbitrary trailing `✝` characters as printer metadata. Bind printed dependencies back to exact environment identities for **all** axioms, including core axioms, and reject any unresolved or ambiguous mapping.

This is a blocker independent of the other findings.

## 2. B1 — Fixed

The genuine signed 2×2+C2 word run returned 0:

```text
5 / 5 bits audited
complete = true
aggregate.status = audited
aggregate.theorem = AffinityEngine.Word.End2End.wordMac
aggregate.returncode = 0
```

Evidence: `/tmp/ae-independent-r6.HBGx3EE7/runs2/word-report.json`.

I then reproduced the fifth-audit arrangement with changed `b:0=0` semantics:

- Original genuine modules under `proof-source/Bit0/`.
- Regenerated modules under `proof-source/rows/Bit0/`.
- Status, manifest, summary and index identities synchronized.
- Original oleans retained.
- Empty aggregate output directory.

The source bytes differed, including:

```text
FreshWord  729488422e97f... vs 63b62fb7eb193...
FreshRow0  0b5c1422a7a87... vs 796e854deb880...
FreshRow1  4730ddacc87d0... vs d09ce22caefe7...
FreshRow2  1359190664305... vs 1e76146c17bd8...
```

The aggregate emitter rejected it before rebuilding:

```text
shadow-returncode 1

Bit0: the module Bit0.FreshWord resolves to 2 sources
[.../proof-source/Bit0/FreshWord.lean,
 .../proof-source/rows/Bit0/FreshWord.lean];
one logical module must resolve to exactly one source
```

Relevant enforcement:

- Unique resolution: `search/lean_build_graph.py:276-290`.
- The same resolution is used by build planning: `search/lean_build_graph.py:305-315`.
- Aggregate verification catches `AmbiguousModule`: `search/emit_word_aggregate.py:148-170`.
- Fresh rebuild and source-hash binding: `search/emit_word_aggregate.py:176-234`, invoked at `:738-748`.

I found no replacement shadowing bypass in these paths; the resolved-source-content and duplicate-build-plan negative tests also passed.

## 3. M5 — Fixed

Using a genuine native-proof audit index:

| Mutation | Result |
|---|---|
| Genuine | Accepted |
| `reject_all_other=false` | Rejected: disagrees with approved policy |
| `native_decide_provenance_required=1` | Rejected: type/value disagreement |
| `policy_version=true` | Rejected: type/value disagreement |
| `reject_all_other` omitted | Rejected: required boundary field missing |

The genuine producer record contained `reject_all_other: true` and its native-provenance entry.

Implementation evidence:

- Producer projection includes `reject_all_other`: `search/lean_build_graph.py:424-429`.
- Complete required projection: `tests/schema/validator.py:197-208`.
- Strict bool/int comparison: `tests/schema/validator.py:211-224`.
- Enforcement: `tests/schema/validator.py:698-734`.

All **27/27** hashes recorded in `docs/M4-F2-freeze.md:60-93` match HEAD.

## 4. Conditional resume — requested attacks fixed; type strictness remains

A freshly generated certified signed conditional MAC audited successfully, and its genuine `--resume-lean` run also returned 0 with:

```text
lean_end_to_end = audited
external_terminal = screened
audit theorem = AffinityEngine.End2EndAssuming.macAssuming
```

Requested mutations of `search/status.json`:

| Saved cofactor-search status | Runtime result |
|---|---|
| Genuine | 0, audited |
| Delete `spec`, `spec_sha256`, `spec_version` | 2, different-specification error |
| Delete only `raw_sha256` | 2, different-specification error |

The complete-status gate is at `search/input_spec.py:694-718` and is called during conditional resume at `search/run_with_lean.py:160-173`.

### Residual malformed-identity acceptance

Changing only:

```json
"spec_version": true
```

caused `validate_status()` to reject the record:

```text
status: schema violation at spec_version: True is not of type 'integer'
```

But the actual conditional resume returned **0 and audited**. The reason is that `status_identity_matches()` checks presence but not types at `search/input_spec.py:716-718`, followed by Python equality at `:690-691`, where `True == 1`.

This experiment reused genuine embedded semantics and did not establish a false arithmetic theorem, but it remains an invalid-evidence acceptance path. Runtime resume should enforce the schema’s integer type explicitly, excluding booleans.

## 5. M6 — Fixed

- `run_word.py:54-57` forwards `--lean-seconds` to the aggregate emitter.
- `run_word.py:63-67` forwards it as `--seconds` to the aggregate builder.
- `emit_word_aggregate.py:197-201` forwards it to every per-bit rebuild.
- The regression using a distinct value of **123 seconds** passed.

Budget-label probes produced:

```text
missing word report  -> requested, requested fields [cpus, jobs]
missing status       -> requested, requested fields [cpus, jobs]
genuine word report  -> report+requested, requested field [jobs]
genuine status       -> status+requested, requested fields [cpus, jobs]
```

This matches `tests/regression.py:351-425`; requested values are not mislabeled as child read-back.

## 6. N2 — Not fixed

The exact requested command fails:

```text
$ git diff --check 8cd6a8f..HEAD
docs/M4-reaudit5-codex.md:12: trailing whitespace.
+**Reviewed HEAD:** `c79a49231d560a47a00472edd969e2273b02638d`
```

Return code: **2**. The `a1efc7d..HEAD` check fails identically.

## Verification scope and sign-off

- Lean **4.31.0**; all Lean calls timeout-bounded.
- Testing used an isolated `/tmp` HEAD archive and a matching-source PacSat build.
- Targeted W12/W14/identity tests: **46 passed, 4 opt-in skipped**; relevant end-to-end cases were run independently.
- Schema suite: **110 passed, 3 opt-in skipped**.
- Differential suite: **17 passed**.
- Original worktree remains clean and unchanged at the reviewed HEAD.

**Do not sign M4 or re-freeze F2 at `05b9e24`.** The explicit-`✝` B3 counterexample alone prevents sign-off because it records an independently audited proof of `False`; N2 and the conditional-resume type mismatch also require correction.
