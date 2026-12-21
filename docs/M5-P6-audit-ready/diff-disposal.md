# M5 P6 difference disposal list

Disposition of every difference between the candidate and the M4 sign-off
reference (`docs/M4-final-result.md`; M4 reference counts: main 547 OK / 40
skipped, differential 17, F2 replay 122).

## Test counts

| Dimension | M4 | Candidate | Disposition |
| --- | --- | --- | --- |
| `tests` main | 547 OK / 40 skipped | 575 OK / 42 skipped | Additive only: P3/P4/P4b/P5 tests. No test removed, no assertion weakened, no new unconditional skip. |
| `tests/differential` | 17 | 17 | Unchanged (`g0_differential.log`). |
| `tests/schema` (`AE_F2_REPLAY=1`) | 122 (replay subset) | 150 OK / 2 skipped | Additive: P1/P2/P4/P4b/P5 schema tests; the F2 replay subset still runs and matches 27/27. |
| CTest | 5 | 8 | Additive: `golden_search` (P2), `workspace_p5_1`, `engine_contract_p5` (P5), `g3_consumer` (P6). |

The +2 main-suite skips are newly added opt-in certified tests (all behind
explicit `AE_*` switches; see the skip table in `docs/M5-P6-candidate.md`
section 3). No previously-passing case was converted to a skip.

## Source changes in this branch

| File | Change | Why |
| --- | --- | --- |
| `tests/frozen_inputs.json` | `source_sha` → `39ba356`, `foundation_built`/`pacsat_built` → true | P6 candidate lock (`scripts/freeze_inputs.py --check`, F2 still 27/27). |
| `tests/test_word_end_to_end.py` | pass `model='simple'` to the three `word-u-2x2-c{3,4,5}` MAC cases | Test/catalog inconsistency: the frozen catalog pins these to `model=simple`, but the test used `auto`, so bit 0 chose radix8 while the rest chose simple and W17 correctly refused cross-model aggregation. Pinning the model matches the catalog and the sibling signed case; the aggregate then audits. Value-preserving; no coverage removed. |
| `cpp/src/search_edges.cpp` | `b.encode({static_cast<aig::Lit>(query.root)})` | Clang rejects the implicit `long long`→`unsigned` list-narrowing that GCC accepted; the cast is the same value conversion. |
| `cpp/examples/engine_consumer.cpp` | add `--wall-seconds N` | Exposes `Budget::wall_seconds` so the G3 timeout test drives a deterministic `Stage::Timeout` through the public API. |
| `CMakeLists.txt` | add `AFFINITY_ENGINE_SANITIZE` / `AFFINITY_ENGINE_BUILD_FUZZ` options; fuzz subdir | G3 ASan/UBSan + LibFuzzer builds. |
| `cpp/CMakeLists.txt` | guard the `affinity-extract` install with `AFFINITY_ENGINE_BUILD_TOOLS` | Configure fix for tools-off builds (needed by the fuzz-only build). |
| `cpp/fuzz/*`, `cpp/tests/g3_consumer_test.cpp` | new G3 harnesses | Required G3 artifacts (previously deferred). |
| `.gitignore` | ignore `/build-asan/`, `/build-fuzz/` | Housekeeping. |
| `docs/M5-P6-candidate.md`, `docs/M5-P6-audit-ready/*` | new sign-off material | This deliverable. |

No arithmetic, search, contract, schema, or proof-generation behavior is
changed. The library archive hash is identical with and without the P6 delta
(`7840e745...`).

## Behavior dispositions

* **`test_mac_words_narrow_equal_wide_c`**: fixed (test), see above.
* **Everything else in the gated suites**: passed as recorded in
  `results.json` and `rejection-matrix.md`.
* **G1 full 339x2**: not run (maintainer decision).
