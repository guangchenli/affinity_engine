# M5 P4b status — carry-edge bounds and the guard bridge

Branch: `guangchenli/m5-p4b` (this worktree). Base: `480e161` (the M5 P4 cut
`guangchenli/m5-p4`, which already ported 4.1, 4.2 and the 4.3/4.7 core).  This
cut continues the branch-by-branch port of `docs/M5-plan.md` §P4.

It ports, at the same protocol as the base (byte-for-byte differential against
the frozen Python emitter + compile from an empty directory + independent Lean
import + target type / axiom policy + a conclusion-changing mutation per row):

* **4.3** `emit_edge_bound` (`ae-emit edge-bound`), the `emit_pack_replay`
  word/comparator/DAG paths and the `emit_direct_chain` orchestration
  (`ae-emit direct-chain`).
* **4.4** `emit_guard_selectors` (`ae-emit guard-selectors`) and
  `emit_guard_bridge` (`ae-emit guard-bridge`).

It also fixes a latent defect in the already-ported 4.2 generators: every
``2^k`` factor was emitted through a 64-bit ``1LL << k`` shift, which silently
overflowed for the bridge case (result bit 63, product width 64).  Those now use
exact GMP rendering, so the bridge modules are byte-identical to the reference
and the whole chain compiles.

CPU budget is fixed to a single core throughout (`--jobs 1 --cpus 1`,
`AFFINITY_ENGINE_CPUS=1`, no `taskset`).

## 1. What changed

| File | Role |
| --- | --- |
| `cpp/include/affinity_engine/detail/emit.hpp` | Declarations for `emit_edge_bound`, `emit_direct_chain`, `emit_guard_selectors`, `emit_guard_bridge`. |
| `cpp/src/emit.cpp` | The new generators (`truth_table`, budget-exact `ast_nomemo`, `dag_cone`, `resolve_rule_table`, `emit_edge_bound`, `emit_direct_chain`, `emit_guard_selectors`, `emit_guard_bridge`) plus the exact-`2^k` fix in the 4.2 generators. |
| `cpp/tools/ae_emit.cpp` | New subcommands `edge-bound`, `direct-chain`, `guard-selectors`, `guard-bridge`. |
| `tests/schema/test_cpp_emit.py` | `EdgeBoundAuditTest` (4.3) and the run-gated `GuardBridgeAuditTest` (4.4). |
| `scripts/m5_p4_cross_replay.py` | Prefix-aware C++ regeneration of the edge/guard subtree; the bridge case is now reported as ported. |

## 2. Verification protocol (per row)

1. **Differential.** `ae-emit` is run on the same evidence as the Python
   reference and the emitted module is compared byte for byte (absolute output
   paths are normalised before comparison; the evidence paths stay identical).
2. **Compile from an empty directory + independent import.** The C++-generated
   subtree is compiled with `lean -R <out>` against the bundled foundation and
   PacSat toolchain, in dependency order.
3. **Target type + axioms.** The printed `#print axioms` set is checked against
   `schemas/axiom-policy.json` (only `propext`, `Classical.choice`,
   `Quot.sound` and the approved `native_decide` stubs).
4. **Mutation that changes the conclusion.** A mutated edge bound is rejected by
   the kernel.

## 3. Branch coverage table

| Row | Reference | C++ entry point | Differential | Independent audit | Mutation | Status |
| --- | --- | --- | --- | --- | --- | --- |
| 4.3 | `emit_edge_bound.py` (reflected, `arithmetic_screen_checked`) | `ae-emit edge-bound` / `direct-chain` | byte-identical (4×3: 12 modules) | `bound` axioms approved; full 4×3 `retained` compiles | mutated `bound` statement rejected by Lean | **ported + verified** |
| 4.3 | `emit_edge_bound.py` (typed, `rup_checked`) | `ae-emit direct-chain` | byte-identical (bridge: 33 `Checked*`, 8 `Bound_`, 12 `Select_*`) | full bridge `retained` compiles, `independently_audited=true` | — | **ported + verified** |
| 4.3 | `emit_pack_replay.py` word path | inside `emit_edge_bound` | byte-identical (bridge `packReplay`) | `wordCertificate`/`certValue` compile | — | **ported + verified** |
| 4.3 | `emit_direct_chain.py` | `ae-emit direct-chain` | byte-identical (4×3 and bridge) | composed `CheckedEdge_*` compile | — | **ported + verified** |
| 4.4 | `emit_guard_selectors.py` | `ae-emit guard-selectors` | byte-identical (bridge `Select_*`) | compiled against the reference tree | — | **ported + verified** |
| 4.4 | `emit_guard_bridge.py` | `ae-emit guard-bridge` | byte-identical (`GuardBridge_try6_54_63`) | compiled; reference chain `independently_audited=true` | — | **ported + verified** |
| 4.5 | `emit_row_aliases.py`, `emit_booth_math.py`, `emit_math_join.py` | — | — | — | — | **deferred** (needs P2 front end) |
| 4.6 | `emit_cofactor_transfer.py`, `prepare_lean_assumed.py`, `emit_word_aggregate.py` | — | — | — | — | **deferred** (needs P2 front end) |
| 4.7 | `prepare_lean.py`, `run_with_lean.py`, `run_word.py` | — | — | — | — | **deferred** (drivers) |

### 3.1 `emit_edge_bound` sub-path coverage

The available evidence exercises these sub-paths of the ported generator:

* **reflected** (`arithmetic_screen_checked`): 4×3 (all eight leaves).
* **typed word-certificate** (`rup_checked`, `wordCertificate` + `packReplay`):
  bridge edge bounds (14 modules) and the guard-selector leaves (12 modules).
* **typed finite-threshold** (`def finite`): three bridge edge bounds.
* **bind-only** (`decide`-interpreted leaves): the guard-selector leaves.

Two sub-paths are implemented but **not exercised** by evidence reachable
without the P2 front end, so they are unverified: the **comparator chain**
(`def w0` / `appendLT` / `appendEQ`) and the **shared-DAG** `DagRel` rows.  They
are only reached by a `reduced`/`pack` whose word pins exceed the finite /
`<=15`-pin binds and by heavily reconvergent rule cones respectively.

## 4. P4.8 cross-replay

`scripts/m5_p4_cross_replay.py` runs the frozen Python reference pipeline, then
regenerates the ported subtree with `ae-emit` (including the per-edge LRAT
leaves, the per-edge typed bounds, the guard selectors, the endpoint-refinement
bounds and the composed bridge), compares every module and compiles the
C++-generated chain.

Observed (this worktree):

| Case | Python audited | C++ modules match | C++ compiled |
| --- | --- | --- | --- |
| `irr-simple-1x1-b0` | yes | yes | `Run_*`, `FreshRawInput`, `RawTerminal`, `WeightedChain` |
| `fixed-simple-4x3-a0-b5` | yes | yes (16 modules) | full chain incl. 12 `Checked*`, `WeightedChain` |
| `bridge-radix8-area-high-b63` | yes | yes (64 modules) | full chain incl. `GuardBridge_try6_54_63`, `WeightedChain` (130 modules) |
| `m4-signed-assumed-2x2-c2` | — | — | deferred (4.6) |
| `word-u-2x2-c3-order` | — | — | deferred (4.6) |

The bridge regeneration surfaced two real defects that the smaller cases could
not: the ≥63-bit `1LL << k` overflow (fixed) and the `wordCertificate` `bound`
statement using the bind-only form (fixed).  This is exactly the class of defect
the cross-replay exists to surface.

## 5. Assumptions and uncertainties recorded

1. **`libaffinity_engine` / `ae-emit` reuses the prebuilt toolchain.**  The
   bundled `toolchain/` is not built in this worktree; verification used
   `PAC_SAT_LEAN_DIR=/home/phil/development/affinity_engine/toolchain` and a
   locally rebuilt `lean-foundation`.  Pass `PAC_SAT_LEAN_DIR` and `AE_EMIT`
   explicitly to reproduce.
2. **The audit is semantic, not text-based on Lean.**  Where the reference is
   deterministic the port is checked byte for byte; every ported module is also
   compiled and axiom-audited.  All ported modules are byte-identical to the
   reference today.
3. **The 4.4 unit test is run-gated.**  The bridge search is long, so
   `GuardBridgeAuditTest` only runs when `AE_BRIDGE_RUN` points at a completed
   bridge run (with `search/`, `proof-source/Bit0/` and `oleans/`).  It
   regenerates the guard modules with `ae-emit` and compiles the emitted bridge
   against the reference oleans.
4. **`emit_guard_bridge` / `emit_guard_selectors` read Python-produced evidence.**
   They consume the `endpoint/` and `edges/` receipts the search front end
   writes; they do not port the front end.  Likewise `emit_edge_bound` consumes
   the rule banks `affine.jsonl` / `affine-four.jsonl`.
5. **4.5–4.7 depend on the P2 front end.**  `emit_booth_math` /
   `emit_math_join` need `booth_splice.make_rows`, `booth_candidates.control_pins`,
   `partial_product_model` and `input_spec.lean_input_word`;
   `prepare_lean_assumed` needs `transfer_check.build_query`; the 4.7 drivers
   orchestrate `run_search`.  These are P2 modules (base status assumption 4:
   "frontier front end stays Python"), so the receipt-driven emitters (4.3/4.4)
   are the P4 rows that are portable without that dependency.  `emit_row_aliases`
   is the one 4.5 member that is front-end free and is a candidate for the next
   cut.
6. **`emit_direct_chain` shells out to nothing.**  Unlike the Python reference it
   never spawns a sub-interpreter: it calls `emit_edge_bound` and
   `emit_edge_composition` in process.

## 6. Reproduce

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
      -DAFFINITY_ENGINE_BUILD_TESTS=ON -DAFFINITY_ENGINE_BUILD_TOOLS=ON
cmake --build build -j1
export PAC_SAT_LEAN_DIR=/path/to/built/pacsat LEAN=/usr/bin/lean
export AE_EMIT="$PWD/build/cpp/ae-emit" PYTHONPATH=search AFFINITY_ENGINE_CPUS=1
bash scripts/build_foundation.sh
python3 -m unittest tests.schema.test_cpp_emit -v              # 17 OK, 2 skipped
AE_BRIDGE_RUN=/tmp/opencode/p4-ref-bridge \
  python3 -m unittest tests.schema.test_cpp_emit.GuardBridgeAuditTest -v   # 2 OK
python3 scripts/m5_p4_cross_replay.py --case fixed-simple-4x3-a0-b5 --out /tmp/opencode/xrep-4x3
```

## 7. Remaining work (P4)

* 4.5 `emit_booth_math` / `emit_math_join` and `emit_row_aliases`.
* 4.6 `emit_cofactor_transfer` / `prepare_lean_assumed` / `emit_word_aggregate`.
* 4.7 `prepare_lean.py` / `run_with_lean.py` / `run_word.py` drivers.
* Exercise the unverified `emit_edge_bound` comparator-chain and shared-DAG
  sub-paths; extend `scripts/m5_p4_cross_replay.py` to the `m4-signed-assumed`
  and `word-u-2x2-c3-order` cases once 4.6 lands.
</content>
</invoke>
