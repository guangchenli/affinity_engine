# M4 第八次复审报告（codex / gpt-6.3-astra）

> 独立复审。复审 HEAD dadbe35（代码同 80ad4da）。
> 结论：**NOT SIGNABLE**；B1 namespace shadowing + B3 parser ambiguity 两个新 Blocker；条件 resume 内嵌 spec 类型 + F2 若干变异待修。

原样附下：

---

# Independent M4 correctness re-review

**Reviewed HEAD:** `dadbe356d2d63a2ab1f2e6bb8b88570bca046dc1`
**Verdict: NOT SIGNABLE**

I reproduced two independent sign-off blockers. **B1 permits an audited whole-word theorem to be attributed to the wrong circuit. B3 permits an unapproved axiom proving `False` to escape the audit.**

I confirmed that the implementation is unchanged from `80ad4da`. These are newly discovered counterexamples against the previously signed-off implementation.

## Review summary

| Item | Assessment | Finding |
|---|---|---|
| B1 — Aggregate identity | **Partially fixed** | Source-root duplication is rejected, but Lean namespace shadowing defeats requested-circuit binding. |
| B3 — Axiom provenance | **Partially fixed** | Previous private-name and dagger collisions are fixed. A new parser ambiguity accepts an unapproved axiom. |
| Conditional composition | **Partially fixed** | Original A/B/C semantics and guard placement are correct. Embedded identity types remain permissive on resume. |
| F2 / M5 | **Partially fixed** | All 27 freeze hashes match. Additional theorem, policy, identity and geometry mutations are accepted. |
| Signed MAC / whole-word / fixed-sparse arithmetic | **Fixed** | No independent arithmetic regression found in the reviewed cases. |
| Legacy unsigned byte compatibility | **Fixed** | Regenerated legacy Lean sources match M3 byte for byte. |

## 1. B1 — New blocking counterexample

**Location:** `search/emit_word_aggregate.py:285-292,738-748,832-849,854-866`

The duplicate-source protection at `search/lean_build_graph.py:358-372` works. The regenerated-source and rebuilt-source checks at `search/emit_word_aggregate.py:148-170,218-234` also work for the modules they cover.

The remaining defect is the generated declaration at line 862.

```lean
abbrev reqSource := ReqSource.source
```

Lean resolves this name inside `AffinityEngine.Word.End2End`. An imported declaration can shadow the intended `AffinityEngine.ReqSource.source`.

### Reproduction

1. Produce genuine signed 2×2+C2 certificates using `word-s-2x2-c2-full.aig`, with result width 2 and PO0/PO1 forming a complete two-bit word.
2. Change the AND gate driving output literal 171 from `(169,167)` to `(1,0)`, retaining the original output literals.
3. Synchronize the saved raw-circuit identity fields.
4. Append the following declaration to the per-bit `Bit0/WeightedChain.lean` source.

```lean
abbrev AffinityEngine.Word.End2End.ReqSource.source :=
  AffinityEngine.Bit0.WeightedChain.source
```

5. Run the aggregate emitter and independent builder using fresh aggregate directories.

| Experiment | Result |
|---|---|
| Genuine full word | Audited, rc 0 |
| Changed circuit without shadow declaration | Rejected, rc 2 |
| Changed circuit with shadow declaration | **Audited, rc 0** |
| Duplicate `FreshWord` under two source roots | Rejected, rc 1 |

Both per-bit rebuilds succeeded. The aggregate independently audited `AffinityEngine.Word.End2End.wordMac`.

Independent Lean inspection established the mismatch directly.

```text
aigEq reqSource AffinityEngine.ReqSource.source = false
aigEq reqSource AffinityEngine.Bit0.WeightedChain.source = true
```

On all-zero primary inputs:

| Value | Result |
|---|---:|
| Requested circuit output word | 1 |
| Audited circuit output word | 0 |
| Requested arithmetic result | 0 |

The aggregate manifest nevertheless records the changed circuit's SHA-256.

I reproduced the same failure on a partial conjunction. In a separate temporary control, changing the generated reference to `_root_.AffinityEngine.ReqSource.source` caused Lean to reject the changed circuit at `reqSourceEq`.

**Required closure:** Root-qualify the requested circuit and other trusted references, and prevent imported proof sources from introducing declarations that change aggregate name resolution. Add this as a certified negative regression.

## 2. B3 — New blocking counterexample

**Location:** `search/lean_build_graph.py:23-24,141,268-278,316-346,502-505,519-536`

This ordinary Lean module was accepted by the independent auditor.

```lean
axiom «extra trust» : False

theorem bad : (fun _ : String => False)
    "'bad' does not depend on any axioms" := «extra trust»

theorem contradiction : False := bad
```

Reproduce with the repository builder against the temporary module.

```bash
timeout 65s python3 search/lean_build_graph.py "$d/Generated.lean" \
  --roots "$d" --lean /usr/bin/lean \
  --oleans "$d/oleans" --logs "$d/logs" \
  --audit bad --seconds 30
```

The genuine Lean audit log contains:

```text
bad : (fun x => False) "'bad' does not depend on any axioms"
'bad' depends on axioms: [«extra trust»]
AE_AXIOM «extra trust»	«extra trust»
```

The builder nevertheless returned **rc 0**, recording:

```json
{
  "independently_audited": true,
  "verified_axioms": [],
  "axiom_violations": [],
  "audit_theorem_type": "bad : (fun x => False) \""
}
```

The F2 semantic validator accepted this index too.

### Root cause

- The report parser searches the combined textual output and selects the earlier report-like string in the theorem type.
- The identity regex uses `\S+`, which cannot represent the legal quoted declaration name `«extra trust»`.
- The resulting empty token list and empty identity map satisfy the bijection check.

A second variant reporting a fabricated `[propext]` dependency in the theorem type also passed while concealing the additional unapproved axiom.

### Positive and negative controls

| Probe | Result |
|---|---|
| Genuine core `propext` | Accepted |
| Genuine public/private `native_decide` | Accepted with verified provenance |
| Private/public native collision | Rejected |
| Literal `«propext✝»` | Rejected |
| Literal `«Classical.choice»` | Rejected |
| Fabricated native stub asserting `decide False = true` | Rejected |
| Unapproved spaced axiom with report-like theorem type | **Incorrectly accepted** |

**Required closure:** Make the exact `Lean.collectAxioms` result authoritative through a structured, lossless representation. Reject incomplete or ambiguous extraction, and isolate the human-readable `#check` output from the trust decision.

## 3. Conditional composition — Partially fixed

**Correct portions:** `search/emit_cofactor_transfer.py:319-346,396-421`, `search/prepare_lean_assumed.py:52-84`.

The generated signed MAC theorem references the original operands. The tested certificate reconstructed A from `[2,4]`, B from `[6,8]`, and C from `[10,12]`, with their original signed interpretations.

The cofactor arithmetic theorem remains unconditional. The `good` hypothesis is consumed by the transfer and original-operand bridges.

Certified signed MAC replays passed, including all four tested C-bit assumption values.

### Remaining resume defect

**Location:** `search/input_spec.py:118-120,188-193,706-716,741-746`, `search/run_with_lean.py:160-173`.

The outer identity triple is now type-strict. The embedded specification is reconstructed through coercing constructors before its hash is checked.

Starting from a genuine certified conditional run, I changed only:

```python
status["spec"]["spec_version"] = True
```

The stored specification hash remained unchanged.

| Check | Result |
|---|---|
| Outer `spec_version=true` | Rejected |
| Missing outer identity triple | Rejected |
| Embedded `spec_version=999` | Rejected |
| Embedded `spec_version=true` | **Audited, rc 0** |
| Embedded `spec_version=1.9` and `a.signed="false"` | **Audited, rc 0** |

For the Boolean-only mutation, the canonical JSON hash changed from `8390afc0…` to `4806942e…`, yet `status_identity_matches()` returned true and the production resume audited `macAssuming`.

This is an identity-validation defect. The underlying certificate in this experiment remained mathematically genuine.

## 4. F2 / M5 — Partially fixed

**Freeze integrity:** **27/27 hashes match HEAD** in `docs/M4-F2-freeze.md:60-93`.

The approved policy projection and strict policy-field checks work at `tests/schema/validator.py:197-224,698-734`. I confirmed that numeric substitution for `reject_all_other` is rejected.

Additional mutations exposed the following gaps.

| Accepted mutation | Location |
|---|---|
| Genuine aggregate audit of `reqSourceEq` paired with a manifest requesting `conjunction` | `tests/schema/validator.py:654-671` |
| Leading whitespace added to a verified native stub name, with its provenance map emptied | `search/lean_build_graph.py:185-194,202-207`, `tests/schema/validator.py:690-734` |
| `contract_version=true` | `tests/schema/validator.py:60-64` |
| Conditional `cofactor.spec_version=true` | `tests/schema/validator.py:357-365` |
| Replace the cofactor specification with the original free-input specification and recompute its local hash | `tests/schema/validator.py:345-365` |
| Change audited status `output_index` to 99 | `tests/schema/validator.py:336-375` |
| Set a row's `sign` literal to 999999 despite supplying the augmented graph | `tests/schema/validator.py:418-431` |
| Remove per-bit `raw_sha256` and `spec_version` from an aggregate manifest | `tests/schema/validator.py:789-801` |

The theorem-binding case used a genuine, separately compiled audit index. The validator checks `manifest.audit_theorem`, whereas an aggregate manifest carries `aggregate_theorem`.

The native-provenance case arises because approval strips whitespace but native-candidate detection uses the original string.

The existing missing-contributor, duplicate-row and out-of-range row-ID protections passed their controls.

## 5. Arithmetic and generation — Fixed in reviewed scope

**Locations:** `search/partial_product_model.py:16-27,43-105`, `search/booth_splice.py:39-129`, `search/input_spec.py:256-284`, `search/emit_math_join.py:17-55`.

I independently evaluated the generated partial-product circuits against direct two's-complement integer arithmetic.

| Coverage | Result |
|---|---:|
| All six shipped signed full-word netlists | 2,320 assignments passed |
| Additional fixed/sparse layouts, mixed signedness, narrow and wide results | 1,920 model/order cases passed |
| Exhaustive physical assignments across those cases | 122,880 passed |
| Certified both-signed wide MAC | Passed |
| Certified signed sparse MAC | Passed |
| Certified compact radix8 fixed MAC | Passed |
| Certified signed MAC with C-bit assumptions | Passed |

No arithmetic defect was identified in these cases. The B1 attribution vulnerability remains independently applicable to aggregate certification.

## 6. Legacy unsigned compatibility — Fixed

**Locations:** `search/emit_terminal_bound.py:103-126`, `search/emit_cofactor_transfer.py:489-535,546-553`.

I regenerated sources using identical search receipts and identical logical generation paths against the M3 baseline `f786547`, whose `search/` tree matches `8cd6a8f`.

| Case | Lean files compared | Differences |
|---|---:|---:|
| Unsigned MAC PO0, simple | 13 | 0 |
| Unsigned MAC PO0, automatic model | 10 | 0 |
| Unsigned MAC PO5 | 29 | 0 |
| Empty-prefix unsigned conditional top | 1 | 0 |

The frozen canonical specification and hash tests passed as well.

## Validation record

| Suite | Result |
|---|---:|
| Broad selected regression suite | 298 passed, 34 skipped |
| Schema suite with `AE_F2_REPLAY=1` | 110 passed |
| Differential suite | 17 passed |
| Additional opt-in certified tests | 4 passed |
| Freeze hashes | 27/27 |
| `git diff --check 8cd6a8f..HEAD` | Clean |

Lean 4.31.0 was used with bounded calls and a matching-source PacSat build. All experiments ran in isolated temporary copies under `/tmp/ae-r8.NnKzmdyd/`.

Key reproduction artifacts include `b1full.py`, `fullcheck.log`, `b3/defeq/`, `condbool/`, `f2.py`, and `arith.py` beneath that directory.

The original checkout remains clean. No repository files were modified, committed or pushed. I did not rerun the entire large-circuit certification catalog.

## Final verdict

**NOT SIGNABLE at `dadbe35`.**

B1 and B3 each independently block sign-off. The conditional resume and F2 inconsistencies should also be closed before refreezing the contract. The positive arithmetic and legacy compatibility results remain valid within the tested scope.
