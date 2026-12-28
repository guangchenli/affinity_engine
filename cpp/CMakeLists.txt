include(GNUInstallDirs)

# The AffinityEngine static library target.  The installed target is
# AffinityEngine::affinity_engine, built position independent so it can be
# linked into a shared object (M5 P1.3/P5).
add_library(affinity_engine STATIC
    src/aig.cpp
    src/affine.cpp
    src/bitvec.cpp
    src/candidates.cpp
    src/emit.cpp
    src/emit_math.cpp
    src/emit_word.cpp
    src/engine.cpp
    src/frontier.cpp
    src/io.cpp
    src/json.cpp
    src/pyrng.cpp
    src/search.cpp
    src/search_edges.cpp
    src/search_groups.cpp
    src/search_refine.cpp
    src/search_recovery.cpp
    src/run.cpp
    src/run_word.cpp
    src/sha256.cpp
    src/spec.cpp
    src/workspace.cpp
    src/zstd_io.cpp)
add_library(AffinityEngine::affinity_engine ALIAS affinity_engine)

set_target_properties(affinity_engine PROPERTIES
    POSITION_INDEPENDENT_CODE ON
    OUTPUT_NAME affinity_engine
    CXX_VISIBILITY_PRESET hidden
    VISIBILITY_INLINES_HIDDEN ON)

target_compile_features(affinity_engine PUBLIC cxx_std_20)
target_include_directories(affinity_engine PUBLIC
    $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
    $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>)

find_package(Threads REQUIRED)
# M5 deps phase2/phase3: vendor the numeric, integer, SAT and compression
# dependencies instead of using system GMP/Eigen/HiGHS, the `cadical`/`zstd`
# CLIs or a numeric sysroot.  Eigen (header-only SVD), GMP/GMPXX (integer trace
# solver) and HiGHS (LP/MIP) are static + PIC from deps/; CaDiCaL 2.1.3 is
# linked in-process (no exec) and zstd 1.5.7 is linked as libzstd.  No public
# header exposes any of them (M5 P1.3), so they stay link-only.
target_link_libraries(affinity_engine PUBLIC
    M5Deps::eigen M5Deps::gmpxx M5Deps::gmp M5Deps::highs Threads::Threads)
target_link_libraries(affinity_engine PRIVATE M5Deps::cadical M5Deps::zstd)
add_dependencies(affinity_engine m5_vendored_deps)

if(AFFINITY_ENGINE_BUILD_TOOLS)
    # Thin CLI: the affine extractor the Python search still drives.  main() is
    # built separately and never enters the static library (P1.3).
    add_executable(affinity-extract "${CMAKE_CURRENT_SOURCE_DIR}/../search/affine_extract.cpp")
    target_link_libraries(affinity-extract PRIVATE affinity_engine)
    set_target_properties(affinity-extract PROPERTIES OUTPUT_NAME affinity-extract)

    # M5 P1.4 call sample: depends on the public header only.
    add_executable(affinity-minimal-consumer examples/minimal_consumer.cpp)
    target_link_libraries(affinity-minimal-consumer PRIVATE affinity_engine)

    # M5 P5 call sample: drives search / emit_proof / prove_unaudited through
    # the public Engine (used by tests/schema/test_cpp_engine_p5.py).  Not
    # installed; it is an adapter, not part of the SDK.
    add_executable(affinity-engine-consumer examples/engine_consumer.cpp)
    target_link_libraries(affinity-engine-consumer PRIVATE affinity_engine)

    # M5 P2 hybrid search driver: C++ carry edges + terminal over a Python
    # frontier.  Not installed; the public library stays entry-point free.
    add_executable(ae-carry tools/ae_carry.cpp)
    target_link_libraries(ae-carry PRIVATE affinity_engine)

    # M5 P4 proof-source driver: the C++ side of the search/emit_*.py
    # generators.  Not installed; the public library stays entry-point free.
    add_executable(ae-emit tools/ae_emit.cpp)
    target_link_libraries(ae-emit PRIVATE affinity_engine)

    # M5 P4 4.7 hybrid proof drivers (run_with_lean / run_word).  Not installed.
    add_executable(ae-run tools/ae_run.cpp)
    target_link_libraries(ae-run PRIVATE affinity_engine)

    # M5 P1 harness adapter: argv[1] names the reference Python runner.
    add_executable(affinity-run tools/affinity_run.cpp)
    target_link_libraries(affinity-run PRIVATE affinity_engine)

    # M5 line F frontier driver: the weighted-frontier / row-geometry front end.
    # Not installed; the public library stays entry-point free.
    add_executable(ae-frontier tools/ae_frontier.cpp)
    target_link_libraries(ae-frontier PRIVATE affinity_engine)

    # M5 G candidate-discovery driver: the C++ run_carry_discovery over a frozen
    # frontier package.  Not installed; the public library stays entry-point free.
    add_executable(ae-discover tools/ae_discover.cpp)
    target_link_libraries(ae-discover PRIVATE affinity_engine)
endif()

if(AFFINITY_ENGINE_BUILD_TESTS)
    add_subdirectory(tests)
endif()

include(CMakePackageConfigHelpers)

install(TARGETS affinity_engine
    EXPORT AffinityEngineTargets
    ARCHIVE DESTINATION ${CMAKE_INSTALL_LIBDIR} COMPONENT sdk
    LIBRARY DESTINATION ${CMAKE_INSTALL_LIBDIR} COMPONENT sdk
    RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR} COMPONENT sdk)

# M5 deps phase2: the vendored static dependencies ship inside the SDK so the
# installed AffinityEngine link interface resolves without a numeric sysroot or
# any system GMP/HiGHS.  The companion AffinityEngineConfig.cmake redefines the
# imported targets relative to the package prefix.
set(M5_DEPS_SHIP_DIR "${CMAKE_INSTALL_LIBDIR}/affinity_engine/deps")
install(FILES
    "${M5_DEPS_PREFIX}/lib/libgmp.a"
    "${M5_DEPS_PREFIX}/lib/libgmpxx.a"
    "${M5_DEPS_PREFIX}/lib/libhighs.a"
    "${M5_DEPS_PREFIX}/lib/libcadical.a"
    "${M5_DEPS_PREFIX}/lib/libzstd.a"
    DESTINATION ${M5_DEPS_SHIP_DIR} COMPONENT sdk)

# The thin CLI is part of the SDK; generation needs no Python, Lean or solver.
if(AFFINITY_ENGINE_BUILD_TOOLS)
    install(TARGETS affinity-extract
        RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR} COMPONENT sdk)

    # M5 line I: the pure C++ chain CLIs (frontier -> discover -> carry -> emit)
    # ship with the SDK so the generation end runs without the source tree, Python,
    # Lean or any in-process helper.  They never enter the static library.
    # M5 deps phase2: the numeric dependencies are now static PIC archives linked
    # into these binaries, so no $ORIGIN numerics runpath is needed.
    install(TARGETS ae-frontier ae-discover ae-carry ae-emit
        RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR} COMPONENT sdk)

    # M5 design §2: the fixed Lean support modules (BoothMathSign /
    # PartialProductModels / SignedArithmetic) are owned by the *audit* package
    # (installed from audit/lean), not copied into the generated proof bundle, so
    # the SDK no longer ships a second copy under affinity_engine/support.
endif()

# Only the public headers are installed; detail/ is internal (M5 P1.3).
install(FILES
    include/affinity_engine/version.hpp
    include/affinity_engine/types.hpp
    include/affinity_engine/engine.hpp
    DESTINATION ${CMAKE_INSTALL_INCLUDEDIR}/affinity_engine COMPONENT sdk)

install(EXPORT AffinityEngineTargets
    NAMESPACE AffinityEngine::
    DESTINATION ${CMAKE_INSTALL_LIBDIR}/cmake/AffinityEngine
    COMPONENT sdk)

configure_package_config_file(
    cmake/AffinityEngineConfig.cmake.in
    ${CMAKE_CURRENT_BINARY_DIR}/AffinityEngineConfig.cmake
    INSTALL_DESTINATION ${CMAKE_INSTALL_LIBDIR}/cmake/AffinityEngine
    PATH_VARS CMAKE_INSTALL_LIBDIR)
write_basic_package_version_file(
    ${CMAKE_CURRENT_BINARY_DIR}/AffinityEngineConfigVersion.cmake
    VERSION ${PROJECT_VERSION}
    COMPATIBILITY SameMajorVersion)
install(FILES
    ${CMAKE_CURRENT_BINARY_DIR}/AffinityEngineConfig.cmake
    ${CMAKE_CURRENT_BINARY_DIR}/AffinityEngineConfigVersion.cmake
    DESTINATION ${CMAKE_INSTALL_LIBDIR}/cmake/AffinityEngine
    COMPONENT sdk)
