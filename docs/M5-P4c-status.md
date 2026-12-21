# M5 P4c status — the partial-product rows, the InputSpec join and the cofactor transfer

Branch: `guangchenli/m5-p4c` (this worktree).  Base: `39ba356` (the merged M5 P1/P2/P3/P4/P4b/P5
cuts).  This cut continues the branch-by-branch port of `docs/M5-plan.md` §P4 with the same
protocol as the base: **byte-for-byte differential against the frozen Python emitter** +
**compile from an empty directory** + **independent Lean import** + **target type / axiom
policy** + **a conclusion-changing mutation per row**.  CPU budget is fixed to a single core
throughout (`--jobs 1 --cpus 1`, `AFFINITY_ENGINE_CPUS=1`, no `taskset`).

## 1. What changed

| File | Role |
| --- | --- |
| `cpp/include/affinity_engine/detail/emit.hpp` | Declarations for `emit_row_aliases`, the geometry helpers, `emit_booth_math`, `emit_math_join`, `emit_cofactor_transfer`, `emit_cofactor_top`, `make_rows`, `prepare_lean` and `prepare_lean_assumed`. |
| `cpp/src/emit_math.cpp` | **New.** The 4.5/4.6/4.7 generators: `emit_row_aliases`; the `emit_booth_math` word geometry (`emit_words`, `wordS_aInput`, `word_aInput`, `emit_row`, `emit_corr_row`, `emit_cross_row`); `emit_math_join` (unsigned *and* signed, `emit_signed_simple`/`emit_signed_booth`, `addend_module`, `result_nat_spec`, `signed_tail`); `emit_cofactor_transfer` (transfer) and `emit_cofactor_top` (the signed conditional top); `make_rows`/`selectors`, the `prepare_lean` proof-source driver and the `prepare_lean_assumed` scenario-B driver. |
| `cpp/tools/ae_emit.cpp` | New subcommands `row-aliases`, `booth-math`, `math-join`, `cofactor-transfer`, `cofactor-top`, `prepare-lean`, `prepare-lean-assumed`. |
| `tests/schema/test_cpp_emit.py` | `BoothMathAuditTest` (4.5), `CofactorTransferAuditTest` (4.6) and `PrepareLeanAuditTest` (4.7). |
| `scripts/m5_p4_cross_replay.py` | Regenerates the rows subtree and the cofactor transfer/top with `ae-emit`; the assumed case is now reported as ported. |

The port consumes Python-produced evidence (the frozen search's `arithmetic-rows.json`,
`augmented.aig`, `input-spec.json`, the transfer receipt and — for the top — the request and
cofactor `InputSpec`s); the P2 search front end stays Python (base status assumption 4).

## 2. Verification protocol (per row)

1. **Differential.** `ae-emit` is run on the same evidence as the Python reference and every
   emitted module is compared byte for byte (only the embedded absolute output paths are
   normalised).
2. **Compile from an empty directory + independent import.** The C++-generated subtree is
   compiled with `lean -R <out>` against the bundled foundation (and the reference `oleans`
   where a module is not part of this row).
3. **Target type + axioms.** The printed `#print axioms` set is checked against
   `schemas/axiom-policy.json` (only `propext`, `Classical.choice`, `Quot.sound` and the
   approved `native_decide` stubs).
4. **Mutation that changes the conclusion.** A tampered `resultS`/product is rejected by the
   kernel.

## 3. Branch coverage table

| Row | Reference | C++ entry point | Differential | Independent audit | Mutation | Status |
| --- | --- | --- | --- | --- | --- | --- |
| 4.5 | `emit_row_aliases.py` | `ae-emit row-aliases` | byte-identical (empty + non-trivial alias rows) | — | — | **ported + verified** |
| 4.5 | `emit_booth_math.py` | `ae-emit booth-math` | byte-identical: unsigned `simple`; fixed/sparse; signed `simple` (corr + cross + aliases); `radix4` (with `math_sign`); `radix8` | compiled | — | **ported + verified** |
| 4.5 | `emit_math_join.py` | `ae-emit math-join` | byte-identical: unsigned `simple`/`radix4`/`radix8` (+ C); signed `simple`/`radix4`/`radix8` (wide + narrow, `resultNat`/`crossTerm`) | `InputSpec.normalized` axioms approved; full subtree compiles | mutated `resultS` rejected | **ported + verified** |
| 4.6 | `emit_cofactor_transfer.py` (`emit_transfer`) | `ae-emit cofactor-transfer` | byte-identical (`CofactorTransfer`) | compiled | — | **ported + verified** |
| 4.6 | `emit_cofactor_transfer.py` (`emit_top`) | `ae-emit cofactor-top` | byte-identical (`End2EndAssuming`, `macAssuming`) | `macAssuming` axioms approved; compiles | — | **ported + verified** |
| 4.6 | `prepare_lean_assumed.py` | `ae-emit prepare-lean-assumed` | byte-identical whole scenario-B tree (34 modules) | `macAssuming` axioms approved (via `cofactor-top`) | — | **ported + verified** |
| 4.6 | `emit_word_aggregate.py` | — | — | — | — | **deferred** (see §6) |
| 4.7 | `prepare_lean.py` | `ae-emit prepare-lean` | byte-identical whole tree (8 cases) | `End2End.mult` axioms approved; tree compiles | — | **ported + verified** |
| 4.7 | `run_with_lean.py`, `run_word.py` | — | — | — | — | **deferred** (P2 front end orchestration; see §6) |

### 3.1 Cases exercised (this worktree)

| Case | Model | Rows | Signed | C | Cross | Differential |
| --- | --- | --- | --- | --- | --- | --- |
| `irr-simple-1x1-b0` | simple | 1 | no | no | no | byte-identical |
| `fixed-simple-4x3-a0-b5` | simple, fixed | 4 | no | no | no | byte-identical |
| `signed-mac-2x2-c2` | simple | 5 | A/B/C | yes | yes | byte-identical |
| `mac-u-2x3-c4` (bit 0) | simple / radix4 / radix8 | — | no | yes | no | byte-identical |
| `signed-mac-2x2-c2-radix4` | radix4, `math_sign=[0]` | 4 | A/B/C | yes | yes | byte-identical |
| `signed-mac-2x2-c2` (radix8) | radix8 | 3 | A/B/C | yes | yes | byte-identical |
| `signed-mac-2x2-c2 --assume a:0=0` | simple | 5 | A/B/C | yes | yes | byte-identical (`CofactorTransfer` + `End2EndAssuming` too) |

`ae-emit prepare-lean` regenerates the **whole** proof-source tree (including the
reconstructed Booth rows, the direct carry edges, `InputSpec`, `WeightedChain`
and the `End2End` top) byte-identically for every case above, and additionally
for `mac-u-2x3-c4` under `simple`/`radix4`/`radix8` (8 trees, 176 Lean modules
compared).  `ae-emit prepare-lean-assumed` likewise regenerates the **whole**
scenario-B tree for `signed-mac-2x2-c2 --assume a:0=0` (the cofactor chain, the
transfer leaf, `CofactorTransfer` and `End2EndAssuming`, 34 Lean modules
byte-identical).

## 4. P4.8 cross-replay

`scripts/m5_p4_cross_replay.py` runs the frozen Python reference pipeline, then regenerates the
ported subtree — now including the 4.5 rows (`FreshWord`/`FreshRow*`/`FreshAlias*`/`InputSpec`)
and, for a scenario-B run, the 4.6 `CofactorTransfer`/`End2EndAssuming` — with `ae-emit`,
compares every module and compiles the C++ chain.

Observed (this worktree):

| Case | Python audited | C++ modules match | C++ chain compiled |
| --- | --- | --- | --- |
| `irr-simple-1x1-b0` | yes | yes | incl. `FreshWord`, `FreshAlias0`, `FreshRow0`, `InputSpec` |
| `fixed-simple-4x3-a0-b5` | yes | yes | full chain incl. rows + `InputSpec` |
| `m4-signed-assumed-2x2-c2` | yes | yes | full chain incl. rows, `CofactorTransfer`, `End2EndAssuming` |
| `bridge-radix8-area-high-b63` | yes | yes (4.1–4.4) | full chain (4.4) |
| `word-u-2x2-c3-order` | — | — | deferred (4.6 `emit_word_aggregate` / 4.7 `run_word`) |

The cross-replay surfaced real defects on the way: the stride-2 `control_pins` index, the
`recoderLits`/`wordS_aInput` leading-newline, and the `s-list` padding of the signed tail.
These are exactly the class of defect the harness is meant to catch; all were fixed and the
modules are now byte-identical.

## 5. Tests

`tests/schema/test_cpp_emit.py` adds three run-gated classes (all part of the
`tests/schema` suite and skipped when `ae-emit`/CaDiCaL/the toolchain are absent):

* `BoothMathAuditTest` (3 tests): runs the signed 2×2 MAC reference, regenerates every
  `FreshAlias*`/`FreshWord`/`FreshRow*`/`InputSpec` module, byte-compares, compiles the
  subtree from an empty directory, checks `InputSpec.normalized` axioms and rejects a mutated
  `resultS`.
* `CofactorTransferAuditTest` (3 tests): runs the scenario-B reference, regenerates the
  transfer leaf, `CofactorTransfer` and `End2EndAssuming` (and the whole tree via
  `prepare-lean-assumed`), byte-compares, compiles both and checks the `macAssuming`
  axioms.
* `PrepareLeanAuditTest` (2 tests): runs the fixed 4×3 reference, regenerates the whole
  proof-source tree with `ae-emit prepare-lean`, byte-compares every module, compiles the tree
  from an empty directory (rows root on `LEAN_PATH`) and checks the `End2End.mult` axioms.

## 6. Remaining work (P4)

* **4.6 `emit_word_aggregate.py`.**  Needs a completed `run_word` run (per-bit certificates
  with audit indices); its per-bit verification + `lean_build_graph` rebuild orchestration is
  a P2/P5 concern.  It is exercised once `run_word` lands.
* **4.7 `run_with_lean.py` / `run_word.py`.**  These orchestrate the P2 search
  (`run_search.py`) and the Lean audit; per the maintainer decision the search front end
  stays Python, so a thin hybrid driver over the ported `prepare_lean` (mirroring
  `scripts/run_hybrid.py`) is the remaining piece.
* **`transfer_check.transfer`** (the one scenario-B front-end step that constructs the
  `good ∧ (origPO ⊕ cofPO)` query) is unchanged Python; the C++
  `prepare-lean-assumed`/`cofactor-transfer`/`cofactor-top` consume its receipt.

## 7. Assumptions and uncertainties recorded

1. **The audit is semantic, not text-based on Lean.**  M5 §2 states proof text need not be
   byte-identical; the port is checked by (a) byte-comparing the emitted source where the
   reference is deterministic and (b) compiling and axiom-auditing the C++ output.  Every
   ported module is byte-identical to the reference today.
2. **`ae-emit row-aliases` and `prepare-lean` shell out to CaDiCaL** for the
   `proof.lrat` of each alias row, exactly as the Python reference does; the in-process
   CaDiCaL path (P1.1/P2) is still deferred.  `prepare-lean` also takes an explicit
   `--support-dir` for the fixed support modules (`BoothMathSign`/`PartialProductModels`/
   `SignedArithmetic`) it copies into the rows root.
3. **The C++ emitters consume Python-produced evidence** (`arithmetic-rows.json`,
   `augmented.aig`, `input-spec.json`, the transfer receipt); the P2 front end stays Python.
4. **The toolchain is not bundled** in this worktree; verification used a prebuilt PacSat
   toolchain via `PAC_SAT_LEAN_DIR` and `lean-foundation` rebuilt with
   `scripts/build_foundation.sh`.
5. **`argv`/paths.**  `cofactor-transfer`/`cofactor-top` take the *module root* directory
   (they write `dest(root, name, prefix)`), matching the Python `main` signatures.

## 8. Reproduce

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
      -DAFFINITY_ENGINE_BUILD_TESTS=ON -DAFFINITY_ENGINE_BUILD_TOOLS=ON
cmake --build build -j1
export PAC_SAT_LEAN_DIR=/path/to/built/pacsat LEAN=/usr/bin/lean
export AE_EMIT="$PWD/build/cpp/ae-emit" PYTHONPATH=search AFFINITY_ENGINE_CPUS=1
bash scripts/build_foundation.sh
python3 -m unittest tests.schema.test_cpp_emit.BoothMathAuditTest -v          # 3 OK
python3 -m unittest tests.schema.test_cpp_emit.CofactorTransferAuditTest -v   # 2 OK
python3 -m unittest tests.schema.test_cpp_emit.PrepareLeanAuditTest -v        # 2 OK
bash -c 'ae-emit prepare-lean examples/fixed_bits/and-4x3-a0fixed.aig \
  /tmp/opencode/ref-fixed4x3/search /tmp/opencode/pl --solver "$(which cadical)" --support-dir search'
python3 scripts/m5_p4_cross_replay.py --case irr-simple-1x1-b0 \
  --case fixed-simple-4x3-a0-b5 --case m4-signed-assumed-2x2-c2 --out /tmp/opencode/xrep
```
