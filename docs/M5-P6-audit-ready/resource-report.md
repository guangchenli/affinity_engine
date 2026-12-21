# M5 P6 resource report

Single-core worktree: `cpu.max=1`, `--jobs 1 --cpus 1`, `AFFINITY_ENGINE_CPUS`
unset/1, no `taskset`. All wall times below are wall-clock on one core.

## Build / install

| Step | Wall |
| --- | --- |
| `(cd toolchain && lake build)` | cache replay (same-version PacSat reused) |
| `bash scripts/build_affine.sh` | 3.1 s |
| `bash scripts/build_foundation.sh` | 23.2 s (22 modules) |
| CMake configure + `cmake --build build -j1` | 40.3 s |
| ASan/UBSan Clang build | ~15 s |
| LibFuzzer build | 15.5 s |

## Test suites

| Suite | Wall | Counts |
| --- | --- | --- |
| `tests` (main) | 546.6 s | 575 tests, 42 skipped |
| `tests/differential` | 0.7 s | 17 |
| `tests/schema` (`AE_F2_REPLAY=1`) | 226.4 s | 150 tests, 2 skipped |
| CTest (Release) | 0.07 s | 8/8 |
| CTest (ASan+UBSan) | 0.52 s | 8/8 |
| P4.8 cross-replay (2 ported cases) | 97.7 s | 2 cases |
| W14 B1 E2E | 296.5 s | 2 |
| W17 B1 E2E | 606.5 s | 3 |
| arith gated (W5/W6/W9) | 387.3 s | 10 |
| signed + conditional (W19) | 732.9 s | 39 |
| AST/row/W10/W12/word-identity | 1368.7 s | 40 |
| word mac-narrow (after fix) | 678.2 s | 1 |
| word-u-2x2-c3 single case | 192.2 s | 1 |

## Fuzzing

| Target | Runs | Peak RSS | Result |
| --- | --- | --- | --- |
| fuzz_aiger | 50 000 | 75 MB | no crash |
| fuzz_json | 50 000 | 503 MB | no crash |
| fuzz_dimacs | 50 000 | 358 MB | no crash |
| fuzz_lrat | 50 000 | 376 MB | no crash |

## Disk

`/tmp` is a 16 GB tmpfs (5 GB free during the pass); all per-case evidence trees
were removed after each run. The install prefixes and package tarballs were
written to disk (`/home/phil/ae-p6-install`, `/home/phil/ae-p6-{sdk,audit}.tar.gz`)
to avoid the tmpfs quota. The 64x64 (~29 GB) examples were not run in this pass
(G1 skipped; not part of P6 self-check).

## Notes

* `tests/frozen_inputs.json` records the toolchain as built
  (`foundation_built=true`, `pacsat_built=true`) and the candidate `source_sha`.
* The audit driver (`ae-audit`) does not build under Clang with libstdc++ 15
  (incomplete-type in a recursive `std::vector<std::pair<std::string, Jv>>`);
  it builds and runs with the declared compiler, g++ 15.2.0. This only affects
  the optional Clang sanitizer build of the *audit* package, not the SDK.
