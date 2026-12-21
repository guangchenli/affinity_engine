# M5 P2 status — port the search and stand up the hybrid proof chain

Branch: `guangchenli/m5-p2` (this worktree). Base: `docs/M5-plan.md` P2 /
P2.1 / P2.2, the P1 deliverable (`docs/M5-P1-status.md`, `cpp/`, `cpp/include/
affinity_engine/`) and the maintainer decision of 2026-12-21 to implement the
"modification parts" without re-running the full P0/G1 remeasurement.

## 1. What changed

### 1.1 C++ carry-search core (`affinity_engine::detail::search`)

New internal module `cpp/include/affinity_engine/detail/search.hpp` +
`cpp/src/search.cpp` + `cpp/src/search_edges.cpp`, ported from
`search/carry_edges.py`, `check_terminal.py`, `carry_refine.py`,
`carry_sampling.py` and `cofactor.py`:

- **Frontier linear algebra** — `Row`, `linear`, `lin_offset`, `bounds`,
  `delta`, `Carry::from_record` / `to_json`, exactly matching Python's term
  folding (including the `-1` constant sentinel and complemented literals).
- **Beam rewriter** — `Rewriter{limit, recheck}` reproduces Python's integer
  beam search (`rank`, the `heapq.nsmallest` orders, `max_scale` divisibility)
  and its truth-table replay (`peel_miter.table`) with `table_mask`, evaluated
  iteratively so deep multiplier cones do not recurse.
- **Packing / local threshold** — `pack` + `local_threshold` rebuild the
  comparison root exactly as `certify_sparse_carry.pack` / `carry_edges.py`.
- **Carry-edge integer replay** — `edge_range` computes
  `T = L_a + W − D·L_b`, `D = 2^(b−a)` and the plan's criterion
  `0 ≤ T < (width_b+1)·D − width_a` (`arithmetic_lower`/`arithmetic_upper`).
  `run_edge` tries the lower (`T ≥ 0`) and upper (`T < lim`) claims per side,
  rewrites with the beam when the raw bounds do not suffice, and falls back to a
  CaDiCaL query + `screen_rup.py` RUP check only when the arithmetic screen fails.
- **Solver driver** — `run_solver` forks CaDiCaL with a conflict cap, a
  wall-clock hang guard, the 512 MiB LRAT retry, the RUP screen and `zstd`.
- **Terminal** — `select_terminal` mirrors `check_terminal.py`'s
  `width==0 ∧ 0 ≤ k−cut < 13`, cut-descending, ≤3 selection.
- **Sampling** — `special_vectors` and `make_points` (`carry_sampling.py`).
  The special vectors and the batch shape are exact; the random tail uses
  `<random>` rather than `random.Random`, so the two seeds do **not** produce the
  same sequence (recorded, per M5 P1.1).
- **Cofactor / transfer** — `build_cofactor` (prefix-preserving) and
  `build_query` (`good ∧ (origPO ⊕ cofPO)`), from `cofactor.py` /
  `transfer_check.py`.
- **Frontier artefacts** — `load_affine_banks` reads the two aggregates
  `affine.jsonl` then `affine-four.jsonl` (the `AFFINE_BANKS` order), and
  `load_weighted_frontier` reads the `after` columns.
- Public library API is unchanged; only `detail/` grows. `Json` gained an
  integer-exact `Real` node (`parse_json(text, allow_real=true)`) so the search
  summary's wall-clock fields can be read without a `double` round-trip; the
  strict default still rejects fractional numbers for specifications.

### 1.2 `ae-carry` driver and hybrid runner

- `cpp/tools/ae_carry.cpp` (+ `AffinityEngine::` build) runs the C++ carry search
  and terminal over a Python-built frontier and writes the **existing** boundary
  schema — `edges/index.json`, `tail/index.json`, `terminal/result.json` and the
  per-edge/per-terminal `receipt.json`. `prepare_lean.py`, `receipt_route.py`,
  `emit_*` and the Lean checker read it unchanged.
- `scripts/run_hybrid.py` is the end-to-end entry point:
  `run_raw_frontier.py` → affine-bank aggregation → `run_carry_discovery.py` →
  `ae-carry` → `prepare_lean.py` → `lean_build_graph.py`.

### 1.3 Golden differential

- `cpp/tests/gen_search_oracles.py` emits `tests/schema/golden/search_edge.json`
  from the **Python** reference; `cpp/tests/search_golden.cpp` (`affinity-search-
  golden`, CTest `golden_search`) replays it and `tests/schema/test_cpp_search_
  golden.py` runs both the oracle-sync check and the binary from `unittest`.

## 2. P2.1 checkpoints

| Checkpoint | This cut |
| --- | --- |
| AIG → CNF | C++ `aig::dimacs` / `cone` (P1) consumed by every edge/terminal query; literal `l → (l>>1)+1`, odd negative, `-1` unit, root unit. |
| Frontier → affine rules | `load_affine_banks` reads only the two aggregates in order; receipts carry positional rule ids the emitters replay against the same banks. |
| Samples → candidates | Candidate **fitting** (LP/MILP/OMP) stays Python (`run_carry_discovery.py`) behind the frozen roster — the SciPy/HiGHS selection of P1.1 is not yet linked in C++. Sampling helpers are ported for later use. |
| Candidates → carry edges | C++ `run_edge`: `delta`, `bounds`, the criterion `0 ≤ T < (width_b+1)·D − width_a`, beam rewrite + integer replay (`recheck`), then SAT/RUP when needed. |
| Carry → terminal | C++ `select_terminal` + window build + CaDiCaL/RUP; emits the `terminal/result.json` the Lean route reads. |

The **carry-edge criterion** is exercised directly in the golden (`edges`
oracle records `limit`, `bounds`, `arithmetic_lower`, `arithmetic_upper`).

## 3. P2.2 parameter vs resource separation

- **Algorithm parameters** are explicit and recorded per run: `--max-window`
  (predecessor span, default 13), `--beam` (rewriter width, default 16),
  `limit` `depth=35 actions=72 max_scale=2·D`, `--conflicts` (5000 000),
  `--seconds`. The rewriter tie order is total (`(−gain, rule id, factor)`;
  state ties `(rank, sorted row)`) so `Rewriter.limit` is deterministic **across
  languages** — pinned by the golden's deep, tie-prone traces.
- **Run resources** are separate: `--jobs 1`, single CPU
  (`AFFINITY_ENGINE_CPUS=1`, no `taskset`). The frontier's Python front end is
  pinned with `OPENBLAS/OMP/MKL_NUM_THREADS=1` by `run_carry_discovery.py`.

## 4. Verification performed (this worktree)

Single core throughout: `cmake --build build -j1`, `AFFINITY_ENGINE_CPUS=1`, no
`--jobs > 1`.

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
  -DAFFINITY_ENGINE_BUILD_TESTS=ON -DAFFINITY_ENGINE_BUILD_TOOLS=ON
cmake --build build -j1
( cd build && ctest --output-on-failure )                       # 5/5 (incl. golden_search)
PYTHONPATH=search python3 -m unittest discover -s tests/schema -v  # 128 OK, 3 skipped
```

With a Lean toolchain reachable the whole suite is clean too:

```bash
PAC_SAT_LEAN_DIR="$DEV/toolchain" LEAN=/usr/bin/lean \
  PYTHONPATH=search python3 -m unittest discover -s tests -v       # 553 OK, 40 skipped
```

(The bundled `toolchain/` in this worktree is not built (mathlib), so without
`PAC_SAT_LEAN_DIR` the Lean-dependent tests skip; the conditional/signed
scenario-B audits need `LEAN` to be an absolute path — `LEAN=lean` resolves to
`$PWD/lean` and fails, which is a harness quirk, not a P2 change. With
`LEAN=/usr/bin/lean` the scenario-B theorem audits pass.)

The golden differential pins `linear`/`bounds`/`offset`, `delta` +
`edge_range` (the criterion), the beam `limit` reduced row **and trace** (four
bare cases plus six seeded multi-step tie-prone traces), terminal selection,
`special_vectors`/`make_points`, and `build_cofactor`/`build_query`.

### 4.1 Hybrid chain audited end to end

Four representative branches were run through `scripts/run_hybrid.py` and the
independent Lean checker returned `independently_audited=true`:

| Case | Request | Theorem | Result |
| --- | --- | --- | --- |
| `fixed_bits/and-4x3-a0fixed` | fixed simple 4×3, bit 5 | `AffinityEngine.End2End.mult` | audited |
| `unsigned_mult_partial_out/simple-area-p8` | simple 32×32, bit 8 | `.mult` | audited |
| `signed_multipliers/signed-genmul_4x4_signed` | signed 4×4, bit 7 | `.mult` | audited |
| `mac/mac-u-2x3-c4` | unsigned MAC 2×3 + C4, bit 5 | `.mac` | audited |

Representative command (32×32):

```bash
PYTHONPATH=search python3 scripts/run_hybrid.py \
  examples/unsigned_mult_partial_out/simple-area-p8.aig \
  --out /tmp/hybridp8 --solver /usr/bin/cadical \
  --a-width 32 --b-width 32 --product-bit 8 --model simple --seconds 8 \
  --lean-path "$PWD/lean-foundation" \
  --lean-path "$DEV/toolchain/.lake/build/lib/lean" <packages...>
# -> hybrid chain audited: AffinityEngine.End2End.mult
```

The fixed case is also the smallest end-to-end: the whole chain (C++ edges +
terminal → `prepare_lean.py` → Lean kernel) completes in ~48 s; the 32×32 case
takes ~2.5 min wall (single core).

## 5. Assumptions recorded (uncertain points)

1. **Frontier front end stays Python.** `run_raw_frontier.py` (AIG signatures,
   Booth splice, repairs, column peel) and the LP/MILP/OMP candidate fitting are
   not yet ported; the SciPy/HiGHS layer of P1.1 is the blocker. The hybrid
   shares the frontier with a Python run, so both back ends can be paired on the
   same frozen inputs (P2.1 differential).
2. **Carry-group recovery is not ported.** `carry_groups` /
   `recover_group_expression` (`carry_edges.py`) need least-squares (Eigen/
   LAPACKE); the C++ `run_edge` uses the pure-integer beam `limit` path. When
   Python would have resolved an edge through a recognized carry group, C++ may
   instead fall through to a SAT/RUP query. The proof stays valid; the edge set
   may differ from the Python run.
3. **Invalid bank rules are not selectable.** The bank aggregates contain rules
   whose `leaves` do not cut their row's cone (e.g. an augmented repair rule
   referencing a signal beyond its recorded boundary). Python avoids them via
   the group path; C++ `Rewriter(banks, n, gates)` drops any rule whose local
   identity is not verifiable over its own leaves, keeping the bank indices so
   the recorded trace still resolves in the emitters. This is why the 32×32 case
   first failed and then closed.
4. **Terminal / tail only.** This cut emits `edges`, a reflected `tail` index
   (the early-terminal path of `run_search.py`, `connect_edges=False`) and
   `terminal`. Endpoint refinement (`carry_refine.py`) and recovery
   (`carry_recovery.py`) are not ported; a case that needs the deferred final
   edge or endpoint refinement will not close.
5. **No full L2 differential or E negatives yet.** The first cut delivers the
   fast/representative cases above, not the 339×2 full remeasurement (maintainer
   decision). The flipped-literal negative examples (M5 plan P2 deliverable) are
   not added.
6. **`-1` is handled specially in `recheck`**, matching Python's
   `None if l == -1 else table(...)` constant term.

## 6. Deferred to P4 / later

- Porting the frontier builder and the LP/MILP candidate layer (needs Eigen /
   LAPACKE / HiGHS).
- `carry_groups` / `recover_group_expression`, endpoint refinement and recovery.
- A frozen C++↔Python edge-set differential, and the E flipped-literal negatives
  with re-certification rejection.
- Installing `ae-carry` (it is a driver, not part of the public library).
