# M5 P5 status — SDK and out-of-library audit package

Branch: `guangchenli/m5-p5` (this worktree). Base: `docs/M5-plan.md` P5/P5.1, the
merged P1–P4 work (`cpp/`, `cpp/include/affinity_engine/`, `docs/M5-P1-status.md`,
`docs/M5-P2-status.md`, `docs/M5-P4-status.md`) and the maintainer decision
(2026-12-21) to implement the "modification parts" without re-running the full
P0/G1 remeasurement. CPU budget is fixed to a single core throughout (`--jobs 1
--cpus 1`, `AFFINITY_ENGINE_CPUS=1`, no `taskset`).

This cut delivers four pieces: (a) the frozen public interface wired to the
ported generators; (b) the two install packages; (c) the out-of-library Lean
auditor; (d) the P5.1 workspace commit/recovery layer and its fault-injection
tests.

## 1. What changed

### 1.1 Public interface wired to the ported generators (P5a)

| File | Role |
| --- | --- |
| `cpp/include/affinity_engine/types.hpp` | `RunConfig` gains explicit `inputs`, `recover`, `solver_path`, `checker_path`, `module_prefix`; value types only |
| `cpp/include/affinity_engine/detail/workspace.hpp` / `cpp/src/workspace.cpp` | exclusive run sessions, staged atomic commit, manifests, recovery |
| `cpp/include/affinity_engine/detail/run.hpp` / `cpp/src/run.cpp` | in-process carry search (the `ae-carry` algorithm as a library call) and the ported proof-source orchestration |
| `cpp/src/engine.cpp` | `search` / `emit_proof` / `prove_unaudited` now drive `detail::run`; the P1 placeholder errors are gone |
| `cpp/tools/ae_carry.cpp` | reduced to a thin adapter over `detail::run::run_carry_search` |
| `cpp/examples/engine_consumer.cpp` | minimal consumer of the public `Engine` (search/emit/prove) |

- `search` runs the in-process carry-edge search + terminal over a prepared
  frontier bundle (`RunConfig::inputs/{frontier,candidates}`), commits the
  search stage and returns `closed`.
- `emit_proof` recomputes the proof identity, requires committed evidence
  matching the request (rejects no-cert, missing/partial evidence, a different
  AIG/spec), runs the ported C++ emitters and commits the proof stage.
- `prove_unaudited` = search + emit under **one shared deadline**.
- The LRAT screen now runs **in-process** with the project-owned C++
  `detail::emit::screen_rup_check` (`SolverConfig::inproc_rup`) when
  `checker_path` is empty; no Python screen is invoked by the Engine.
- Cancellation/timeout discards the stage, so a cancelled or timed-out run
  produces **no** success marker. There is no process-level exit, no `chdir` and
  no mutable global configuration in the library.

### 1.2 Two install packages (P5b)

- SDK (`--component sdk`): `lib/libaffinity_engine.a` (`-fPIC`),
  `include/affinity_engine/{version,types,engine}.hpp`,
  `lib/cmake/AffinityEngine/*` exporting `AffinityEngine::affinity_engine`, and
  the thin `bin/affinity-extract`.
- Audit package (`--component audit`): `bin/ae-audit`,
  `share/affinity_engine/audit/{statement-schema.json,axiom-policy.json,
  lean-foundation/,toolchain/}`. `ae-audit` links no `affinity_engine` symbol.
- Details: `docs/M5-P5-runtime-dependencies.md`.

### 1.3 Out-of-library auditor (P5c)

`audit/` is a standalone project (also built as a top-level subdirectory):
`audit/src/{audit.cpp,support.cpp}` carry their own SHA-256 and JSON reader, so
the auditor shares no code with the SDK. `ae-audit`:

1. independently re-hashes the raw AIG and the specification and requires the
   build manifest to bind exactly those bytes;
2. reconstructs the **expected proposition** from the trusted inputs + the
   trusted `statement-schema.json` (module names, `total`, the result bit and
   output index from the manifest);
3. compiles the generated module graph itself and asks the Lean kernel to
   type-check `example (i) : <expected> := <entry theorem> i`, i.e. that the
   actual theorem proves the reconstructed proposition;
4. parses the real `#print axioms` set and enforces `schemas/axiom-policy.json`
   (`propext`, `Classical.choice`, `Quot.sound`, approved `native_decide` stubs;
   `sorryAx` and everything else rejected);
5. writes its own `index.json` + stage manifest. **Only it** may set
   `independently_audited=true`; the outer layer reports
   `lean_end_to_end=audited` from that flag.

### 1.4 Workspace commit and recovery (P5.1)

`detail::workspace` implements the exclusive run directory, the per-stage
atomic commit (temp-directory rename for search/audit; in-place per-file atomic
writes for the proof stage so the generated `include_str` paths point at the
final files), the stage/run manifests (request identity, certificate mode,
producer version; per file relative path/length/SHA-256) and `verify_stage`
recovery. Fault-injection behaviour and the call semantics are documented in
`docs/M5-P5-migration-recovery.md`.

## 2. Verification performed (this worktree)

Single core throughout.

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
      -DAFFINITY_ENGINE_BUILD_TESTS=ON -DAFFINITY_ENGINE_BUILD_TOOLS=ON \
      -DAFFINITY_ENGINE_BUILD_AUDIT=ON
cmake --build build -j1
( cd build && ctest --output-on-failure )                        # 7/7
LEAN=/usr/bin/lean PYTHONPATH=search python3 -m unittest discover -s tests/schema -v  # 142 OK, 6 skipped
bash scripts/m5_p5_clean_env.sh /tmp/opencode/m5_p5_clean
```

| Check | Expected | Observed |
| --- | --- | --- |
| CTest (golden ×5, `workspace_p5_1`, `engine_contract_p5`) | pass | 7/7 pass |
| `tests/schema` suite | no regressions | 142 OK, 6 skipped (P4 cut: 140/3) |
| `ae-audit` positive (toy bundle) | `independently_audited=true`, no axioms | as expected |
| `ae-audit` weakened proposition / identity mismatch / `sorryAx` | rejected | rejected, `independently_audited=false` |
| Engine end-to-end (`tests/schema/test_cpp_engine_p5.py`) | search+emit through the public API, bundle matches the Python reference | byte-identical (ported subset), leaf names match |
| Two-package install + installed-SDK consumer | builds, runs | as expected |
| `nm -C ae-audit` | no `affinity_engine` symbols | 0 symbols |
| Generation in a Python-free `PATH` | succeeds | `emit_proof` succeeded with `env -i PATH=<no-python>` |

The committed end-to-end check (`tests/schema/test_cpp_engine_p5.py`) generates a
frontier for the smallest example, runs `search` + `emit_proof` through the
public `Engine`, then hands the Engine's committed search evidence to the
*Python* reference emitter and compares the bundles — so the C++ wiring is
differentially checked against the reference (the P4 cross-replay result
`cpp_first_divergence=null` is reproduced).

## 3. Assumptions and uncertainties recorded

1. **Frontier front end stays Python.** `Engine::search` consumes a prepared
   `frontier/` + `candidates/` bundle (the model-dependent AIG signature/
   compressor discovery and LP/MILP fitting are the accepted P2/P4 gap, blocked
   on Eigen/HiGHS). The **generation end** (`emit_proof`/`prove_unaudited`) is
   Python-free and runs on committed evidence; the clean-environment script
   demonstrates exactly this.
2. **`ae-audit` targets the ported sub-chain.** The generated `audit_theorem`
   for the covered branches is `AffinityEngine.<prefix>WeightedChain.retained`,
   which proves the designated result bit; the full `End2End.mult` entry needs
   the still-deferred 4.3–4.6 emitters. The `statement-schema.json` names the
   audit target; a prefixed run installs a matching schema.
3. **Axiom provenance.** The standalone auditor enforces the policy by axiom
   **name pattern** (core set + `native_decide` stubs, `sorryAx` forbidden);
   the full `native_decide_provenance_required` environment introspection of
   `search/lean_build_graph.py` is not reimplemented in C++ — recorded here as a
   follow-up, not a claim.
4. **Spec digest re-hash.** The auditor re-hashes the supplied specification
   bytes and requires them to equal `manifest.spec_sha256`; the specification
   input is therefore taken to be the canonical serialisation (the contract
   `Request::spec_json` already states).
5. **In-process CaDiCaL and libzstd remain deferred.** The search end still
   forks the declared CaDiCaL program and shells `zstd` for `.lrat.zst`;
   `RunConfig::solver_path` is explicit. Both are third-party *programs*, not
   Python.

## 4. Deferred / follow-ups

- Port the frontier front end (Eigen/LAPACKE/HiGHS) so `search` is also Python-
  free; then `prove_unaudited` is Python-free end to end.
- P4.3–4.6 emitters (`emit_edge_bound`, guard/bridge, row/booth/math-join,
  cofactor/word), which move the audit target from `retained` to `End2End.mult`
  and make every branch auditable.
- In-process CaDiCaL, libzstd streaming, OpenSSL EVP (P1.2 steps).
- ASan/UBSan + LibFuzzer harnesses over AIGER/DIMACS/JSON/LRAT (G3).
- `native_decide` provenance introspection in the standalone auditor, and
  registering `ae-audit` under CTest once the PacSat/Mathlib toolchain is built
  in every worktree.

## 5. Reproduce

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_BUILD_TESTS=ON \
      -DAFFINITY_ENGINE_BUILD_TOOLS=ON -DAFFINITY_ENGINE_BUILD_AUDIT=ON
cmake --build build -j1
( cd build && ctest --output-on-failure )
LEAN=/usr/bin/lean PYTHONPATH=search python3 -m unittest \
      tests.schema.test_cpp_audit tests.schema.test_cpp_engine_p5 -v
EVIDENCE=<committed search dir> bash scripts/m5_p5_clean_env.sh /tmp/opencode/m5_p5_clean
```
