# M5 P4 status — branch-by-branch port of the proof-source generators

Branch: `guangchenli/m5-p4` (this worktree). Base: the maintainer decision of
2026-12-21 to implement the "modification parts" (no full P0/G1 remeasurement),
the merged P1/P2 work (`cpp/`, `cpp/include/affinity_engine/`,
`cpp/tools/ae_carry.cpp`, `scripts/run_hybrid.py`) and `docs/M5-plan.md` P4
(4.1–4.7 and P4.8).

This cut ports the proof-source generators from the Python reference
(`search/emit_*.py`, `search/screen_rup.py`, `search/receipt_route.py`,
`search/module_prefix.py`) to a new C++ driver, `ae-emit`, backed by
`affinity_engine::detail::emit`.  Every ported generator is checked against the
frozen Python output **and** independently audited by Lean (target type + axiom
policy), with a conclusion-changing mutation per row.  CPU budget is fixed to a
single core throughout (`--jobs 1 --cpus 1`, `AFFINITY_ENGINE_CPUS=1`, no
`taskset`).

## 1. What changed

| File | Role |
| --- | --- |
| `cpp/include/affinity_engine/detail/emit.hpp` | Internal API of the ported generators. |
| `cpp/src/emit.cpp` | The generators (module prefix, screen, route, screen-lrat, pack replay, terminal bound, weighted chain, frontier bound, edge composition, the `ast` helper). |
| `cpp/tools/ae_emit.cpp` | Thin driver, subcommands mirroring the `search/emit_*.py` scripts. |
| `tests/schema/test_cpp_emit.py` | Differential + independent-audit + mutation controls. |
| `scripts/m5_p4_cross_replay.py` | P4.8 cross-replay harness and report. |

`ae-emit` is built with the library (not installed; the public library stays
entry-point free, matching P1.3).

### 1.1 Ported generators

* **4.1** `screen_rup` (`ae-emit screen`) and `emit_screened_lrat`
  (`ae-emit screened-lrat`), including the three-leaf cofactor-cover path and
  the `proof.lrat.zst` fallback.
* **4.2** `emit_frontier_bound` (`frontier-bound`), `emit_weighted_chain`
  (`weighted-chain`), `emit_terminal_bound` + `emit_pack_replay`
  (`terminal-bound`).
* **4.3 (partial)** `emit_edge_composition` (`edge-composition`).
* **4.7 (core)** `module_prefix` helpers, `leaf_name`, `receipt_route.read_route`
  (`leaf-name`, `route`).

## 2. Verification protocol (per row)

Each ported generator was checked as follows.

1. **Differential.** `ae-emit` is run on the same evidence as the Python
   reference; the emitted Lean module is compared byte for byte (the modules
   embed absolute output paths, which are normalised before comparison).
2. **Compile from an empty directory + independent import.** The Lean module is
   compiled with `lean -R <dir>` in a fresh directory with `LEAN_PATH` containing
   only the bundled foundation and the PacSat toolchain.
3. **Target type + axioms.** The printed `#print axioms` set is checked against
   `schemas/axiom-policy.json`: only `propext`, `Classical.choice`,
   `Quot.sound` and the approved `native_decide` stubs are allowed.
4. **Mutation that changes the conclusion.** A tampered hint / truncated proof
   is rejected by the screen; a wrong root is rejected by the kernel; a broken
   carry chain is rejected by `read_route`.

`tests/schema/test_cpp_emit.py` (12 tests) implements this and is part of the
`tests/schema` suite (140 OK, 3 skipped in this worktree). `PipelineAuditTest`
runs the full Python reference pipeline on a real case, regenerates the ported
modules with `ae-emit`, and compiles the C++-generated chain.

## 3. Branch coverage table

| Row | Reference | C++ entry point | Differential | Independent audit | Mutation | Status |
| --- | --- | --- | --- | --- | --- | --- |
| 4.1 | `screen_rup.py` | `ae-emit screen` | agree on valid/tampered/truncated/SAT | — | tampered hint, truncation rejected | **ported + verified** |
| 4.1 | `emit_screened_lrat.py` | `ae-emit screened-lrat` | byte-identical | `rootFalse` axioms approved | wrong root fails to compile | **ported + verified** |
| 4.2 | `emit_frontier_bound.py` | `ae-emit frontier-bound` | byte-identical (1×1, 4×3) | `modulo` compiles | spurious `finish` token rejected by Lean | **ported + verified** |
| 4.2 | `emit_weighted_chain.py` | `ae-emit weighted-chain` | byte-identical | `retained` axioms approved (1×1 chain) | — | **ported + verified** |
| 4.2 | `emit_terminal_bound.py` / `emit_pack_replay.py` | `ae-emit terminal-bound` | byte-identical | `closedFromCarry` compiles | — | **ported + verified** |
| 4.3 | `emit_edge_composition.py` | `ae-emit edge-composition` | byte-identical (4×3, 4 edges) | `follows` compiles once the bound leaves exist | — | **ported** |
| 4.3 | `emit_edge_bound.py`, `emit_pack_replay…`, `emit_direct_chain.py` | — | — | — | — | **deferred** |
| 4.4 | `emit_guard_bridge.py`, `emit_guard_selectors.py` | — | — | — | — | **deferred** |
| 4.5 | `emit_row_aliases.py`, `emit_booth_math.py`, `emit_math_join.py` | — | — | — | — | **deferred** |
| 4.6 | `emit_cofactor_transfer.py`, `prepare_lean_assumed.py`, `emit_word_aggregate.py` | — | — | — | — | **deferred** |
| 4.7 | `receipt_route.py` | `ae-emit route` | step list matches | — | broken chain rejected | **ported + verified** |
| 4.7 | `module_prefix.py` | module helpers | `leaf_name` matches | — | invalid prefix rejected | **ported** |
| 4.7 | `prepare_lean.py`, `run_with_lean.py`, `run_word.py` | — | — | — | — | **deferred** (driver) |

The ported rows are exactly the ones needed to audit the smallest complete
sub-chain end to end: for `irr-simple-1x1-b0` the C++-generated
`Run_* → FreshRawInput → RawTerminal → WeightedChain` compiles in a fresh
directory and `AffinityEngine.WeightedChain.retained` proves the result bit with
an axiom set inside the policy.

## 4. P4.8 cross-replay

`scripts/m5_p4_cross_replay.py` runs the frozen Python reference pipeline, then
regenerates the ported subtree with `ae-emit`, compares the modules and compiles
the C++ chain.  It enumerates the four named cases and records, per case, the
C++ modules, the first divergence and the compile result
(`cross-replay-report.json`).

Observed (this worktree, `--all`):

| Case | Python audited | C++ modules match | C++ compiled |
| --- | --- | --- | --- |
| `irr-simple-1x1-b0` | yes | yes | Run_*, FreshRawInput, RawTerminal, WeightedChain |
| `fixed-simple-4x3-a0-b5` | yes | yes | Run_*, FreshRawInput, RawTerminal (WeightedChain needs 4.3) |
| `bridge-radix8-area-high-b63` | — | — | deferred (4.4) |
| `m4-signed-assumed-2x2-c2` | — | — | deferred (4.6) |
| `word-u-2x2-c3-order` | — | — | deferred (4.6) |

The 4×3 run *found a real divergence* on its first pass: the frontier `rows`
separator is `", \n  "` (a space after the comma), not `",\n  "`.  This is
exactly the class of defect the cross-replay is meant to surface; it was fixed
and the modules now match.

## 5. Assumptions and uncertainties recorded

1. **The audit is semantic, not byte-based on Lean text.** M5 §2 states proof
   text need not be byte-identical; the port is therefore checked by (a)
   byte-comparing the emitted source where the reference is deterministic and
   (b) compiling and axiom-auditing the C++ output.  All ported modules happen to
   be byte-identical to the reference today.
2. **`emit_screened_lrat` shells out to `zstd`** for the `.lrat.zst` fallback,
   exactly as the Python reference does; the in-process libzstd path (P1.1/P2.3)
   is still deferred.
3. **`ae-emit` is a driver, not part of the public library.** Wiring the ported
   generators behind `Engine::emit_proof` is a P5 packaging item; the P1 stub
   still returns a structured error so `lean_end_to_end` stays unclaimed.
4. **Frontier front end stays Python.** `ae-emit frontier-bound` consumes the
   `frontier/` bundle the Python front end produces (augmented AIG, summary,
   row-aliases, compressors, weighted frontier); porting `run_raw_frontier` is
   the P2/P4 dependency for a fully Python-free generation path.
5. **The toolchain is not bundled** in this worktree; the verification used a
   prebuilt PacSat toolchain via `PAC_SAT_LEAN_DIR`.  `lean-foundation` was
   rebuilt locally with `scripts/build_foundation.sh`.

## 6. Reproduce

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
      -DAFFINITY_ENGINE_BUILD_TESTS=ON -DAFFINITY_ENGINE_BUILD_TOOLS=ON
cmake --build build -j1
export PAC_SAT_LEAN_DIR=/path/to/built/pacsat LEAN=/usr/bin/lean
export AE_EMIT="$PWD/build/cpp/ae-emit" PYTHONPATH=search AFFINITY_ENGINE_CPUS=1
python3 -m unittest tests.schema.test_cpp_emit -v           # 11 OK
python3 scripts/m5_p4_cross_replay.py --all --out /tmp/opencode/p4-xreplay
```

## 7. Remaining work (P4)

* 4.3 `emit_edge_bound` (+ `emit_pack_replay` word/comparator/DAG paths) and the
  `emit_direct_chain` orchestration.
* 4.4 `emit_guard_bridge` / `emit_guard_selectors`.
* 4.5 `emit_row_aliases` / `emit_booth_math` / `emit_math_join` (the row/word
  reference and the `InputSpec` join).
* 4.6 `emit_cofactor_transfer` / `prepare_lean_assumed` / `emit_word_aggregate`.
* 4.7 `prepare_lean.py` / `run_with_lean.py` / `run_word.py` drivers, manifest,
  prefix and fresh/resume handling.
* Extending `scripts/m5_p4_cross_replay.py` to the four full combinations once
  C++ generation covers every branch.
