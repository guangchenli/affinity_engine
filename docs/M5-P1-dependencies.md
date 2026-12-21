# M5 P1 external dependencies and distribution boundary

Scope: M5 plan P1.1/P1.2. This document is the P1 exit dependency list. It
records, per item, the version or commit, license, source, build options, thread
settings, link method and transitive dependencies. Items marked **deferred** are
not linked yet; P1.1 selects them and P1 wires them in step by step.

## 1. Host and toolchain frozen for P1

| Item | Value |
| --- | --- |
| Platform | Linux x86-64 |
| Language standard | C++20 |
| Compiler | g++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0 |
| CMake | 4.2.3 |
| Python (reference/differential only) | 3.14.4 |

These are the values used for the P1 build and CTest run in
`docs/M5-P1-status.md`. The plan (section 7.2) leaves the exact compiler /
libstdc++ ABI to a maintainer decision; the library avoids LTO and exposes no
third-party type in a public header.

## 2. Stepwise integration order (P1.1)

1. **Pure standard library and the existing C++** — done in P1.
   - Dynamic bitset (`std::vector<uint64_t>`, little bit order).
   - Canonical JSON reader/writer (exact `mpz` integers, duplicate-key
     rejection, Python-compatible byte order).
   - Self-contained SHA-256 and hex encoding.
   - AIGER reader/encoder, structural `Builder`, Tseitin/DIMACS.
   - The migrated `affine` module, which already used GMP.
2. **Eigen / GMP / LAPACKE** — GMP is already linked (the existing affine
   module). Eigen/LAPACKE are wired in the P1.2 numerical layer, after the
   frozen spec/hash boundary is in place. *Deferred in this change.*
3. **HiGHS / CaDiCaL / libzstd / OpenSSL** — process-in-library solvers,
   streaming compression and EVP hashing. *Deferred in this change; P2
   consumers.* In-process CaDiCaL/HiGHS smoke tests (P1 "small samples") need
   those packages and are listed as P1 follow-ups because neither is installed
   on this host.

## 3. Dependency table

| Dependency | Version / commit | License | Source | Build options | Threads | Link method | Transitive deps | P1 status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| libstdc++ / C++20 | g++ 15.2.0 | GPLv3 + runtime exception | system | `-std=c++20`, `-fPIC` | n/a | implicit | libgcc_s, libm | **linked** |
| GMP / GMPXX | 2:6.3.0+dfsg-5ubuntu2 | LGPLv3+ / GPLv2+ | system `libgmp-dev` | headers only, no flags | single (no OpenMP) | `gmpxx`, `gmp` (PUBLIC) | libc | **linked** (existing affine) |
| Threads | POSIX (glibc) | LGPL | system | `find_package(Threads)` | host threads | `Threads::Threads` (PUBLIC) | libc | **linked** |
| Eigen | 3.4.0-5 | MPL2 | `libeigen3-dev` (header-only) | header-only | deterministic; pinned later | compile-time only | none | **deferred** (P1.2 step 2) |
| LAPACKE / OpenBLAS | not installed | BSD-3 / BSD-3 | system | single-thread pinned | 1 thread | via Eigen | BLAS/LAPACK, gfortran rt | **deferred** (P1.2 step 2) |
| HiGHS | not installed | MIT | system / vendored | continuous LP + MIP | pinned threads | `libhighs` (PRIVATE then transitive) | BLAS/LAPACK | **deferred** (P2) |
| CaDiCaL | README commit `14593f819cb242082b127396218bd60889409737` | MIT | vendored / system | in-process, conflict cap, terminate callback | 1 solver instance/run | `libcadical` | none | **deferred** (P2) |
| libzstd | 1.5.7+dfsg-3ubuntu0.1 | BSD-3 | system `libzstd-dev` | streaming API | n/a | `zstd` (PRIVATE then transitive) | libc | **deferred** (P2) |
| OpenSSL libcrypto | 3.5.5 | Apache-2.0 | system | EVP SHA-256 only | n/a | `crypto` (PRIVATE then transitive) | libc, libdl, libpthread | **deferred**; internal SHA-256 used now |
| RapidJSON | not installed | MIT | system / vendored | SAX with raw number text | n/a | header-only | none | **not used**; internal JSON used now |
| CLI11 | not installed | BSD-3 | system / vendored | thin CLI only | n/a | header-only | none | **deferred** (thin CLI only) |

Notes.

- GMP is the one third-party type that reaches internal headers
  (`detail/affine.hpp`, `detail/json.hpp`, `detail/util.hpp`). No public header
  includes it.
- The canonical-hash agreement currently relies on the internal JSON writer.
  When RapidJSON is adopted it must be wired with
  `kParseNumbersAsStringsFlag` / raw-number SAX so integers never pass through
  `double`; the internal writer stays as the canonical serialiser.
- The internal SHA-256 is replaced by OpenSSL EVP in step 3; the interface
  (`detail::sha256_hex`) does not change.

## 4. CMake exported target and transitive dependencies

The install exports `AffinityEngine::affinity_engine` (`-fPIC` static archive).
Its declared public link dependencies are GMPXX, GMP and Threads; the generated
`AffinityEngineConfig.cmake` calls `find_dependency(Threads)`. As P1.2 steps are
completed the exported interface grows to declare LAPACKE, LAPACK/BLAS, HiGHS,
CaDiCaL, libzstd and OpenSSL Crypto.

The LAPACKE and BLAS integer ABI must be verified against the same BLAS
implementation to avoid linking two providers (P1.2). No two BLAS
implementations are linked today because the numerical layer is not wired yet.

## 5. Distribution boundary (P1.2)

| Artifact | Contents | Notes |
| --- | --- | --- |
| C++ proof-generation package | `libaffinity_engine.a`, three public headers, CMake target files | No Lean source, no Python |
| Lean support and audit package (separate) | Lean toolchain, foundation `.olean`, fixed support modules, independent audit driver | Reads the proof bundle written at runtime |

- `tests/schema/validator.py` and its `jsonschema`/`referencing` dependencies
  stay Python-side reference tooling for development only. The C++ reader
  enforces the F2 types and cross-file constraints itself.
- Legacy profile boundary (M4 F2): the strict spec loaders in
  `detail/spec.cpp` reject unknown versions, boolean-for-integer and explicit
  `"c": null`. The two artifact-level legacy profiles
  (`legacy_unsigned_summary`, `legacy_receipt_without_identity`) belong to the
  receipt/status reader layer and are P2 work; see `docs/M5-P1-status.md` §5.
