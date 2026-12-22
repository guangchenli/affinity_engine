# M5 H status — endpoint refinement and carry-group recovery port

Branch: `guangchenli/m5-recovery` (this worktree). Base: `docs/M5-plan.md` P2 /
P2.1 (the "进位→terminal" and endpoint-refinement items), the P1 deliverable
(`cpp/`, `cpp/include/affinity_engine/`) and the maintainer decision of
2026-12-21 to implement the "modification parts" without re-running the full
P0/G1 remeasurement.

This cut ports the deferred search refinements to C++:
`search/carry_refine.py` (endpoint refinement: guard implication + predecessor
constraints), `search/carry_recovery.py` (split and recovery) and the carry-group
recovery of `search/carry_edges.py` (`carry_groups` + `recover_group_expression`,
including its deterministic integer least-squares fit).  The Python evidence
bundles are used as input for development and for the differential.  CPU budget
is a single core throughout (`--jobs 1`, `AFFINITY_ENGINE_CPUS` unset, no
`taskset`).

## 1. What changed

### 1.1 Files

| File | Role |
| --- | --- |
| `cpp/include/affinity_engine/detail/search.hpp` | New internal API: `conjunction_leaves`, `carry_groups`, `recover_group_expression`, `SampleSet`/`sampled`/`scores`/`score_mask`, `implied`/`substitute`/`guard_cubes`, the `Refiner` class, `run_endpoint_refinement` and the recovery helpers `merge_receipts`/`probe_cuts`/`relax_exact_candidates`. |
| `cpp/src/search_groups.cpp` | `carry_edges.conjunction_leaves`, `carry_groups`, the deterministic `sampled`/`scores` and the integer least-squares `recover_group_expression`. |
| `cpp/src/search_refine.cpp` | `carry_refine.implied`/`substitute`/`cubes` and the full `Refiner` (`solve`, `shrink`, `range`, `equality`, `correction`, `check_endpoint`, `bridge`) plus the `run_endpoint_refinement` driver. |
| `cpp/src/search_recovery.cpp` | `carry_recovery.merge_receipts`/`probe_cuts`/`relax_exact_candidates`. |
| `cpp/src/search.cpp` | `Rewriter::span` (the LP-free integer trace search) and the `table_mask` literal-polarity fix (see §1.4). |
| `cpp/src/search_edges.cpp` | `run_edge` now tries the recognized carry group first and, when a query stalls, the `try_carry_cofactors` / `gate_cofactors` split. |
| `cpp/src/run.cpp` | Edge eligibility now uses `carry_groups` (window up to `MAX_GROUP_WINDOW`), and the pass runs endpoint refinement before the tail index and terminal check (`--refine`, `--exclude-cut`, `--allow-relaxed-window`). |
| `cpp/tools/ae_carry.cpp` | New flags `--jobs`, `--allow-relaxed-window`, `--refine`, `--refine-attempts`, `--refine-samples`, `--prefer-short-chain`, `--exclude-cut`. |
| `cpp/tests/gen_search_oracles.py` + `cpp/tests/search_golden.cpp` + `tests/schema/golden/search_edge.json` | New golden sections for `conjunction_leaves`, `implied`, `substitute`, `guard_cubes`, `probe_cuts` and `relax_exact_candidates`. |

### 1.2 `carry_groups` + `recover_group_expression` (least-squares)

`carry_groups` follows complemented carry outputs across reassociated groups of
propagate operands (`conjunction_leaves` expands the AND cone and stops at
complemented edges); the memoized `walk` reproduces Python's ordering exactly
(operand order matters, because it fixes the pair→weight correspondence in the
fit).  `recover_group_expression` reproduces the deterministic fit:

- `D = 2^{len(pairs)}`, 4096 deterministic samples, the design matrix
  `[1, u_i+v_i, ...]` and the target `scores(initial) + c_in - D*c_out`;
- the integer least-squares coefficients via **Eigen** (`jacobiSvd`, `ComputeThin`
  U/V), rounded with **half-to-even** to match NumPy's `np.rint`;
- the weights must be exactly the alternating negative bit weights
  `{-(1<<k)}`, and the integer fit is replayed exactly over every sample before
  the row is proposed;
- `Rewriter::span` finds the integer rule trace from `initial` to the proposed
  row.

### 1.3 `carry_refine` (guard implication + predecessor constraints)

The `Refiner` is a faithful port of `carry_refine.py`.  The four deterministic
helpers (`implied`, `substitute`, `cubes`, and the beam `shrink`) are pinned by
the golden.  `bridge` proves the coarse lower/upper range of `delta(source,dst)`,
then per side learns guard cubes from the samples, proves the **guard
implication** (`root ∧ ¬c` is UNSAT, i.e. the endpoint root implies the learned
cube `c`) and walks the **predecessor chain** with `correction`/`equality`, which
constrains each intermediate quotient boundary.  Every method writes the same
receipt layout as the Python reference (`coarse-lower`, `coarse-upper`,
`lower-endpoint`/`upper-endpoint`, `status.json`, `implies_guard`,
`direct-remainder`, nested `inner/coarse` and `endpoint.json`), so the Python
`prepare_lean.py`, `emit_guard_bridge.py` and `receipt_route.py` consumers read
it unchanged.

### 1.4 A correctness fix: truth-table literal polarity

The ported `table_mask` (used by `rule_locally_valid`, `recheck` and
`Rewriter`) evaluated a gate's fanin literal without applying the **edge
polarity**, so every locally valid affine rule was rejected (the augmented repair
rules were dropped as expected, but so were all selectable rules).  After the
fix the C++ `Rewriter` selects the same rules as Python.  The search oracle
already exercised the beam trace, but not the rule *selection*; the fix is
included here because it is what lets `run_edge` use the local identity bank.

### 1.5 `carry_recovery` helpers

`merge_receipts` unions the checked edges, tail and endpoint states (and appends
the endpoint attempts to `refinements_and_tail_edges`), `probe_cuts` picks the
next column cuts to bracket, and `relax_exact_candidates` widens a deep exact
candidate into a width-one interval (`offset + min(0, coefficient)`,
`bracket_only`, `relaxed_from_exact`).  The full recovery *loop* and the LP
bracket fitter stay in Python (§5).

## 2. Thresholds, scaling, rule numbers and evidence references

Recorded so the receipts remain replayable and no threshold is silently widened:

- **Windows** — `MAX_EDGE_WINDOW = 13`, `MAX_REFINEMENT_WINDOW = 16`,
  `MAX_GROUP_WINDOW = 3 * 16 = 48` (`search/carry_edges.py:31-33`).  Group edges
  are eligible up to `MAX_GROUP_WINDOW`; a relaxed unit interval widens the plain
  window to `max(--max-window, 16)`.
- **Carry-edge criterion** — `0 <= T < (width_b + 1)·D - width_a` with
  `D = 2^(b-a)`, `T = L_a + W - D·L_b` (M5-plan P2.1).  Unchanged from P2.
- **Rewriter** — `limit(depth=35, actions=72, max_scale=2·D)` for edges and
  `limit(width=beam, depth=40, max_scale=2·P)` for refinement; the deterministic
  tie order is `(-gain, rule id, factor)` then `(rank, row)`.
- **Span scaling** — the Python LP returns floating coefficients that are
  approximated with `limit_denominator(16)` and scaled by their common
  denominator (`scale = lcm(denominators) <= 16`); the C++ port keeps the same
  `scale <= 16` gate and replays the integer trace with `Rewriter::recheck`.
- **Rule numbers** — receipts store the *positional* rule ids of the
  `affine.jsonl` then `affine-four.jsonl` banks (`load_affine_banks`, the
  `AFFINE_BANKS` order).  `recover_group_expression` and the beam traces write
  these ids; the Lean emitters replay against the same two aggregates.
- **Refinement samples** — `--samples` (default 65536) for the coarse/endpoint
  `sampled(...)`; 4096 for the group fit (fixed, `carry_edges.py:135`).
- **SAT budget** — `--conflicts` (default 5000000) with the 600 s single-query
  hang guard, the 512 MiB LRAT retry, `--seconds` per query, endpoint queries at
  64 MiB and terminal/cofactor at 32/48 MiB, exactly as `carry_edges.py`.

## 3. Guard-gated equalities are never unconditional rewrites

An equality edge proved by `equality` is a statement `value == trigger`; the
refiner only uses it under a learned guard.  The SAT query asserts
`endpoint_root ∧ ¬c`, i.e. **the endpoint root implies the guard `c`**, and both
the query `condition` and the receipt (`guard`, `condition`, `guard_lit`,
`endpoint`, `source`, `dest`, `combined_condition`) record `c` verbatim.  The
`emit_guard_bridge.py` consumer therefore replays the equality only behind
`{assumption}`; a guard-gated equality is never replayed as an unconditional
affine rewrite.

## 4. Verification performed (this worktree)

Single core throughout; every command runs with `--jobs 1` and no `taskset`.

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
  -DAFFINITY_ENGINE_BUILD_TESTS=ON -DAFFINITY_ENGINE_BUILD_TOOLS=ON
cmake --build build -j1
( cd build && ctest --output-on-failure )                       # 8/8 (incl. golden_search)
AE_SEARCH_GOLDEN="$PWD/build/cpp/tests/affinity-search-golden" \
  PYTHONPATH=search python3 -m unittest discover -s tests/schema -v   # 168 OK, 40 skipped
```

The new golden sections (`conjunction_leaves`, `implied`, `substitute`,
`guard_cubes`, `probe_cuts`, `relax_exact_candidates`) are regenerated by
`cpp/tests/gen_search_oracles.py`, replayed by `affinity-search-golden` (CTest
`golden_search`) and kept in sync by `tests/schema/test_cpp_search_golden.py`.

### 4.1 Real Lean audits of the C++ search evidence

The C++ search, the unchanged Python `prepare_lean.py` and the independent Lean
checker were run end to end; the audit index reports
`independently_audited = true`:

| Case | Request | Theorem | Result |
| --- | --- | --- | --- |
| `fixed_bits/and-4x3-a0fixed` | fixed simple 4×3, bit 5 | `AffinityEngine.End2End.mult` | audited (~44 s) |
| `unsigned_mult_partial_out/simple-area-p8` | simple 32×32, bit 8 | `AffinityEngine.End2End.mult` | audited (~2 min) |

```bash
PYTHONPATH=search python3 scripts/run_hybrid.py \
  examples/unsigned_mult_partial_out/simple-area-p8.aig \
  --out /tmp/m5h_p8 --solver /usr/bin/cadical \
  --a-width 32 --b-width 32 --product-bit 8 --model simple --seconds 8 \
  --lean-path "$PWD/lean-foundation" --lean-path <toolchain + mathlib packages>
# -> hybrid chain audited: AffinityEngine.End2End.mult
```

### 4.2 `bridge-radix8-area-high-b63` differential (endpoint refinement)

The Python frontier + candidate roster was the input for both back ends
(`examples/unsigned_mult_partial_out/radix8-area-high.aig`, 32×32, bit 63,
`--exclude-cut 63`):

```bash
# Python reference stages
AFFINITY_ENGINE_NO_CERT=1 python3 search/carry_edges.py <aig> frontier roster \
  --out py_edges --jobs 1 --seconds 16 --conflicts 5000000 --exclude-cut 63
AFFINITY_ENGINE_NO_CERT=1 python3 search/carry_refine.py <aig> frontier roster \
  py_edges/index.json --out py_endpoint --solver /usr/bin/cadical \
  --checker search/screen_rup.py --prefer-short-chain --seconds 60 --attempts 3
# C++ operator
./build/cpp/ae-carry <aig> --frontier frontier --roster roster --out cpp \
  --solver /usr/bin/cadical --checker "" --seconds 16 --conflicts 5000000 \
  --jobs 1 --exclude-cut 63 --refine --refine-attempts 3 --prefer-short-chain --no-cert
```

Observed:

| Stage | Python | C++ |
| --- | --- | --- |
| `edges` verified | exact 0,1,3,8,9,14,17,20,24,29,30 and interval 33,34,35,36 | same set |
| `edges` stalled gaps | `36→40`, `36→48` unclosed | same |
| `endpoint` attempts | `34→40`, `33→40`, `34→48` unclosed | `36→40`, `35→40`, `34→40` unclosed |
| coarse-lower receipt | `counterexample_to_local_abstraction` (exit 10) | same |
| coarse-upper receipt | `rup_checked` | (not reached; lower fails first, as in Python) |

The refinement candidate lists differ slightly because the two searches pick
different (but equally valid) interval predecessors (`30→34` vs
`30→33→34`); both stop at cut 36, and both refinements are `unclosed` for the
same reason — the coarse lower claim `R >= -1` has a genuine SAT
counterexample at these gaps.  The Python full `run_search.py` closes this case
only through the recovery round (the LP bracket fitter), which is deferred
(§5.2), so the C++ terminal reports `no_exact_carry_in_terminal_window`.

## 5. Assumptions recorded (uncertain points)

1. **Sampling RNG.** `sampled` uses `<random>` (`std::mt19937_64`) rather than
   Python's `random.Random(901735)`, so the guard cubes and the group samples are
   not byte-identical across languages (unchanged from P2).  The refinement is
   still sound: the guard implication and the endpoint root are SAT-proved, and
   the group weights and the integer replay are exact.
2. **`Rewriter::span` is LP-free.** Python's `span` solves `M λ = target` with
   SciPy `linprog` (minimum ℓ1, ~120 non-zero rules for the 17→33 group edge); the
   C++ port is a bounded sparse rational elimination with the same `scale <= 16`
   gate.  It keeps a *particular* exact solution when it converges and otherwise
   returns nullopt, so `run_edge` falls back to the beam + SAT path.  M5 P1.1
   already records the LP (`linalg.lstsq`/`linprog`) as a separate dependency not
   yet linked in C++.  The least-squares *coefficient extraction* (the named
   deliverable) is exact and differentially pinned.
3. **Recovery loop / `find_bracket`.** `merge_receipts`, `probe_cuts` and
   `relax_exact_candidates` are ported; the round loop that re-runs edges on the
   expanded roster and the LP bracket fitter (`find_bracket.py`,
   `run_carry_discovery.py`) stay in Python behind the front end.  A case that
   needs a bracket candidate to reach the terminal therefore still needs the
   Python recovery round (e.g. `radix8_mux-area-high`).
4. **Live-code validation only.** Per the maintainer decision the full P0/G1
   L2/L3 remeasurement is not re-run; this cut delivers the port, the goldens,
   the real Lean audits above and the coupling evidence in §4.2.

## 6. Deferred to a later cut

- The LP `span` (SciPy `linprog`) so the C++ group edges close without the
  beam/SAT fallback.
- The recovery round loop (`carry_recovery.recover`) and `find_bracket.py` /
  `run_carry_discovery.py` in C++.
- A frozen C++↔Python carry-group/refinement golden on a real graph (the current
  differential is the live §4.2 bundle).
