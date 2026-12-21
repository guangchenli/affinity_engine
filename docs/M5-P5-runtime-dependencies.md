# M5 P5 runtime dependencies and distribution boundary

Scope: M5 plan P5b/P5c and the P5 deliverable "runtime dependency list". Two
install packages ship separately: the C++ SDK (search + proof generation) and the
out-of-library audit package (Lean toolchain, foundation, support modules and
`ae-audit`). Bases: `docs/M5-P1-dependencies.md` (P1 exit list) and
`docs/M5-P1-status.md`.

## 1. Host and toolchain

| Item | Value |
| --- | --- |
| Platform | Linux x86-64 |
| Language standard | C++20 |
| Compiler (measured) | g++ (Ubuntu 15.2.0) 15.2.0 |
| CMake | >= 3.20 |
| Lean (audit package) | `leanprover/lean4:v4.31.0` (`lean`/`lake`) |
| Python (reference/differential only) | 3.14.4 |

## 2. SDK package (`--component sdk`)

Installed:

```
lib/libaffinity_engine.a                     # -fPIC static archive
include/affinity_engine/{version,types,engine}.hpp
lib/cmake/AffinityEngine/{Config,Targets}*.cmake   # target AffinityEngine::affinity_engine
bin/affinity-extract                         # thin CLI adapter, entry-point free library
```

The public headers expose only standard-library value types; no third-party type
(GMP, Eigen, HiGHS, CaDiCaL, zstd, OpenSSL) reaches the public API
(`cpp/include/affinity_engine/*.hpp`). `detail/` is not installed.

| Dependency | Role in the SDK | Link |
| --- | --- | --- |
| libstdc++ / C++20 | runtime | implicit |
| GMP / GMPXX | exact integers in the spec/JSON/carry layer (internal only) | `gmpxx`, `gmp` (PUBLIC) |
| Threads (glibc) | `find_package(Threads)` in the exported config | `Threads::Threads` (PUBLIC) |
| CaDiCaL (external program) | the *search* end forks it for the local SAT query; passed explicitly as `RunConfig::solver_path` | child process, not linked |
| libzstd / `zstd` (external program) | `.lrat.zst` streaming in the emitters and the solver retry | child process, not linked |

**Generation end is Python-free.** `Engine::emit_proof` and the generation half
of `prove_unaudited` run entirely in-process with the ported C++ emitters
(`detail::emit`); they invoke no Python, no Lean and no solver. The LRAT screen
runs in-process with the project-owned C++ RUP checker
(`detail::emit::screen_rup_check`, `SolverConfig::inproc_rup`), not
`screen_rup.py`. Only the *search* end forks the declared third-party CaDiCaL
program, passed through `RunConfig::solver_path`; the model-dependent frontier
front end remains the Python reference (an accepted P2/P4 gap recorded in
`docs/M5-P2-status.md` §5 and `docs/M5-P4-status.md` §5).

## 3. Audit package (`--component audit`)

Installed:

```
bin/ae-audit                                        # independent audit driver
share/affinity_engine/audit/statement-schema.json   # trusted reconstruction template
share/affinity_engine/audit/axiom-policy.json       # trust boundary
share/affinity_engine/audit/lean-foundation/        # fixed support modules (sources)
share/affinity_engine/audit/toolchain/              # PacSat lake project (PacSat + Mathlib rev v4.31.0)
```

| Dependency | Role | Link |
| --- | --- | --- |
| libstdc++ / C++20 | `ae-audit` runtime | implicit |
| Lean toolchain (`lean`) | compiles the generated module graph and type-checks the reconstruction | child process |
| PacSat + Mathlib (olean) | foundation the generated modules import | `LEAN_PATH` |
| (nothing from the SDK) | `ae-audit` links **no** `affinity_engine` symbol | — |

`ae-audit` deliberately shares no code with the SDK: it carries its own SHA-256
and JSON reader (`audit/src/support.cpp`). `nm -C` on the installed binary finds
no `affinity_engine` symbol (checked in `scripts/m5_p5_clean_env.sh`). Only
`ae-audit` may write `independently_audited=true`; the outer layer reports
`lean_end_to_end=audited` from that flag alone.

## 4. Deferred third-party integration (recorded)

Eigen, LAPACKE/OpenBLAS, HiGHS (in-process LP/MILP), in-process CaDiCaL and
OpenSSL EVP remain deferred exactly as in `docs/M5-P1-dependencies.md`; the
search front end and the candidate fitting stay Python until they are wired. The
proof-generation and audit ends delivered here do not depend on them.
