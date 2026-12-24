# M5 line D14 — CPP search-chain bucket-2 fixes (default scheduling, G4–G7)

Audit input: `docs/M5-cpp-search-audit3-report.md` (R2/R8), `...audit4...`
(F4/F5/F8), `...audit5...` (G4–G7), and the D9–D13 fix reports.  These are the
**bucket-2** findings only: the C++ search chain's own algorithm / scheduling /
order / deadline / budget correctness on *legal, self-produced* inputs.  The
work tree base already carries D13 and the search-binding design.

**Explicitly out of scope (bucket 1).** Provenance / sourcing / mixed / stale /
identity-binding findings (F1/F3, R1/R3, G1/G2/G3/G8, N1 classes) and the Astra
`docs/M5-search-binding-design.md` entry binding / per-request identity /
regenerate-and-compare work are **not** touched.  No identity or rebuild check
was added.

Single core throughout: `--jobs 1 --cpus 1`, `-j1`, `AFFINITY_ENGINE_CPUS=1`, no
affinity changes.  Frozen baseline (`schemas/`,
`tests/schema/validator.py`, `search/lean_build_graph.py`) untouched
(`git diff --exit-code -- schemas tests/schema/validator.py
search/lean_build_graph.py` is empty).

## Landing points

### 1 · default scheduling completeness (delayed final edge, early terminal, second pass, near-nine-column tail)
`cpp/src/run.cpp` `run_carry_search`, `cpp/include/affinity_engine/detail/run.hpp`

The driver screened every cut in the first pass and had no early terminal, no
second pass and only a summarizing tail (audit #3/#4/#5, matrix row 10/11).

- **Delayed final edge.** Pass 1 now excludes the product bit (`pass1_exclude =
  in.exclude_cuts ∪ {product_bit}`); the second pass re-uses `in.exclude_cuts`
  only, so the final edge is un-deferred there.  `run_edges` takes the exclusion
  set as a parameter.
- **Early terminal with its own budget.**  A terminal check runs on the pass-1
  states through a budget-capped `RunControl` (`early.remaining_seconds =
  min(parent_remaining, in.early_terminal_seconds - elapsed)`; new input
  `early_terminal_seconds` default 300, `--early-terminal-seconds` on `ae-carry`).
  Its *own* expiry does not abort the run — the global stop is re-polled and only
  a global timeout/cancel aborts; otherwise the deferred edge is chased.  On
  success the tail index is still materialized (`build_tail(false)`) and the
  driver returns.
- **Second pass + near-nine-column tail chase.**  When the final bit is not yet
  an exact state, the second pass extends the edges (`run_edges(..., extend)`),
  endpoint refinement runs (Python's `carry_refine`; see below), and `build_tail`
  then chases the deferred final exact carries exactly as
  `run_search.final_edges:41-56`: for each roster `exact` candidate not already a
  state, up to **two** exact predecessors within **nine** columns (key
  `(cut-diff, terms)`), beam **24**, each edge written under `tail/` and, on
  success, added to the verified states with provenance so `read_route` can trace
  it.  The tail is no longer a pure summary.
- **Refinement by default.**  Endpoint refinement now runs in the second pass
  when `refine_attempts > 0` (Python's default, audit #5 row 11 "首遍 refine 要
  显式开" *removed*), and always with `--prefer-short-chain` (the Python
  reference always passes it).

### 2 · G4 elimination-order dependence
`cpp/src/search.cpp` `Rewriter::span`

`match_single` returned the **first** proportional rule and stopped, so a first
match whose denominator exceeded 16 hid a later exact match; a difference that
was a small combination of correlated rules (two bridges summing to the direct
rule) was lost when the basis needed denominator > 16.

- `proportional` replaces `match_single` and the caller iterates **every** rule,
  trying `finalize` on each match.
- `try_combinations` adds a bounded DFS (only rules touching the difference's
  support, ≤16 of them, depth 3) so a small integer combination is found; every
  candidate still passes the integer replay in `finalize`.
- `cpp/tests/search_golden.cpp::check_audit5_regressions` locks it: `[17D,D]`,
  `[−17D,D]`, `[31D,D]` recover a scale-1 exact span (the single over-large rule
  alone is not representable), and the two-bridge `chain-last`/`chain-first`
  orderings both yield the two-step scale-1 trace.

### 3 · G5 predecessor ordering regression
`cpp/src/run.cpp` `run_edges`

D13 had inserted an `offset` tiebreak *ahead of* `terms` in the predecessor
sort.  Python's key is `(group is None, target.cut-x.cut+x.width*3, x.width,
-x.cut, x.terms)` and never compares `x.offset`.  The extra comparison is
removed; the stable sort over the insertion-ordered `state_order` now reproduces
the reference key exactly.

### 4 · G6 deadline hard limit
`cpp/src/run.cpp`, `cpp/src/engine.cpp`, `cpp/src/search_edges.cpp`,
`cpp/include/affinity_engine/detail/search.hpp`

- `SolverConfig::hang_seconds` and `run_solver`/`run_argv_with_timeout` now carry
  **fractional** seconds.  The terminal query clamp is `min(in.seconds,
  remaining)` with no `max(1, int(...))`, so a positive remaining fraction is
  honoured instead of being truncated to one second.
- `run_terminal_on` re-polls the (supplied) control **after the final receipt
  write** in both the empty-candidate and the closed paths, so a successful
  write that outlived the budget is discarded rather than committed.
- `engine.cpp do_search` re-checks the cancel token and the shared deadline at
  the commit point.

### 5 · G7 budget entry consistency
`cpp/src/engine.cpp`, `cpp/src/run.cpp`, `cpp/tools/ae_frontier.cpp`

- The public Engine range-checks the caller budgets **before narrowing**:
  `conflicts ≤ INT_MAX`, `0 ≤ solver_seconds ≤ INT_MAX`, `wall_seconds ≥ 0`;
  an out-of-range value is a `Stage::Request` error (never a wrap).  The API
  keeps `conflicts == 0` = "no cap".
- `run_carry_search` validates `in.seconds ≥ 0` and `in.conflicts` in
  `[0, INT_MAX]` at the shared entry.
- `ae_frontier` resolves the conflict budget once in `main` so the **fixed
  `--splice`/`--repairs` path (no solver call)** still rejects an out-of-range
  value and keeps `0 => environment` like the solver-calling paths.
  `ae-carry` already resolved via `resolve_conflicts` (D13 F7), unchanged.

### 6 · `probe_terminal_split` (non-default) — **not implemented, documented**
`rg probe_terminal_split search scripts cpp` finds no caller; the Python
reference's own `run_search.py:152-210` / `carry_recovery.py:145-151` never
invoke it either.  As the audits state it is non-default and "不单独阻断", so it
remains unported and is recorded here rather than implemented.

## Verification (single core)

Environment: `AFFINITY_ENGINE_CPUS=1`, `CMAKE_BUILD_PARALLEL_LEVEL=1`,
`PAC_SAT_LEAN_DIR=/home/phil/development/affinity_engine/toolchain`,
`M5_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root`, `CADICAL=/usr/bin/cadical`,
`LEAN=/usr/bin/lean`; the Lean foundation was built into `lean-foundation/`.

| Gate | Command | Result |
|---|---|---|
| Build | `cmake --build build -j1` | rc 0 |
| CTest | `ctest --test-dir build -j1` | 10/10 |
| Auditor POC | `python3 scripts/m5_fix_audit_poc.py` | `ALL PASS` (6/6) |
| Freeze | `python3 scripts/freeze_inputs.py --check` | F2 27/27, rc 0 |
| Engine tests | `python3 -m unittest tests.schema.test_cpp_engine_p5` | 7/7 ok |
| Search/emit/diff tests | `test_cpp_search_golden test_cpp_frontier_golden test_cpp_candidates_golden test_cpp_emit test_python_cpp_diff` | 34/34 ok, 3 skipped |
| Chain diff | `python3 scripts/m5_i_chain_diff.py` | frontier/roster equal (3); proof equal (2) |
| Lean (U / signed-MAC / fixed) | `scripts/run_cpp.py …` | rc 0; `independently_audited=true`, `axiom_violations=[]` |
| Lean negative (mac-u-2x3-c4) | `scripts/run_cpp.py …` | rc 2 (unclosed), as before |

### Item-specific probes

| Item | Probe | Result |
|---|---|---|
| G4 | `span5` (`[17D,D]`,`[−17D,D]`,`[31D,D]`, `chain-last`/`chain-first`) | all recover scale-1 exact (`chain-*` two-step) |
| G4 | golden `check_audit5_regressions` (7! still clean, plus G4 cases) | CTest `golden_search` passes |
| G5 | `pred13` (12-input AIG, Python front end) `--recovery-rounds 0` | rc 0, closes; cut-13 predecessor offset **−2** |
| G5 | `order5` (`terms [[27,2]]`/`[[26,1]]`) `--recovery-rounds 0` | rc 0, closes; predecessor offset **−1** |
| G6 | `run_solver` wall 1.8 s / 1.0 s / 0.5 s with a 1.2 s solver | `rup_checked @1.20 s` / `timeout @1.00 s` / `timeout @0.50 s` (fractional honoured) |
| G6 | `run_carry_search` with total 1.8 s / 2.8 s and a slow solver | `timed_out=1`, **no commit** |
| G7 | `ae-frontier` fixed path `--conflicts 4294967296/4294967297` | rc 3 "exceeds the solver's supported range" |
| G7 | `ae-frontier` fixed path env `4294967297` / `123` | rc 3 / rc 0 |
| G7 | `ae-carry` env huge / explicit `2147483648` | rc 3 / rc 3 |
| G7 | Engine API `conflicts 4294967297` / `0` | `Stage::Request` error / `closed=1` (no cap) |
| Item 1 | `fixed-simple-4x3-a0-b5` C++ chain | early terminal closes at cut 4 (final bit 5 never searched) |
| Item 1 | `signed-mac-2x2-c2` C++ chain | early terminal closes at cut 3 (Python-like early closure) |

## Honest unfinished / residual

- **`test_cpp_run.RunWordDriverTest` aggregate fails, environmental.**  The word
  driver runs the **Python** `run_search.py` front end (my C++ changes cannot
  reach it) and the *reference* `WordAggregateAuditTest` is skipped here with
  "Lean did not complete the audit for PO4"; the aggregate failure is the same
  environment limitation.  Not attributable to D14.
- **signed-MAC `End2End.lean` proof diff is pre-existing.**  `m5_i_chain_diff.py`
  reports `proof_mismatched=['End2End.lean']` for `signed-mac-2x2-c2` — the two
  known `F` vs `AffinityEngine.FreshWord.F` textual lines (emit_math.cpp, audit
  #5).  Rebuilding the D14 baseline reproduces it identically, so it is not a D14
  regression.
- **G5 has no committed unit test.**  The predecessor comparator lives inside
  `run_carry_search`; it is verified by the `pred13`/`order5` end-to-end probe
  above rather than a golden, because the audit's fixture set is external.
- **item 1 near-nine tail chase** was exercised only where it fires; in the three
  fixed chain-diff cases the early terminal closes first, so `tail` carries zero
  connect edges there (as in Python).  The path matches `final_edges` structurally
  but was not exercised end-to-end by a positive fixture in this tree.
- **item 6** is documented, not implemented (non-default; not blocking).
- Lean toolchain/build artefacts (`toolchain/.lake/build`, `lean-foundation/`)
  are gitignored; no tracked file was added for them.

## Sign-off

Bucket-2 items 1–5 land as described: the default scheduling now defers the final
edge, runs an independent early terminal, and chases the deferred final carries
through a beam-24 near-nine tail; the span tries every proportional rule and small
bounded combinations; predecessor ordering matches the Python key; the deadline
is a hard limit with fractional remaining time; and the budget entry is
range-checked with consistent 0 semantics.  All prior gates (CTest 10/10, POC
`ALL PASS`, freeze 27/27, 7/7 engine tests, the search/emit/diff unit tests, the
chain diff, and the three Lean audits `independently_audited=true`) are
preserved.  No bucket-1 (provenance/identity) work was done.
