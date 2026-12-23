# M5 line D11 — CPP search-chain second-audit fixes (N1–N11)

Audit object: `docs/M5-cpp-search-audit2-report.md` (HEAD `d9ab7fd`).  This work
tree is `guangchenli/m5-fix-d11` (base already contains D9 `6c52fac`, D10
`d4a0aeb`).  Scope: the C++ search chain only (`run` / `frontier` / `search` /
`candidates` / `carry` / `ae-frontier` / `ae-carry`).  Lean is required only to
keep the search outputs independently auditable.

Single core throughout: `--jobs 1 --cpus 1`, `-j1`, `AFFINITY_ENGINE_CPUS=1`;
no affinity changes.  The frozen baseline (`schemas/`,
`tests/schema/validator.py`, `search/lean_build_graph.py`) is untouched
(`git diff --exit-code -- schemas tests/schema/validator.py
search/lean_build_graph.py` is empty).  No Python source was changed.

## Landing points

### N1 · blocker · stale endpoint made false closures
`cpp/src/run.cpp`
- `run_carry_search` now refuses an output directory that already holds a
  search result (`edges/index.json`, `tail/index.json`, `endpoint/index.json`
  or `terminal/result.json`), mirroring `run_search.py:87` (`exist_ok=False`).
  A reused `--out` is rejected with a `WorkspaceError` (rc 3) instead of
  re-importing a previous run's bridge.  The Engine always hands a fresh stage
  temp dir, so this only bites a reused CLI directory.
- `check_evidence_identity` verifies every on-disk `tail/` / `endpoint/` index
  against this run's `raw_sha256` / `spec_sha256` / `spec_version` before it is
  merged (`merge_states`), so a stale bridge can never reach the terminal.

### N2 · high · recovery bracket read the wrong path
`cpp/src/run.cpp` recovery loop now passes the frontier **directory** to
`candidates::find_bracket` (which appends `weighted-frontiers.json` itself),
and reports a fit exception on stderr instead of silently clearing the records
(so a failure is distinguished from "no bracket").

### N3 · high · dedup dropped the relaxed qualification
`cpp/src/run.cpp` `interval_contains` now compares the **whole** JSON record
(canonical dump) like Python's `r not in roster['interval']`, so a relaxed unit
interval that shares cut/offset/terms with a plain interval is appended and its
wider window is searched.

### N4 · high · `row_pairs` XOR branch unreachable
`cpp/src/frontier.cpp` `row_pairs` builds the pairing table and enumerates over
the **original** node count (`n + gates.size()`), not the extended
`make_rows` graph.  The synthesized reference rows are still used for the
signature/miter, but they can no longer be their own `wire` candidate.

### N5 · high · auto entry read the output before the bound check
`cpp/tools/ae_frontier.cpp` checks `spec0.output_index < raw.outputs.size()`
**before** the auto front end (`booth_splice`), and
`cpp/src/frontier.cpp` `booth_splice` also guards `outputs[s.output_index]`.

### N6 · medium · cancel/timeout lost in recovery
`cpp/src/run.cpp`: `run_edges` return codes are propagated through `note`
(`abort_code = rc`), and `poll_abort` is polled before the refinement and
bracket fits, so a cancel (`1`) or deadline (`2`) during recovery is reported as
`cancelled`/`timed_out` instead of a plain `unclosed`.

### N7 · medium · Booth screening failure branch + budget + argv
`cpp/src/frontier.cpp`
- `resolve_conflicts` mirrors `solver_budget.resolve_conflicts`: a positive cap
  wins, otherwise `AFFINITY_ENGINE_CONFLICTS` (0 => time budget, no `-c`).  The
  previous fixed 5 000 000 fallback is gone in `booth_splice` and `row_pairs`.
- `solver_model_vars` / `model_literal_value` parse the CaDiCaL model and drop
  the model-refused entries of a SAT group (Python `solve_group`); `booth_splice`
  re-queues the remainder, and both `booth_splice` and `row_pairs` record
  `refused`/`bad`.
- `booth_splice` records **every** screened group for the winning models
  (SAT/timeout included), matching `booth_splice.py:254`.
`cpp/tools/ae_carry.cpp` / `cpp/tools/ae_frontier.cpp`: checked integer parsing
rejects trailing garbage (`1junk`) and negative `--recovery-rounds` / `--conflicts`.

### N8 · medium · wide integers narrowed silently
`cpp/src/search.cpp` `as_ll`/`as_int` reject a JSON integer that does not fit
`long long` / `int` before narrowing (`Carry::from_record` uses them for
`cut`/`width`).  `cpp/tools/ae_frontier.cpp` `as_unsigned` range-checks every
width/bit/index option before the `unsigned` cast (2^32 no longer wraps to 0).

### N9 · medium · group elimination missed an exact representation
`cpp/src/search.cpp` `Rewriter::span` no longer requires a rule to introduce
only lower literals; it picks the minimum-fill-in rule (tie-break: smallest
introduced node), so the global `v8−v18` + `v16−v18` recovery is found.  The
step/residual caps still bound an unmatched residual.

### N10 · medium · auto recovery rule order + evidence
`cpp/src/frontier.cpp` `recover_compressors` iterates `products` in first-seen
(Python `defaultdict`) order instead of ascending column, so the recovered rule
bank — and every later `source_rule` index — matches the reference.
`cpp/tools/ae_frontier.cpp` writes `affine-recover.jsonl` (the actual recovered
peel bank) whenever recovery fires.

### N11 · low · splice summary vs actual check
`cpp/src/frontier.cpp` `booth_splice` reports the **accepted physical sign**
(`accepted[(j,-1)]`) for a row whose sign came from a screened `sign_math`
group, else the synthesized reference sign (Python
`signs=[accepted.get((j,-1),s) ...]`).

## Verification (single core)

Environment: `AFFINITY_ENGINE_CPUS=1`, `CMAKE_BUILD_PARALLEL_LEVEL=1`,
`OPENBLAS/OMP/MKL_NUM_THREADS=1`, `M5_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root`,
`PAC_SAT_LEAN_DIR=/home/phil/development/affinity_engine/toolchain`.

| Gate | Command | Result |
|---|---|---|
| Build | `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j1` | rc 0 |
| CTest | `ctest --test-dir build -j1 --output-on-failure` | 10/10 |
| Auditor POC | `python3 scripts/m5_fix_audit_poc.py` | `ALL PASS` |
| Freeze | `python3 scripts/freeze_inputs.py --check --out /tmp/opencode/frozen.json` | F2 27/27 |
| Chain diff | `python3 scripts/m5_i_chain_diff.py --out /tmp/opencode/d11chain2` | rc 0; 5 frontier artefacts byte-identical per case |
| Candidate diff | `python3 scripts/m5_g_candidate_diff.py --work /tmp/opencode/d11g2` | `RESULT: PASS` |
| A (must reject) | `ae-carry … --out aout` on the 2×2 zero AIG | `terminal: unclosed`, rc 2 |
| Lean | `scripts/run_cpp.py` U / signed-MAC / fixed | rc 0; `independently_audited=true` (mult, mac, mult) |

### N-specific regressions

| Item | Probe | Result |
|---|---|---|
| N1 | `same3`/`same2` reuse of a written `--out` | rejected rc 3 (message: refusing to reuse); `clean` fresh unchanged rc 2 |
| N2 | h4.py 1×14 (no gate, output 0) | C++ `base` rc 0, `plus` rc 0; route `0→4→14` |
| N3 | rounds 1×15 (`x∧¬x`, bit 15) | C++ `base` rc 0, `plus` rc 0, `nodupe` rc 0 |
| N4 | front.py `pair`/`missing`/`radix8` | `pair` choice `xor 2 6`; `missing` found 0; `radix8` missing 8/found 6; all candidates + 5 frontier files identical to Python |
| N5 | auto entry `--output-index 1` and `1000000000` | both rc 3 (no 139) |
| N6 | deep probe cancel/deadline | `cancelled 1 … cancelled during recovery`, `timeout 1 … deadline during recovery` |
| N7 | more.py `rare`; `--conflicts 0`; argv | `rare` candidates/splice/repairs identical; `--conflicts 0` sends no `-c` (env `AFFINITY_ENGINE_CONFLICTS=123` sends `-c 123`); `--conflicts 1junk` rejected |
| N9 | deep probe double-rule recovery | `steps 2 req` (factors +1/−1, empty required) = Python |
| N10 | more.py `order` | recovered bank order and `source_rule` match Python; `affine-recover.jsonl` written |
| N11 | front.py `swap` | `signs [215, 0]` = Python (was `[399, 0]`) |

## Honest unfinished / residual

- **N11 (partial).** The accepted-sign correction is done, but the
  `booth_splice.py:257-289` independent 640-sample multiplication simulation and
  the `top-mismatch.cnf` diagnostic build are still not executed inside
  `booth_splice`; an *equivalent* independent product simulation already runs in
  `frontier::make_frontier` (900 samples, throwing on mismatch), and
  `reference_simulation=640` is kept for summary parity with Python.  This is a
  coverage placement gap, not a soundness gap.
- **N1 (partial).** `recovery-roster.json` is still written next to the input
  roster (the audit's "输出位置副作用").  Moving it into `out` was not done: the
  audit's own cancel/timeout probe keys off
  `roster.parent_path()/recovery-roster.json`, and the Engine already places it
  inside the stage.  The reused-directory rejection and the tail/endpoint
  identity checks are the material N1 fixes.
- `probe_terminal_split.py` remains unported (pre-existing, non-default path).
- The Lean toolchain build for `tests/schema` was linked from
  `PAC_SAT_LEAN_DIR` into the gitignored `toolchain/.lake/build` so the POC and
  `run_cpp.py` could run; no tracked file was added.

## Sign-off

The N1–N5 regressions the audit demanded now pass (`same2`/`same3` rejected,
1×14 and 1×15 close, `pair`/`missing`/`radix8` match Python, auto entry bounds
controlled), and N6–N10 are fixed.  All prior gates (10/10 CTest, POC, F2
27/27, chain/candidate diffs, golden, A rejection, three Lean audits) are
preserved.  N11 and the recovery-roster location are the only honest residuals.
