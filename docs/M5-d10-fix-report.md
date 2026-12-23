# M5 line D10 — CPP search-chain completeness (H4 + audit §3 completeness gaps)

Audit object: `docs/M5-cpp-search-audit-report.md` (HEAD `4f06491`) and the
remaining items listed in `docs/M5-d9-fix-report.md` §"Completeness gaps".  This
work tree is `guangchenli/m5-fix-d10` (base `ec3abc3`, which contains D9).  Scope:
the C++ search chain only (`frontier` / `candidates` / `search_*` / `carry` /
`refine` / `recovery` / `ae-frontier`).  Lean is required only to keep the three
search outputs independently auditable.

Single core throughout: `--jobs 1 --cpus 1`, `-j1`, `AFFINITY_ENGINE_CPUS=1`; no
affinity changes.  The frozen baseline (`schemas/`, `tests/schema/validator.py`,
`search/lean_build_graph.py`) is untouched
(`git diff 4f06491 -- schemas tests/schema/validator.py search/lean_build_graph.py`
is empty).  No Python source was changed; the C++ chain was extended to match the
Python reference behaviour.

## 1 · H4 — main-flow multi-round recovery orchestration (most important)

`cpp/src/run.cpp` `run_carry_search` was restructured:

- `run_edges` (`run.cpp:212`) is now a reusable, `--extend`-capable carry-edge
  pass.  It seeds the persistent state from a published `edges/index.json`
  (`seed_maps`, preserving `latest`/`attempts`/`attempted` across rounds and
  recovering endpoint destinations the merge writeback added), and prefixes the
  extension folders with `extend-{batch}-` exactly as `carry_edges.py --extend`.
- `run_refine` (`run.cpp:307`) drives `carry_refine.py` with the recovery-period
  flags (`--extend --stop-after-success --prefer-short-chain`).
- `run_terminal_on` (`run.cpp:354`) is the shared terminal check; a recovery
  terminal first renames the previous `terminal/` into `terminal-attempts/`
  (run_search.py:195-207).
- The recovery loop (`run.cpp:569`, mirroring
  `carry_recovery.py:70-151`) runs the default **four rounds**:
  `extend` → `refine` → (progress) `propagate` / (stall) `relax_exact_candidates`
  → `probe_cuts` + **`candidates::find_bracket`** (`pool 380`) + `screen` +
  `bridge` + `onward`, printing the highest certified cut, and retrying the
  terminal only when `exact_in_window` gains a new exact state.
- `search::merge_receipts` is now wired into the driver: each recovery step reads
  its merged state list (edges + tail + endpoint) for probe/relax/terminal.
- `CarrySearchInputs.recovery_rounds{4}` (`run.hpp:47`) mirrors
  `run_search.py --recovery-rounds`; `ae-carry` exposes `--recovery-rounds`
  (`ae_carry.cpp:36,77,117`).

**Trajectory equivalence.**  For the four M5I cases (none of which needs a
recovery round to close) the recovery loop is a no-op, so the one-pass
`edges`/`terminal` output is unchanged and still matches the Python reference
(see §Verification).  Where recovery *does* add state it follows the Python
round/step order; the A sample still rejects in both languages.

## 2 · Booth raw auto-discovery / group selection

`cpp/src/frontier.cpp`:

- `booth_candidates_results` (`frontier.cpp:1329`) — ports
  `booth_candidates.py:110-161,214-301`: enumerates every feature family
  (`triple`, `select`, `unsigned_mag`, `sign_control`, `sign_math`,
  `bit_magnitude`, `bit_inverted_math`, `bit_inverted_control`, `bit_twos`,
  `cross`), matches the expected signatures against the simulated AIG node
  signatures (`lookup`), and selects the model + swap orientation + signedness by
  row coverage over `cov_target`.  (`xor3`/`xor_and` are the experimental
  discovery branches Python ships disabled; they are deliberately **not** ported.)
- `booth_splice` (`frontier.cpp:1622`) — ports
  `booth_splice.py:138-165,202-256`: builds the per-`(swap,math_sign)` rows,
  groups `bit_inverted_control`/`bit_inverted_math`/`sign_math` features, screens
  each group with `search::run_solver`, picks `best_rows` by the
  `(matches, any-exact) > (matches, false)` rule, and emits the splice summary
  (`group_records` / `swap_operands` / `math_sign_rows` / `model` /
  `model_coverage` / `signs` / `model_scores`).
- `ae_frontier` without `--splice` and with `--solver` runs the auto front end
  (`ae_frontier.cpp:187`) and writes `candidates/results.json` +
  `splice/summary.json`.

Both functions were differentially validated against the Python modules on the
four M5I specs (§Verification): `model`/`model_coverage`/`candidates`/
`swapped_candidates` and `group_records`/`swap_operands`/`math_sign_rows`/`signs`/
`references_spliced`/`original_row_matches`/`model_scores` agree, and the auto
`ae-frontier` reproduces the frozen-record frontier artefacts byte-for-byte.

## 3 · `row_pairs` signature pairing and re-screening

`frontier::row_pairs` (`frontier.cpp:1102`) ports `row_pairs.py:42-120` +
`booth_splice.py:17-39`: two 640-word simulated batches packed to a 1280-bit
per-input signature, wire/XOR pairing per unnamed slot (`wire` when the target
signature is present, otherwise the `(max,sum)`-minimal XOR pair), and a per-row
RUP screen via `search::run_solver`.  `ae_frontier` runs it (`ae_frontier.cpp:228`)
only when `--repairs` is absent, replacing the previous "consume only the
`wire`/`xor` of an external `--repairs`" behaviour.  It was differentially
validated against `row_pairs.py` on the four specs (counts / `group_records` /
`candidates` agree).

## 4 · `recover_compressors` automatic recovery

`frontier::recover_compressors` (`frontier.cpp:938`) ports
`recover_compressors.py:36-120` + `run_raw_frontier.py:48-51,199-215`: for the
`simple` model with a weak peel (`peel_is_weak`, `frontier.cpp:929` —
applications below `max(1, slots//4)`), it enumerates same-column two/three-way
`a_j & b_k` products, proposes the sum/carry literals by a 256-bit simulation
signature, expands the cones to primary inputs, checks
`peel_miter.verify_step` over at most six leaves and appends the verified
`{"row":..,"leaves":..}` rules before re-peeling.  `D9`'s per-step truth-table
check (`verify_peel_step`) is reused.  It was validated against
`recover_compressors.recover` on `fixed-simple-4x3-a0-b5` (3 identical rules).

## 5 · Recovery-period `find_bracket`

Part of §1: the recovery loop calls `candidates::find_bracket`
(`run.cpp:569` onward) on the `probe_cuts` set with `pool 380`, adding the
`training_bad == stress_bad == 0` fits to the expanded roster as
`interval` records (`offset = fit.offset - 1`), then re-screens and re-bridges —
the `carry_recovery.py:131-143` path.  (`find_bracket` itself was already ported
in D8/G; only its recovery-period call was missing.)

## 6 · `probe_terminal_split.py` — NOT IMPLEMENTED (explicitly out of default path)

The independent terminal probe (`search/probe_terminal_split.py:24-69,157-229`)
is not ported.  The audit (§3, last row) and `run_search.py` both note it is a
*standalone* tool that the default `run_search.py` never calls, so it is not a
default-path regression.  Porting it would additionally couple the C++ chain to
Lean replay emission (out of scope for this line).  Marked not-done.

## Verification (single core)

Environment: `AFFINITY_ENGINE_CPUS=1`, `CMAKE_BUILD_PARALLEL_LEVEL=1`,
`OPENBLAS/OMP/MKL_NUM_THREADS=1`, `M5_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root`,
`PAC_SAT_LEAN_DIR=/home/phil/development/affinity_engine/toolchain`.

| Gate | Command | Result |
|---|---|---|
| Build | `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j1` | rc 0 |
| CTest | `ctest --test-dir build -j1` | 10/10 passed |
| Auditor POC | `python3 scripts/m5_fix_audit_poc.py` | `ALL PASS` |
| Freeze | `python3 scripts/freeze_inputs.py --check` | F2 27/27, rc 0 |
| **A** (must reject) | `ae-carry` on the 2×2 zero AIG, bit 3 | `terminal: unclosed`, attempts `[(1, counterexample), (0, counterexample)]` — bit-identical to Python |
| M5I edges/terminal (4 cases) | `m5_i_chain_diff.py` + the audit B1 `diff.py` probe | all four `edges match True`, `term match True`; signed-MAC closes at cut 4 offset 1 |
| Candidate diff | `python3 scripts/m5_g_candidate_diff.py --work …` | `RESULT: PASS` |
| Lean minimum | `scripts/run_cpp.py` for U/signed-MAC/fixed | all rc 0, `independently_audited=true` |
| Foundation | `bash scripts/build_foundation.sh` (+ `--check`) | rc 0 |
| Golden | `ctest` `golden_diff`/`golden_search`/`golden_frontier`/`candidates_golden` | all passed (geometry/NAF/token unchanged) |

Focused differentials run this line (not committed as tests):

- `booth_candidates` vs `booth_candidates.py --model auto` on the four M5I
  specs: `model`, `model_coverage`, `candidates`, `swapped_candidates` identical.
- `booth_splice` (via auto `ae-frontier`) vs `booth_splice.py --top-budget 0` on
  the four specs: `group_records`, `swap_operands`, `math_sign_rows`, `model`,
  `signs`, `references_spliced`, `original_row_matches`, `model_scores` identical.
- `row_pairs` vs `row_pairs.py` on the four specs: `counts`, `group_records`,
  `candidates` identical.
- `recover_compressors` vs `recover_compressors.recover` on
  `fixed-simple-4x3-a0-b5`: 3 identical rules.
- auto `ae-frontier` frontier artefacts vs the frozen-record run:
  `weighted-frontiers.json`, `row-aliases.json`, `augmented.aig`,
  `compressors.json`, `input-spec.json` byte-identical (fixed/signed-MAC/unsigned-MAC).

## Honest notes / divergences

- **`booth_splice` SAT/timeout split.** The C++ `run_solver` does not expose the
  SAT model, so a group that is SAT (or times out) is split in half rather than
  dropping the model-refused entries first (`booth_splice.py:238-242`).  For the
  default exact-RUP groups this is identical; a SAT group can diverge.  This is a
  search-completeness approximation, not a soundness issue (a group only enters
  the splice after `exact_RUP`).
- **`find_bracket` budgets.** The recovery-period `find_bracket` uses deterministic
  node budgets (not the Python wall-clock `--time 8`), consistent with the rest of
  the C++ fitter (M5 P2.2 determinism).
- **Item 6** (`probe_terminal_split.py`) is not ported (see §6).

## Sign-off

H4 (the material gap) plus the §3 completeness gaps Booth discovery/screening,
`row_pairs`, `recover_compressors`, and recovery `find_bracket` are now ported,
parity-checked and wired into the C++ chain; the A rejection behaviour and all
prior golden/differential gates are preserved.  `probe_terminal_split.py` remains
unported (non-default path).
