# M5 P6 unclosed items and budgets

## Maintainer-skipped (not a blocker)

* **G1 full 339x2 backend remeasurement** — skipped by the maintainer decision of
  2026-12-21 (`docs/M5-plan.md` section 8). No full-L2 search table or L3 audit
  table is produced in this pass. `--denominator` still exports 339.

## Expected-fail / deferred branches

| Item | Status | Budget / reproduce |
| --- | --- | --- |
| `radix4-area-high:po0` | maintained `fail` (registered; P3 analysis in `docs/M5-P3-radix4-area-high-budget.md`) | full 1200 s, solver 16 s, jobs 1 |
| `AE_BRIDGE_NAMING` (`tests.test_word_bridge_naming.BridgeNamingTest.test_guard_edge_modules_are_prefixed`) | not run | bridge search >20 min single core; `AE_BRIDGE_NAMING=1 python3 -m unittest tests.test_word_bridge_naming -v` (1800 s test timeout) |
| `AE_BRIDGE_RUN` (`tests.schema.test_cpp_emit.GuardBridgeAuditTest`) | not run | needs a completed `bridge-radix8-area-high-b63` run with `search/`, `proof-source/Bit0/`, `oleans/`; reproduce in `docs/M5-P4b-status.md` section 6 |
| P4.5 / P4.6 emitters (`emit_booth_math`, `emit_math_join`, `emit_cofactor_transfer`, `prepare_lean_assumed`, `emit_word_aggregate`) | deferred (need the Python frontier front end) | recorded in `docs/M5-P4-status.md`, `docs/M5-P4b-status.md` |
| Python-frontier front end in C++ (Eigen/LAPACKE/HiGHS) | deferred | `Engine::search` consumes a prepared frontier bundle; generation end is Python-free |
| In-process CaDiCaL, libzstd streaming, OpenSSL EVP | deferred | search end forks the declared CaDiCaL program; `RunOptions/solver_path` explicit |
| `ae-audit` under Clang/libstdc++ 15 | does not compile | builds with the declared g++ 15.2.0; optional-clang limitation only |

## Single-core run-window notes

* The full `AE_WORD_E2E` suite in one invocation exceeded the 70-minute
  single-core window; it was halted mid-run. Every observed subcase passed and
  the one that did not (`test_mac_words_narrow_equal_wide_c`) was a test/catalog
  inconsistency (see `diff-disposal.md`), fixed and re-verified green alone.
