# M5 line J status — SDK package export fix (install-consumer gate)

Branch: `guangchenli/m5-fix-j` (this worktree).  Base for the failure: `docs/M5-R-status.md`
§3 (install-consumer gate FAIL on HEAD `95a5c0f`) and `docs/M5-reaudit-report.md` §4
(Clang / G3 / link coexistence), plus `docs/M5-plan.md` §8 and the audit report §9.4,
which make the install-consumer check a **必测门** (mandatory gate).  **CPU: single
core throughout** (`cmake --build build -j1`, `autotools`-free `--jobs 1`,
`AFFINITY_ENGINE_CPUS=1`, no `taskset`).

Numeric sysroot (unchanged, pinned by `scripts/fetch_m5_deps.sh`):
`AFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root`
(HiGHS 1.12.0 / LAPACKE 3.12.1 / OpenBLAS 0.3.32).

## 1. Problem (before)

Line H (`cpp/CMakeLists.txt:46-47`, commit `34cf92e`) exported `find_package(Eigen3 REQUIRED)`
and `target_link_libraries(affinity_engine PUBLIC Eigen3::Eigen gmpxx gmp Threads::Threads)`,
and line G exported the numeric libraries (HiGHS/LAPACKE/OpenBLAS) as PUBLIC link items.
`cpp/cmake/AffinityEngineConfig.cmake.in` only declared `find_dependency(Threads)`, so a
consumer that only had the installed SDK failed at CMake **generate** time.  The exported
interface also leaked absolute sysroot paths (non-relocatable).

Before-state generated `AffinityEngineTargets.cmake` (build tree):

```
INTERFACE_LINK_LIBRARIES "Eigen3::Eigen;gmpxx;gmp;Threads::Threads;/tmp/opencode/m5deps/root/usr/lib/x86_64-linux-gnu/libhighs.so;/tmp/opencode/m5deps/root/usr/lib/x86_64-linux-gnu/liblapacke.a;/tmp/opencode/m5deps/root/usr/lib/x86_64-linux-gnu/libopenblas.so"
INTERFACE_LINK_OPTIONS "-Wl,-rpath,/tmp/opencode/m5deps/root/usr/lib/x86_64-linux-gnu"
```

Before-state gate (`AE_G3_COEXIST=1 python3 -m unittest tests.test_g3_coexist -v`) → **exit 1**:

```
CMake Error at .../AffinityEngineTargets.cmake:61 (set_target_properties):
  The link interface of target "AffinityEngine::affinity_engine" contains:
    Eigen3::Eigen
  but the target was not found.
```

Evidence: `docs/M5-J/logs/before_configure.log`, `before_build.log`,
`before_gate.log`, `before_exported_interface.txt`.

## 2. Fix

| File | Change |
| --- | --- |
| `cpp/cmake/AffinityEngineConfig.cmake.in` | add `find_dependency(Eigen3)` (next to `find_dependency(Threads)`); define the shipped-numerics imported targets `AffinityEngine::m5_{highs,openblas,lapacke}` relative to the package prefix, before `include(AffinityEngineTargets.cmake)` |
| `cpp/cmake/AffinityEngineNumerics.cmake` | resolve the real soname-named artefacts; create imported targets (`AffinityEngine::m5_highs`/`m5_lapacke`/`m5_openblas`); export the target **names** instead of absolute paths (drop the absolute `M5_NUMERIC_RPATH`) |
| `cpp/CMakeLists.txt` | link `${M5_NUMERIC_LIBRARIES}` (imported targets) PUBLIC; runtime rpath expressed as the relocatable generator expression `-Wl,-rpath,$<TARGET_FILE_DIR:AffinityEngine::m5_openblas>`; install the pinned numerics under their sonames into `${CMAKE_INSTALL_LIBDIR}/affinity_engine/numerics` (component `sdk`); pass `PATH_VARS CMAKE_INSTALL_LIBDIR` to `configure_package_config_file` |

The numerics are handled as *declared third-party dependencies of the package*
(shipped inside the SDK, referenced by relocatable imported targets) rather than
hard-coded absolute paths, and Eigen is declared via `find_dependency` — the two
options named in the line-J task.  The fix is metadata/packaging only: it does
**not** change any compiled C++ object.

## 3. After-state evidence

Export (build tree and installed SDK — no absolute paths, only import-prefix /
target-name references):

```
INTERFACE_LINK_LIBRARIES "Eigen3::Eigen;gmpxx;gmp;Threads::Threads;AffinityEngine::m5_highs;AffinityEngine::m5_lapacke;AffinityEngine::m5_openblas"
INTERFACE_LINK_OPTIONS "-Wl,-rpath,$<TARGET_FILE_DIR:AffinityEngine::m5_openblas>"
    INTERFACE_INCLUDE_DIRECTORIES "${_IMPORT_PREFIX}/include"
    IMPORTED_LOCATION_RELEASE "${_IMPORT_PREFIX}/lib/libaffinity_engine.a"
```

`grep -rn '/tmp/opencode/m5deps' <installed-sdk>/lib/cmake/AffinityEngine/` → no hits.
Evidence: `docs/M5-J/logs/after_generated_AffinityEngineConfig.cmake`,
`after_installed_AffinityEngineTargets.cmake`, `after_installed_AffinityEngineTargets-release.cmake`.

SDK install (component `sdk`, `docs/M5-J/logs/after_install.log`, exit 0) now ships:

```
bin/{affinity-extract,ae-frontier,ae-discover,ae-carry,ae-emit}
include/affinity_engine/*.hpp
lib/libaffinity_engine.a
lib/affinity_engine/numerics/{libhighs.so.1, libopenblas.so.0, liblapacke.a}   # new
lib/cmake/AffinityEngine/{AffinityEngineConfig,AffinityEngineConfigVersion,AffinityEngineTargets,AffinityEngineTargets-release}.cmake
share/affinity_engine/support/{BoothMathSign,PartialProductModels,SignedArithmetic}.lean
```

The shipped numerics are byte-identical to the pinned sysroot originals:

```
15fc7b6a6a542c6d24cc7be9c5f4f17539bf1db5b11025cc7bf345e2011cb2d7  lib/affinity_engine/numerics/libhighs.so.1   == sysroot libhighs.so
be2e7d119279836105e0361be92c78dbcd8a6e7357e74339bdbb32a5195ee35e  lib/affinity_engine/numerics/libopenblas.so.0 == sysroot openblas-pthread/libopenblasp-r0.3.32.so
8408e512cc85b0a8b79b096471af35ba34c3a9f1c74d061fed7405afe786c551  lib/affinity_engine/numerics/liblapacke.a
```

### 3.1 Install-consumer gate (mandatory) — PASS

```
AE_G3_COEXIST=1 python3 -m unittest tests.test_g3_coexist -v     # exit 0
test_audit_driver_links_no_engine_symbols ... ok
test_two_libraries_coexist_in_both_include_orders ... ok
Ran 2 tests ... OK
```

Manual clean-environment reproduction (only the SDK on `CMAKE_PREFIX_PATH`):

```
cmake -S tests/g3_coexist -B <b> -DCMAKE_PREFIX_PATH=<installed-sdk> -DCMAKE_BUILD_TYPE=Release   # exit 0
cmake --build <b> -j1                                                                            # exit 0
<b>/coexist  ->  coexistence failures: order-a=0 order-b=0                                        # exit 0
```

Evidence: `docs/M5-J/logs/after_gate.log`, `after_consumer_configure.log`,
`after_consumer_build.log`.

### 3.2 Relocatability

The SDK was copied to a second prefix and the consumer rebuilt:

```
RUNPATH  library runpath: [/tmp/opencode/m5J/sdk-reloc/lib/affinity_engine/numerics]
coexistence failures: order-a=0 order-b=0
```

The rpath tracks the package location; `PACKAGE_PREFIX_DIR` resolves the
numerics from the (moved) config directory.  Evidence: `docs/M5-J/logs/reloc_configure.log`,
`reloc_build.log`.

### 3.3 No regression

- `ctest --output-on-failure -j1` → **10/10** (`golden_aiger/affine/spec/diff/search/frontier`,
  `workspace_p5_1`, `engine_contract_p5`, `g3_consumer`, `candidates_golden`).
- `python3 -m unittest tests.schema.test_cpp_{engine_p5,candidates_golden,golden,frontier_golden}` → **12 OK**.
- Build-tree binaries still resolve the numerics via the generator-expression rpath
  (`readelf -d build/cpp/tests/affinity-candidates-golden | grep RUNPATH` →
  `/tmp/opencode/m5deps/root/usr/lib/x86_64-linux-gnu`).

Evidence: `docs/M5-J/logs/after_ctest.log`, `after_schema_subset.log`.

### 3.4 Artifacts unchanged

No compiled object drifted (same hashes as the line-R candidate lock `M5-R-status.md` §1.2):

```
8781ec3224787766147906ace1f249f7cb8a6b2ace052a3e0c59866662b68c4b  build/cpp/libaffinity_engine.a
e740d20fe74641459e7f2d02b5131b05c1d42cf10f8ddca3d7f17c7e42562b8b  build/cpp/affinity-extract
1dae378824c5bb93ae63689e367106074ddd2e40bfebfc06323960af0c2d75a1  build/cpp/ae-discover
a95ed2937eefa156dbb539ec80476a1bfd2d43b62ab1ab2b75504509bd743782  build/audit/ae-audit
```

SDK package (with shipped numerics) `sdk.tar.gz` sha256
`52ec5cc178a29bd7b183d997ed780d9d37749649d4ecfb695e115028dbe8b4f9`.

## 4. Evidence archive

| File | Content |
| --- | --- |
| `docs/M5-J/logs/before_configure.log`, `before_build.log`, `before_gate.log`, `before_exported_interface.txt` | before-state failure |
| `docs/M5-J/logs/after_configure.log`, `after_build.log`, `after_install.log` | after-state configure/build/install |
| `docs/M5-J/logs/after_generated_AffinityEngineConfig.cmake` | generated package config |
| `docs/M5-J/logs/after_installed_AffinityEngineTargets.cmake`, `after_installed_AffinityEngineTargets-release.cmake` | installed export (relocatable) |
| `docs/M5-J/logs/after_gate.log`, `after_consumer_configure.log`, `after_consumer_build.log` | mandatory gate + clean-env consumer |
| `docs/M5-J/logs/reloc_configure.log`, `reloc_build.log` | relocatability |
| `docs/M5-J/logs/after_ctest.log`, `after_schema_subset.log` | no-regression CTest + schema |

Originals also at `/tmp/opencode/m5J/logs/`.

## 5. Conclusion

Line J fixes the mandatory install-consumer gate that line R recorded as failing
(`docs/M5-R-status.md` §3): the SDK package config now declares `find_dependency(Eigen3)`
and carries the candidate-discovery numerics as relocatable imported targets shipped
inside the SDK, so `find_package(AffinityEngine REQUIRED)` succeeds from an
SDK-only environment and the coexistence consumer builds and runs
(`order-a=0 order-b=0`).  No compiled artifact changed; the fix is confined to the
CMake export/install metadata.
