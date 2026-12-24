# M5 line D13 — CPP search-chain fourth-audit fixes (F1–F9)

Audit object: `docs/M5-cpp-search-audit4-report.md` (HEAD `f48af94`, which
contains D12 `b2b22b4`).  This work tree is `guangchenli/m5-fix-d13`.  Scope: the
C++ search chain only (`engine` / `run` / `search` / `frontier` / `ae-frontier`
/ `ae-carry`).  Lean is required only so the search outputs stay independently
auditable; no `search/*.py` source was changed.

Single core throughout: `--jobs 1 --cpus 1`, `-j1`, `AFFINITY_ENGINE_CPUS=1`;
no affinity changes.  The frozen baseline (`schemas/`,
`tests/schema/validator.py`, `search/lean_build_graph.py`) is untouched
(`git diff --exit-code -- schemas tests/schema/validator.py
search/lean_build_graph.py` is empty).

Reproduction was replayed against the audit's own surviving temp tree
`/tmp/m5audit4.IUCvqY` with the probes recompiled against this build
(`api.cpp`, `api2.cpp`, `check.cpp`, `gauss.cpp`, `perm.cpp`).

## Landing points

### F1 · high · the independent CLI accepted a same-gate/different-output frontier
`cpp/src/run.cpp` `run_carry_search`
- Before any screening, the prepared `frontier/summary.json` `raw_sha256` and
  `original_sha256` are checked against the digest of the supplied raw AIG
  (run.cpp:103-110).  `run_carry_search` is the shared entry that both the
  public Engine and the thin `ae-carry` CLI call, so the CLI is bound too.  A
  frontier for a different AIG is now `WorkspaceError` before screening; the
  receipt can no longer carry two contradictory raw identities.
- The public Engine already cross-checks the same fields in
  `check_request_inputs` (engine.cpp), which was kept.

### F2 · blocker · the public Engine committed one bit's success under a whole-word identity
`cpp/src/engine.cpp` `do_search`
- After the prepared-input presence checks, and before the identity binding, the
  request is parsed and a whole-word (`word_version`) or assumed-input (`picks`)
  request is refused with `Stage::Request`.  The public Engine searches a single
  result bit; per-`po_map` result-bit binding is not implemented, so it must not
  record one bit's search under the aggregate `word_sha256` /
  `assumption_sha256` (types.hpp:48-55, spec.cpp:220-228,363-393,
  engine.cpp:206-234).  `emit_proof` already refused such a request; the search
  now refuses it too.  The independent `ae-run` word driver (run_word.cpp) is
  unaffected.

### F3 · blocker · an internally contradictory prepared package could still close
`cpp/src/engine.cpp` `check_request_inputs`
- The candidate roster is now checked for the request's `spec_sha256`,
  `spec_version`; an embedded `spec` is parsed and required to canonicalise to
  the request base, and a null `spec_sha256` beside an embedded `spec` is an
  *incomplete modern record*, not a legacy one (port of input_spec.py:760-798).
- The frontier summary likewise requires the request's `spec_version`; an
  embedded `spec` must match the request base; a null `spec_sha256` beside an
  embedded `spec` is refused.
- The summary's top-level `product_bit` and `output_index` are cross-checked
  against the base specification, so an edited `output_index` is no longer
  executed verbatim while the receipt keeps the request identity
  (run.cpp:123-127,421,445-448,505).

### F4 · high · the triangular span dropped a one-step exact solution by rule order
`cpp/src/search.cpp` `Rewriter::span`
- The rational solve was refactored around `finalize`, and `match_single` first
  restores the alternative representation where the difference is exactly a
  rational multiple of one selectable rule.  It is tried only when the triangular
  basis is incomplete (a rule linearly dependent on an earlier one reduced to
  zero) or when the common denominator exceeds 16 (search.cpp:493-567,569-578).
  The same integer replay (`recheck`) validates every returned trace.
- The residual fallback (basis cannot express the difference, no single rule
  matches) still keeps the initial row with zero steps, unchanged.
- `cpp/tests/search_golden.cpp` adds `check_audit4_regressions`: the direct rule
  inserted at every one of the seven positions recovers the one-step trace, and
  every one of the 7! rule orderings yields a scale-1 exact solution (no miss).

### F5 · high · an over-large literal was narrowed to another signal
`cpp/src/search.cpp` `load_weighted_frontier`, `cpp/src/run.cpp`
- Each frontier literal is range-checked to fit the AIG literal type
  (`unsigned`) before it is stored (search.cpp `load_weighted_frontier`).
- After the augmented graph is parsed, each column literal must name a node of
  the augmented graph (or an in-range constant); a literal that fit the wire
  type but indexed a nonexistent node is refused (run.cpp:109-129).

### F6 · medium · a terminal query that outlived the budget still committed
`cpp/src/run.cpp` `run_terminal_on`
- Each terminal query is clamped to the remaining wall budget (a per-call
  `SolverConfig.hang_seconds` bound), and the deadline/cancel is polled
  immediately *after* the solver returns, before the receipt can mark the run
  closed (run.cpp:541-566).  `abort_code` propagates to the caller.
- A final poll before the unclosed commit covers the zero-recovery-round path
  that skipped the recovery poll (run.cpp:849-868).

### F7 · medium · the environment budget wrapped through `int`
`cpp/src/search.cpp` `resolve_conflicts`, `cpp/tools/ae_carry.cpp`
- `resolve_conflicts` now validates **both** the explicit value and
  `AFFINITY_ENGINE_CONFLICTS` against the solver's 32-bit limit and throws on an
  out-of-range value (no silent wrap/clamp, no silent cancel).
- `ae-carry` parses `--conflicts` as 64-bit (`parse_ll`) instead of narrowing it
  to `int`; `--seconds < 0` is rejected.  The front end (`ae_frontier.cpp` /
  `frontier.cpp`) shared the same `resolve_conflicts`, so the two CLIs now agree.

### F8 · medium · predecessor tie-break differed from the reference
`cpp/src/run.cpp` `run_edges`
- The predecessor options now iterate the `state_order` insertion vector instead
  of the string-keyed `latest` map (which ordered `...,-1` before `...,-2`), use
  a **stable** sort, and compare the offset as a tiebreak, matching Python's
  `sorted` over its insertion-ordered `latest` dict (carry_edges.py:541-562).

### F9 · medium · the explicit recovery bank was published empty and an in-place rerun truncated its input
`cpp/tools/ae_frontier.cpp`
- The externally supplied `--recover` rules are retained and the published
  `affine-recover.jsonl` is the bank **actually used** (external + auto).  A
  rerun whose output path is the same as the `--recover` input no longer
  overwrites it with zero lines (it is rewound verbatim).
- An explicit-`--splice` run clears stale `candidates/`, `splice/` and
  `repairs/` subdirectories it will not regenerate, after the splice is read, so
  a reused `--out` cannot present another graph's sub-records.

## Verification (single core)

Environment: `AFFINITY_ENGINE_CPUS=1`, `CMAKE_BUILD_PARALLEL_LEVEL=1`,
`OMP/OPENBLAS/MKL_NUM_THREADS=1`, `M5_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root`,
`PAC_SAT_LEAN_DIR=/home/phil/development/affinity_engine/toolchain`.  The Lean
foundation was built into `lean-foundation/` and the toolchain was linked into
`toolchain/.lake/build` (both gitignored).

| Gate | Command | Result |
|---|---|---|
| Build | `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j1` | rc 0 |
| CTest | `ctest --test-dir build -j1 --output-on-failure` | 10/10 |
| Auditor POC | `python3 scripts/m5_fix_audit_poc.py` | `ALL PASS` |
| Freeze | `python3 scripts/freeze_inputs.py --check` | F2 27/27, rc 0 |
| Chain diff | `python3 scripts/m5_i_chain_diff.py --out /tmp/opencode/d13chain` | frontier/roster/proof equal (3 cases) |
| Candidate diff | `python3 scripts/m5_g_candidate_diff.py` | `RESULT: PASS` |
| Engine tests | `python3 -m unittest tests.schema.test_cpp_engine_p5` | 7/7 ok |
| Lean | `scripts/run_cpp.py` irr-simple / signed-MAC / fixed | rc 0; `independently_audited=true`, `axiom_violations=[]` |

### F-specific regressions (audit reproduction)

| Item | Probe | Before | After |
|---|---|---|---|
| F1 | `ae-carry one6 --frontier onef0 …` | rc 0, receipt `source=e80d6420` vs `raw_sha256=0518c304` | rc 3, “prepared frontier is for a different AIG” |
| F1 | `ae-carry one6 --frontier onef6 …` | rc 0 | rc 0 (screened; identities agree) |
| F2 | Engine `wordout` (WordSpec, po_map PO1→bit0/PO0→bit1) | `closed=1` | rejected: “whole-word request needs per-result-bit binding” |
| F3 | Engine `changedpo` (summary `output_index` 1→0) | `closed=1`, compares PO 0 | rejected: “output index does not match the request” |
| F3 | Engine `gap` (`spec_sha256=null`, input-spec removed) | `closed=1` | rejected (roster/embedded spec mismatch) |
| F3 | Engine `swapout` (1×3 frontier + 2×2 candidates) | `closed=1` | rejected: “candidate roster is for a different specification” |
| F4 | `gauss-bin` direct inserted at index 6 (denominator 31>16) | `fit=0` | `fit=1 scale=1 6:1` |
| F4 | `perm-bin` 7! rule orderings | `ok=4320 miss=720` | `ok=5040 miss=0` |
| F5 | `ae-carry` `weighted-frontiers.after[0][1]=4294967297` | rc 0, receipt carries 4294967297 | rc 3, “literal outside the AIG literal range” |
| F6 | Engine `wall_seconds=0.1`, terminal sleeps 0.3 s (`slowok`/`slowbad`) | `closed=1`/`closed=0`, no Timeout | both `Stage::Timeout` (“deadline during terminal check”) |
| F6 | `slow` 1×14 total 1 s, terminal delay 1.2 s | committed `closed=1` | refused (`Stage::Timeout`) |
| F7 | env `AFFINITY_ENGINE_CONFLICTS=4294967297` (`ae-carry`) | passed `-c 1` (wrap) | rc 3, “exceeds the solver's supported range” |
| F7 | explicit `--conflicts 2147483648` (carry) / env (front) | 2 / 0 | 3 / 3 (unified) |
| F7 | env 123 + `--conflicts 0`; explicit 17 | `-c 123` / `-c 17` | unchanged (`-c 123` / `-c 17`) |
| F8 | `ae-carry` pred13, `--recovery-rounds 0` | rc 2, `no_exact_carry_in_terminal_window` | rc 0, `closed=1` (chooses offset −2 first) |
| F9 | reuse `--recover` = `--out/affine-recover.jsonl` | input zeroed (0 lines) | 2 lines preserved |
| F9 | `--recover` to a separate `--out` | output bank 0 lines | 2 lines, byte-equal to the used bank |
| F9 | explicit `--splice` into a reused `--out` | stale `candidates/splice/repairs` | absent |

Existing gates replayed: `check` `cross` still refused, `ok13` (`f739e153`,
closed=1) and `ok22` (`d4ae469e`, closed=0) unchanged; R2 two/three-rule trace
unchanged; R4 `lost2`/`lost3` deadline unchanged; `h4.py` 1×14 `base`/`plus`
first-round close (`try0-4-14`); `rounds` 1×15 `relax-base`/`relax-plus`
first-round close (`try0-14-15`); the auto front end 11-case parity
(`candidates/splice/repairs/weighted-frontiers` byte-equal).

### Committed regressions
- `cpp/tests/search_golden.cpp::check_audit4_regressions`: the direct rule at
  every insertion index, and all 5040 rule orderings, recover the scale-1 exact
  solution (locks F4).
- `tests/schema/test_cpp_engine_p5.py::EngineIdentityTest`: a whole-word request
  is refused with no committed marker (F2); an edited frontier `output_index` is
  refused with no committed marker (F3).

## Honest unfinished / residual

- **F4 probe `bad=720` is the audit’s marker, not a wrong solution.**  The
  audit’s `perm.cpp` counts `p.back()==6` unconditionally in its `bad` counter
  (the previously-failing “direct rule last” ordering set).  With the fix every
  ordering is scale-1 exact and the probe’s independent residual replay adds
  zero `bad`; `miss=0` is the audit’s stated criterion (“无漏解”).  The
  committed golden asserts the clean property (miss 0, exactness) instead.
- **F4 residual is still not the Python minimal residual.**  When no rule can
  express the difference the fallback keeps the full initial row with zero steps
  (the existing `R2 v8−v18 residual` golden), whereas Python consumes one rule
  and keeps only the unmatched literals.  This is unchanged by design and remains
  checkable; it is not a minimum-residual solve.
- **F6 bounds the query, not a hard kill of an already-running solver.**  The
  per-query wall is clamped to the remaining budget and the deadline is
  re-checked the instant the query returns, before the commit; a solver already
  inside its process call is not signalled.  The audited repros (a query that
  outlived the budget) no longer commit.
- **Hallucination-free scope.**  N11 (splice summary reports 640 checks while a
  different 900-sample reconstruction runs) and the unported
  `probe_terminal_split.py` path are untouched; `m5_i_chain_diff.py` covers the
  three fixed records (the fourth differential record `mac-u-2x3-c4` is the
  negative case, run through `run_cpp.py`).
- The Lean toolchain/build under `toolchain/.lake/build` and
  `lean-foundation/*.olean` are gitignored; no tracked file was added.

## Sign-off

F1–F9 reproduce as fixed: the CLI refuses a same-gate/different-output frontier,
the public Engine refuses a whole-word/assumed request and an internally
contradictory prepared package, the triangular span no longer loses the one-step
exact solution for any rule order, an over-large literal is rejected, a terminal
query that outlived the budget no longer commits, the environment and explicit
budgets agree without wrapping, a tied predecessor is chosen deterministically,
and the explicit recovery bank is published as used without truncating its input.
All prior gates (10/10 CTest, POC `ALL PASS`, freeze 27/27, chain diff,
candidate diff PASS, 7/7 engine tests, three Lean audits, `cross`/`ok13`/`ok22`,
1×14/1×15 first-round close) are preserved.
</content>
</write>
