include(GNUInstallDirs)

set(AFFINITY_ENGINE_SOURCES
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

find_package(Threads REQUIRED)

# The internal static library.  It keeps every detail/ symbol available to the
# in-tree tools and golden tests; it is not installed in phase4 (the SDK ships
# the self-contained shared library instead).
add_library(affinity_engine STATIC ${AFFINITY_ENGINE_SOURCES})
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
# M5 deps phase2/phase3: vendor the numeric, integer, SAT and compression
# dependencies instead of using system GMP/Eigen/HiGHS, the `cadical`/`zstd`
# CLIs or a numeric sysroot.  Eigen (header-only SVD), GMP/GMPXX (integer trace
# solver) and HiGHS (LP/MIP) are static + PIC from deps/; CaDiCaL 2.1.3 is
# linked in-process (no exec) and zstd 1.5.7 is linked as libzstd.
target_link_libraries(affinity_engine PUBLIC
    M5Deps::eigen M5Deps::gmpxx M5Deps::gmp M5Deps::highs Threads::Threads)
target_link_libraries(affinity_engine PRIVATE M5Deps::cadical M5Deps::zstd)
add_dependencies(affinity_engine m5_vendored_deps)

# M5 deps phase4: the self-contained shared library.  It is built from the same
# sources, links the vendored static + PIC dependencies straight into the .so,
# and hides their symbols with --exclude-libs,ALL, so the only NEEDED entries
# are the C/C++ runtime.  CXX_VISIBILITY_PRESET hidden keeps every internal
# detail/ symbol local; only the public AE_API declarations are exported.
add_library(affinity_engine_shared SHARED ${AFFINITY_ENGINE_SOURCES})
set_target_properties(affinity_engine_shared PROPERTIES
    POSITION_INDEPENDENT_CODE ON
    OUTPUT_NAME affinity_engine
    EXPORT_NAME affinity_engine
    CXX_VISIBILITY_PRESET hidden
    VISIBILITY_INLINES_HIDDEN ON)
target_compile_features(affinity_engine_shared PUBLIC cxx_std_20)
target_compile_definitions(affinity_engine_shared PRIVATE AFFINITY_ENGINE_SHARED_EXPORTS=1)
target_include_directories(affinity_engine_shared PUBLIC
    $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
    $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>)
target_link_libraries(affinity_engine_shared PRIVATE
    M5Deps::eigen M5Deps::gmpxx M5Deps::gmp M5Deps::highs
    M5Deps::cadical M5Deps::zstd Threads::Threads)
add_dependencies(affinity_engine_shared m5_vendored_deps)
if(UNIX AND NOT APPLE)
    # Fail the link if any symbol is unresolved, and localise every vendored
    # static archive's symbols so the exported dynamic symbol table is exactly
    # the public API.
    target_link_options(affinity_engine_shared PRIVATE
        "-Wl,--no-undefined" "-Wl,--exclude-libs,ALL")
endif()

if(AFFINITY_ENGINE_BUILD_TOOLS)
    # Thin CLI: the affine extractor the Python search still drives.  main() is
    # built separately and never enters the library (P1.3).
    add_executable(affinity-extract "${CMAKE_CURRENT_SOURCE_DIR}/../search/affine_extract.cpp")
    target_link_libraries(affinity-extract PRIVATE affinity_engine)
    set_target_properties(affinity-extract PROPERTIES OUTPUT_NAME affinity-extract)

    # M5 P1.4 call sample: the public header only, linked against the shared
    # self-contained library.
    add_executable(affinity-minimal-consumer examples/minimal_consumer.cpp)
    target_link_libraries(affinity-minimal-consumer PRIVATE affinity_engine_shared)

    # M5 P5 call sample: drives search / emit_proof / prove_unaudited through
    # the public Engine (used by tests/schema/test_cpp_engine_p5.py); linked
    # against the shared library.  Not installed.
    add_executable(affinity-engine-consumer examples/engine_consumer.cpp)
    target_link_libraries(affinity-engine-consumer PRIVATE affinity_engine_shared)

    # M5 P2 hybrid search driver: C++ carry edges + terminal over a Python
    # frontier.  Uses the internal detail/ API, so it links the static library.
    # Not installed; the public library stays entry-point free.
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

# M5 deps phase4: the SDK ships the self-contained shared library; the exported
# target AffinityEngine::affinity_engine is the .so and needs no vendored static
# archives, no numeric sysroot and no find_dependency of its own.
install(TARGETS affinity_engine_shared
    EXPORT AffinityEngineTargets
    ARCHIVE DESTINATION ${CMAKE_INSTALL_LIBDIR} COMPONENT sdk
    LIBRARY DESTINATION ${CMAKE_INSTALL_LIBDIR} COMPONENT sdk
    RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR} COMPONENT sdk)

# The thin CLI is part of the SDK; generation needs no Python, Lean or solver.
if(AFFINITY_ENGINE_BUILD_TOOLS)
    install(TARGETS affinity-extract
        RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR} COMPONENT sdk)

    # M5 line I: the pure C++ chain CLIs (frontier -> discover -> carry -> emit)
    # ship with the SDK so the generation end runs without the source tree, Python,
    # Lean or any in-process helper.  M5 deps phase3: they are statically linked
    # (vendored deps absorbed), so no $ORIGIN numeric runpath is needed.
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
    include/affinity_engine/export.hpp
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
