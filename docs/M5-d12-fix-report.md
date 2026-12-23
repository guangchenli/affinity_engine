# M5 line D12 — CPP search-chain third-audit fixes (R1–R9)

Audit object: `docs/M5-cpp-search-audit3-report.md` (HEAD `a91e370`, which
contains D11 `25a03f8`).  This work tree is `guangchenli/m5-fix-d12` (base
`c4804cd`, the audit-3 merge).  Scope: the C++ search chain only (`engine` /
`run` / `search` / `search_edges` / `frontier` / `ae-frontier` / `ae-carry`).
Lean is required only to keep the search outputs independently auditable; no
Python source was changed.

Single core throughout: `--jobs 1 --cpus 1`, `-j1`, `AFFINITY_ENGINE_CPUS=1`;
no affinity changes.  The frozen baseline (`schemas/`,
`tests/schema/validator.py`, `search/lean_build_graph.py`) is untouched
(`git diff --exit-code -- schemas tests/schema/validator.py
search/lean_build_graph.py` is empty).

## Landing points

### R1 · blocker · the public Engine could commit another spec's success
`cpp/src/engine.cpp`
- `base_input_spec` (engine.cpp:43) normalises the request (InputSpec, or the
  base of a WordSpec/AssumedSpec).
- `check_request_inputs` (engine.cpp:57) runs **before** the search and requires
  the prepared `candidates/candidate-roster.json` `input_sha256`, the
  `frontier/summary.json` `raw_sha256` / `original_sha256` / `spec_sha256` and the
  frontier `input-spec.json` all to name the request's raw AIG and base spec.
  Called at engine.cpp:185.  A mismatch returns `Stage::Search` and no stage is
  committed, so a search for one specification can no longer be recorded under
  another (the `cross` probe: request 2×2, prepared 1×3).
- The search still receives the request identity and every published receipt
  (edges/tail/terminal) derives from `identity_of(summary)` (run.cpp:34), so
  once the frontier is bound to the request the whole receipt is bound too.

### R2 · high · the span elimination could cycle / dropped the residual fallback
`cpp/src/search.cpp` `Rewriter::span` (search.cpp:493) replaced the greedy
"highest node first" pivot with an exact **triangular Gaussian basis** of the
rule vectors, keyed by each vector's smallest literal.  Each elimination step
strictly raises the working leading literal, so the process always terminates
and can never ping-pong between two rules (the 3-rule input previously returned
no solution).  When the fitted row is not an exact combination the **initial row
is kept** with empty steps and scale 1 — the Python ±identity residual fallback
(`carry_edges.py:245-294`).  This makes the exact solve leave the loop and keeps
the residual verifiable.

### R3 · high · carry read inflated frontier integers as another column/port
- `search::json_as_ll` / `search::json_as_int` (search.cpp:25/30, declared in
  search.hpp) range-check a JSON integer before narrowing.
- `load_weighted_frontier` (search.cpp) now reads the column index/literal via
  `json_as_int`/`json_as_ll`; `parse_rule` (search.cpp) uses `json_as_ll`.
- `run.cpp:123-124` reads `summary.product_bit` / `output_index` with
  `json_as_int` and rejects a negative product bit.  A `+2^32` offset in
  `summary.output_index`, `summary.product_bit` or
  `weighted-frontiers.after[0][0]` now throws (the CLI returns 3) instead of
  being silently truncated to another port/column.

### R4 · medium · a received deadline was consumed and the last round dropped it
`cpp/src/run.cpp`
- The pre-edge poll (run.cpp:331-332) now handles **both** stop codes; it
  previously recognised only cancel (`1`) and silently consumed a late deadline
  (`2`).
- A final `poll` is checked after every recovery round's work (run.cpp:798) so a
  deadline requested during the last unit of work is not lost before the
  `unclosed` return.

### R5 · medium · inconsistent conflict budget between the two CLIs
- `search::resolve_conflicts` (search.cpp:62) is the shared
  `solver_budget.resolve_conflicts`: a positive cap wins, otherwise
  `AFFINITY_ENGINE_CONFLICTS`; malformed/negative env is an error.  `frontier.cpp`
  now calls it instead of a private copy.
- `ae_carry.cpp:121-127` resolves a zero `--conflicts` through the environment
  before handing the library an explicit value, so the terminal queries honour
  `AFFINITY_ENGINE_CONFLICTS` exactly like the Python `run_solver`.
- `ae_frontier.cpp` rejects `--conflicts < 0` (ae_frontier.cpp:141) and
  range-checks `--seconds` (ae_frontier.cpp:109).  The public library keeps its
  explicit budget semantics.

### R6 · medium · the public Engine ignored `recovery_rounds`
`cpp/src/engine.cpp:218` now passes `config.budget.recovery_rounds` into the
driver, so a caller requesting zero rounds gets exactly one terminal pass
(`engine0` now returns `closed=false`, matching the CLI's rc 2).

### R7 · low · a false marker still triggered the relaxed window
`cpp/src/run.cpp` `relaxed_keys` (run.cpp:191) now tests the marker's
**truthiness** (bool or non-zero integer), mirroring `carry_edges.py:543`, and
rejects an invalid marker type.  A record with `relaxed_from_exact=false`
therefore searches no extra edge (`falsecpp/edges` is now `[]`).

### R8 · low · same-cut terminal selection order differed
`cpp/src/run.cpp` keeps a `state_order` insertion vector (run.cpp:149); the
published `edges`/`tail` verification lists and `collect_states` iterate it
instead of the string-keyed `std::map`.  `select_terminal` (search.cpp) uses a
**stable** sort, so equal cuts keep insertion order.  The `tie` case now selects
the empty cut-1 candidate, matching Python.

### R9 · low · a reused frontier directory kept the old recovery bank
`cpp/tools/ae_frontier.cpp:357` publishes `affine-recover.jsonl` on **every**
run (empty when nothing was recovered), so a reused `--out` can no longer present
the previous run's bank.

## Verification (single core)

Environment: `AFFINITY_ENGINE_CPUS=1`, `CMAKE_BUILD_PARALLEL_LEVEL=1`,
`OMP/OPENBLAS/MKL_NUM_THREADS=1`, `M5_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root`,
`PAC_SAT_LEAN_DIR=/home/phil/development/affinity_engine/toolchain`.  The audit's
own temp tree (`/tmp/m5a3.gKZhSx`) survived, so the R1–R9 probes were replayed
against the rebuilt library (`check.cpp`, `bound`, `tie`, `deep.cpp`, `h4.py`,
`rounds`).

| Gate | Command | Result |
|---|---|---|
| Build | `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j1` | rc 0 |
| CTest | `ctest --test-dir build -j1 --output-on-failure` | 10/10 |
| Auditor POC | `python3 scripts/m5_fix_audit_poc.py` | `ALL PASS` |
| Freeze | `python3 scripts/freeze_inputs.py --check` | F2 27/27, rc 0 |
| Chain diff | `python3 scripts/m5_i_chain_diff.py --out …` | frontier/roster equal (3 cases) |
| Candidate diff | `python3 scripts/m5_g_candidate_diff.py --work …` | `RESULT: PASS` |
| Engine tests | `python3 -m unittest test_cpp_engine_p5` | 5/5 ok |
| Lean | `scripts/run_cpp.py` U / signed-MAC / fixed | rc 0; `independently_audited=true`, `axiom_violations=[]` |

### R-specific regressions (audit reproduction)

| Item | Probe | Before | After |
|---|---|---|---|
| R1 | `check.cpp` `cross` (request 2×2, prepared 1×3) | `closed=1` | rejected: “the prepared frontier is for a different specification” |
| R1 | `ok13` / `ok22` | closed 1 / 0 | unchanged |
| R2 | `check.cpp` two-rule | `0:1 1:-1` | unchanged |
| R2 | `check.cpp` three-rule | `fit=0` | `fit=1 0:1 1:-1` |
| R2 | H1 `v8−v18` single rule | no result | initial row, zero steps, residual |
| R3 | `bound` inflated `output_index`/`product_bit`/`after[0][0]` | 0 / 0 / 0 | 3 / 3 / 3 |
| R4 | `lost2` / `lost3` | deadline / `unclosed` | deadline / **deadline during recovery** |
| R4 | `deep.cpp` cancel+timeout | ok | unchanged |
| R5 | `--conflicts -1` / `--seconds 2^32` (front end) | 0 / 0 | 2 / 2 |
| R5 | env 123 + `--conflicts 0` (ae-carry terminal) | no `-c` | `-c 123` (matches Python) |
| R6 | `check.cpp` `engine0` (`recovery_rounds=0`) | `closed=1` | `closed=0` |
| R7 | `bound` `relaxed_from_exact=false` | `['cut2-0-via0-0']` | `[]` |
| R8 | `tie` terminal candidate | `+v6` | empty item (Python) |
| R9 | reused `--out` `affine-recover.jsonl` | stale (cmp 0) | regenerated (0 lines; cmp 1) |

Also replayed: A still rejects (`terminal: unclosed`, rc 2); `same2`/`same3`
reuse rejected rc 3 with `clean` fresh rc 2; `h4.py`/`rounds` 1×14 and 1×15 first
round close (`try0-4-14`, `try0-14-15`); `order`/`rare`/`missing` frontier
artefacts byte-identical and `order`’s `affine-recover.jsonl` content matches the
reference; `mac-u-2x3-c4` (the fourth differential case) is `unclosed` rc 2 as
before.

### Committed regressions
- `cpp/tests/search_golden.cpp` (`golden_search`) now asserts the R2 two-rule ==
  three-rule trace, the H1 `v8−v16` exact trace, the `v8−v18` residual fallback,
  the R8 stable equal-cut terminal order and the R3 range check.
- `tests/schema/test_cpp_engine_p5.py::EngineIdentityTest` asserts R1 (a
  cross-specification search is refused and commits no marker) and R6 (the
  recovery-rounds budget is accepted 0/1/default).

## Honest unfinished / residual

- **`check`’s `late` probe changes shape.** Honouring the deadline at the
  pre-edge poll makes the second callback stop the round (`polls=2`,
  `edge=0`) instead of screening one more edge before the third callback
  (`polls=3`, `edge=1`).  This is the intended effect of R4 (a received deadline
  is no longer consumed); the required `lost2`/`lost3` and the deep
  cancel/timeout probes are unchanged.
- **R2 is not a literal LP port.** The Python `linprog` l1-minimising solution is
  replaced by a deterministic triangular solve that returns *a* particular exact
  solution; the residual fallback returns the initial row rather than the
  Python min-residual rewrite.  The audit’s cases (two/three rule, H1 single
  rules) match; a general case where the Python fallback consumes some rules with
  a smaller residual could still differ.
- **R9 only fixes the reused-directory staleness.** `ae-frontier` does not
  reject a reused `--out`; it overwrites the complete file set each run.  A
  fresh-directory requirement was not added (that would break the audit’s own
  reuse probe).
- **`m5_i_chain_diff` proof parity.** The `signed-mac-2x2-c2` `End2End.lean`
  module still differs from the Python `prepare_lean` output (a
  `WeightedTraceGeneric` vs `AffinityEngine.WeightedTraceGeneric` namespace
  prefix).  This is **pre-existing** (the D11 baseline chain report shows the
  same mismatch) and unrelated to R1–R9; the frontier artefacts and roster stay
  equal.
- **Lean scope.** As agreed, only the three fixed records were re-audited; the
  audit’s separate `probe_terminal_split.py` path remains unported
  (pre-existing, non-default).
- The Lean toolchain build was linked from `PAC_SAT_LEAN_DIR` into the
  gitignored `toolchain/.lake/build`, and the foundation was built into
  `lean-foundation/` (gitignored `.olean`); no tracked file was added.

## Sign-off

R1–R9 are fixed and reproduce as passing:
`cross`/`engine0` are refused, the three-rule span recovers the exact trace,
inflated frontier integers are rejected, `lost3` is a deadline, the two CLIs
agree on the environment budget, `relaxed_from_exact=false` attempts nothing, the
`tie` terminal picks the same candidate as Python, and a reused frontier
directory no longer serves a stale recovery bank.  All prior gates (10/10 CTest,
POC, F2 27/27, 1×14/1×15, A/same2/same3 rejection, golden, three Lean audits)
are preserved.
