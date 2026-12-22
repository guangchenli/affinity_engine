# M5 line I status — end-to-end de-Python (pure C++ chain) + clean-environment

Branch: `guangchenli/m5-depython` (this worktree).  Base: `docs/M5-plan.md` P5
(§3 item 5, "生成端无需 Python" and the "干净环境移走源码树" deliverable), the
merged line F/G/H work (`cpp/tools/ae_frontier.cpp`, `cpp/tools/ae_discover.cpp`,
`cpp/tools/ae_carry.cpp`, `cpp/tools/ae_emit.cpp`, `cpp/tools/ae_run.cpp`) and the
P4/P5 proof-source + out-of-library audit packages.  The maintainer decision of
2026-12-21 implements the "modification parts" without the full P0/G1
remeasurement.  **CPU: single core throughout** (`cmake --build build -j1`,
`--jobs 1 --cpus 1`, `AFFINITY_ENGINE_CPUS=1`, no `taskset`).

## 1. What changed

The Python search front end of `scripts/run_hybrid.py` is replaced by the C++ tools;
the whole chain is now

```
raw AIG ── ae-frontier ── ae-discover ── ae-carry ── ae-emit prepare-lean ── ae-audit
            (weighted      (candidate     (carry edges     (proof source,        (independent
             frontier)      fitting)       + tail +         replaces Python      Lean audit)
                                          terminal)        prepare_lean.py)
```

`ae-frontier` replaces the deterministic reconstruction of `run_raw_frontier.py`
(geometry, weighted frontier, compressor peel, augmented AIG, affine banks,
arithmetic rows); `ae-discover` replaces `run_carry_discovery.py`; `ae-emit
prepare-lean` replaces `prepare_lean.py`; `ae-audit` is the out-of-library Lean
auditor.  No step after the frozen front-end records reads `search/`.

| File | Role |
| --- | --- |
| `scripts/run_cpp.py` | the pure C++ chain driver (ae-frontier → ae-discover → ae-carry → ae-emit prepare-lean → ae-audit) over the frozen front-end records |
| `scripts/m5_i_freeze_frontend.py` | development helper: run the frozen Python reference once and extract the compact `input-spec.json` / `splice.json` / `repairs.json` records |
| `scripts/m5_i_chain_diff.py` | differential: C++ chain vs the Python reference (frontier artefacts, roster semantics, generated proof-source) |
| `scripts/m5_i_clean_env.sh` | clean-environment verification (installed SDK + audit only, Python-free PATH) |
| `tests/fixtures/m5i/<case>/{input-spec,splice,repairs}.json` | committed frozen front-end records for the representative cases |
| `cpp/CMakeLists.txt` | install `ae-frontier`/`ae-discover`/`ae-carry`/`ae-emit` and the fixed Lean support modules (`BoothMathSign`/`PartialProductModels`/`SignedArithmetic`) with the SDK component |
| `audit/statement-schema.json` | `import_support` corrected to a real module name (`WeightedTraceGeneric`, was the namespace `AffinityEngine.WeightedTraceGeneric`, which Lean refused as an unknown module prefix) |

### 1.1 Dependency handling (Eigen / LAPACKE / OpenBLAS / HiGHS)

`ae-discover` links the P1.1/P1.2 numeric layer exactly as `docs/M5-G-status.md`
records: Eigen (OMP / dense / sparse), LAPACKE `DGELSD`, OpenBLAS, HiGHS C API.
`scripts/fetch_m5_deps.sh` and `cpp/cmake/AffinityEngineNumerics.cmake` stage the
pinned host packages into a local sysroot (no root; every `.deb` SHA-256 checked).

The **generation end** (`ae-emit prepare-lean` and `ae-audit`) invokes **no
Python, no Lean and no in-process helper**: the emitters are pure C++ functions of
the raw AIG, the specification and the committed evidence, and the auditor carries
its own SHA-256/JSON reader.  The **search end** forks only the declared
third-party CaDiCaL program (`--solver`); `ae-carry` screens LRAT RUP in-process
(`--checker ""`, the project-owned C++ screen), not through `search/screen_rup.py`.

The Lean toolchain, the foundation and the fixed support modules are distributed
separately (`docs/M5-P5-runtime-dependencies.md`): the SDK ships the support
*.sources* under `share/affinity_engine/support/`, and the audit package ships the
`lean-foundation/` sources and the `toolchain/` (PacSat + Mathlib).  See §5.2 for
the one residual CaDiCaL use inside a generation emitter.

## 2. Build and baseline tests

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
  -DAFFINITY_ENGINE_BUILD_TESTS=ON -DAFFINITY_ENGINE_BUILD_TOOLS=ON \
  -DAFFINITY_ENGINE_BUILD_AUDIT=ON \
  -DAFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root
cmake --build build -j1                                   # single core, all targets
( cd build && ctest --output-on-failure )                 # 10/10 pass
AFFINITY_ENGINE_CPUS=1 LEAN=/usr/bin/lean \
  PYTHONPATH=search python3 -m unittest discover -s tests/schema   # 173 ran, OK, 15 skipped
```

## 3. Representative-case evidence (pure C++ chain)

The frozen records were produced once by the development helper:

```bash
PYTHONPATH=search python3 scripts/m5_i_freeze_frontend.py \
    examples/fixed_bits/and-4x3-a0fixed.aig \
    --input-spec examples/fixed_bits/spec-a0fixed.json --model simple \
    --out tests/fixtures/m5i/fixed-simple-4x3-a0-b5
```

and the chain is run with only C++ tools (no Python, no `search/`):

```bash
python3 scripts/run_cpp.py examples/fixed_bits/and-4x3-a0fixed.aig \
    --out /tmp/opencode/m5i/chain \
    --records tests/fixtures/m5i/fixed-simple-4x3-a0-b5 \
    --solver /usr/bin/cadical --seconds 16 --conflicts 5000000 \
    --lean /usr/bin/lean --lean-path lean-foundation --lean-path <PacSat + mathlib oleans>
# -> pure C++ chain independently audited: AffinityEngine.WeightedChain.retained
#    producer audit target: AffinityEngine.End2End.mult
```

| Case | frozen records | search | audit (`independently_audited`) | theorem |
| --- | --- | --- | --- | --- |
| `fixed-simple-4x3-a0-b5` | `tests/fixtures/m5i/fixed-simple-4x3-a0-b5` | closed | **true** | `AffinityEngine.End2End.mult` (producer) / `AffinityEngine.WeightedChain.retained` (auditor) |
| `irr-simple-1x1-b0` | `tests/fixtures/m5i/irr-simple-1x1-b0` | closed | **true** | `...WeightedChain.retained` |
| `signed-mac-2x2-c2` | `tests/fixtures/m5i/signed-mac-2x2-c2` | closed | **true** | `...WeightedChain.retained` |
| `mac-u-2x3-c4` | `tests/fixtures/m5i/mac-u-2x3-c4` | **unclosed** (`ae-carry exit 2`, `terminal: unclosed`) | — | — |

`mac-u-2x3-c4` needs the recovery round / LP bracket fitter that M5 H §5.2/§5.3
records as still Python-side; it is reported as a known gap, not a pass.  The
three audited cases cover simple (unsigned), signed/MAC geometry and the fixed /
`a:0=0` constant rows.

### 3.1 Differential versus the Python reference

```bash
AFFINITY_ENGINE_CPUS=1 python3 scripts/m5_i_chain_diff.py --out /tmp/opencode/m5i/diff
```

| case | frontier artefacts (5 files) | exact cuts / interval / status | generated proof-source `.lean` (mod out-dir) |
| --- | --- | --- | --- |
| `fixed-simple-4x3-a0-b5` | all byte-identical | equal | byte-identical |
| `irr-simple-1x1-b0` | all byte-identical | equal | byte-identical |
| `signed-mac-2x2-c2` | all byte-identical | equal | byte-identical |

- **Frontier** (`weighted-frontiers.json`, `row-aliases.json`, `augmented.aig`,
  `compressors.json`, `input-spec.json`) is byte-identical to `run_raw_frontier.py`.
- **Roster** exact `(cut, evidence)` set, every exact record zero-sample-error,
  interval `(cut, offset)` set, `status_by_job` and `input_sha256` agree.
- **Proof source** is byte-identical to `prepare_lean.py` applied to the *same*
  C++ search evidence (only the embedded absolute output directory differs; the
  `.olean` files in `chain/proof/` are the auditor's compiled objects, not
  artefacts).

One accepted deviation (reported, never failed), matching M5 G §4.5 "alternate
sample-exact solutions": `signed-mac-2x2-c2` exact cut 4 selects
`offset 1, [[144,1],[146,-1],[232,1]]` in C++ versus `offset 3,
[[126,-1],[128,-1],[216,-1]]` in Python — both are zero-error solutions of the
degenerate reduced LP over different HiGHS versions.

## 4. Clean-environment verification (P5 completion condition)

```bash
bash scripts/m5_i_clean_env.sh /tmp/opencode/m5_i_clean fixed-simple-4x3-a0-b5
```

The script builds and installs the two packages, then runs the whole chain from a
scratch area that contains **only** the installed SDK, the installed audit package
and copied inputs, under an isolated environment
(`env -i PATH=<nopy> AFFINITY_ENGINE_CPUS=1`, `PYTHONPATH` unset).  Observed:

```
search terminal attempts: 1 closed_by_external_screen: True
independently_audited: True audit_theorem: AffinityEngine.WeightedChain.retained axiom_violations: []
producer audit target: AffinityEngine.End2End.mult
clean-environment verification OK
ae-audit: no affinity_engine symbols (independent)
isolated PATH: python absent
```

- The chain binaries are the ones installed under `<prefix>/bin`
  (`ae-frontier`, `ae-discover`, `ae-carry`, `ae-emit`); each runs with
  `env -i PATH=<nopy>` where `nopy/bin` contains only `cadical`, `zstd`, `lean`
  (no Python).  Search + proof generation complete with **no Python present**.
- The fixed Lean foundation is compiled in the scratch area from the *installed*
  audit package's `lean-foundation/` sources; the declared PacSat + Mathlib oleans
  are the separately-installed toolchain (`PAC_SAT_LEAN_DIR`, recorded in
  `docs/M5-P2-status.md` §4).
- `ae-audit` links no `affinity_engine` symbol (`nm -C` checked), reads the
  committed bundle with its own SHA-256/JSON reader, reconstructs the proposition
  from the trusted raw AIG + specification + `statement-schema.json`, types it
  against the generated theorem and enforces `schemas/axiom-policy.json`
  (`propext`, `Classical.choice`, `Quot.sound` and approved `native_decide` stubs;
  no `sorryAx`) — `independently_audited = true`.

## 5. Assumptions and deviations (uncertain points)

1. **The model-dependent front end is frozen upstream.**  The AIG
   signature/splice/repair records of `booth_candidates`/`booth_splice`/
   `row_pairs` are the M5 P2.1 "fixed upstream inputs"; `ae-frontier` consumes the
   committed `splice.json`/`repairs.json` and recomputes everything downstream in
   C++.  Porting that SAT-screened discovery itself is out of scope here.
2. **`ae-emit prepare-lean` forks CaDiCaL for row aliases.**  `emit_row_aliases`
   runs the declared CaDiCaL on the alias-mismatch CNF (`cpp/src/emit_math.cpp:
   233`) and `emit_screened_lrat` shells `zstd` for the `.lrat.zst` fallback.  No
   Python or Lean is involved; the generator is otherwise in-process.  Removing
   that one CaDiCaL fork (an in-process SAT / direct `native_decide` check) is
   recorded as a follow-up, so the literal P5 "generation needs no external
   solver" is satisfied for the proof-source path except this single alias
   selection.  The `mac-u-2x3-c4` (no-close) and `ae-run`/`word-aggregate`
   (subprocess `lean_build_graph.py`) paths still use Python and are out of this
   chain.
3. **Auditor target.**  `ae-audit` independently type-checks
   `AffinityEngine.WeightedChain.retained` (the designated result bit) against its
   own reconstruction; the *producer* manifest names `AffinityEngine.End2End.mult`.
   The two are equivalent propositions of the requested bit; only the auditor's
   flag is trusted (unchanged from M5 P5).
4. **Specification bytes.**  `ae-audit` re-hashes the supplied specification and
   requires it to equal the recorded `spec_sha256`, i.e. the *canonical*
   serialisation (no trailing newline).  The frozen `input-spec.json` fixtures are
   canonical; `ae-frontier`'s own `input-spec.json` keeps a trailing newline (its
   consumers read the parsed object / the summary).
5. **Live validation only.**  Per the maintainer decision the full P0/G1 L2/L3
   remeasurement is not re-run; this cut delivers the chain, the differential and
   the clean-environment run on the representative cases.

## 6. Reproduce

```bash
# G0
cmake --build build -j1 && ( cd build && ctest --output-on-failure )
AFFINITY_ENGINE_CPUS=1 PYTHONPATH=search python3 -m unittest discover -s tests/schema

# differential (needs CaDiCaL + Python for the reference)
AFFINITY_ENGINE_CPUS=1 python3 scripts/m5_i_chain_diff.py --out /tmp/opencode/m5i/diff

# pure C++ chain (single case)
python3 scripts/run_cpp.py examples/fixed_bits/and-4x3-a0fixed.aig \
  --out /tmp/opencode/m5i/chain --records tests/fixtures/m5i/fixed-simple-4x3-a0-b5 \
  --solver /usr/bin/cadical --lean /usr/bin/lean --lean-path lean-foundation \
  --lean-path "$PAC_SAT_LEAN_DIR/.lake/build/lib/lean"

# clean environment (source-tree-free, Python-free generation end)
bash scripts/m5_i_clean_env.sh /tmp/opencode/m5_i_clean fixed-simple-4x3-a0-b5
```
