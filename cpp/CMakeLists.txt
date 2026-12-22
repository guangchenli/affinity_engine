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
    src/workspace.cpp)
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
# Eigen is the header-only linear-algebra backend for the carry-group fit
# (M5 P1.1); the integer trace solver stays in GMP/GMPXX.  Both are declared
# link dependencies of the exported target (M5 P1.2).
find_package(Eigen3 REQUIRED)
target_link_libraries(affinity_engine PUBLIC Eigen3::Eigen gmpxx gmp Threads::Threads)

# M5 G numeric layer: Eigen / LAPACKE(DGELSD) / OpenBLAS / HiGHS.  The numerics
# are exported as relocatable imported targets and ship inside the SDK (M5 line
# J); Eigen is a build-time include only, because no public header exposes it
# (M5 P1.3).
set(AFFINITY_ENGINE_NUMERIC_SYSROOT "" CACHE PATH
    "Sysroot holding HiGHS/LAPACKE/OpenBLAS for the candidate-discovery port")
include("${CMAKE_CURRENT_SOURCE_DIR}/cmake/AffinityEngineNumerics.cmake")
target_include_directories(affinity_engine PRIVATE ${EIGEN3_INCLUDE_DIRS} ${M5_NUMERIC_INCLUDE_DIRS})
target_link_libraries(affinity_engine PUBLIC ${M5_NUMERIC_LIBRARIES})
# The runtime rpath for the shipped numerics is expressed as a generator
# expression over the imported target, so the exported interface stays
# relocatable (for an installed consumer it resolves to the SDK's shipped
# numerics directory).  It is scoped to the *install* interface only: the SDK's
# own tools link this target while they are built (not installed), so they must
# not bake the build-tree sysroot path into their RUNPATH.  Each SDK tool gets a
# relocatable ``$ORIGIN`` install rpath instead (see AFFINITY_ENGINE_BUILD_TOOLS).
if(UNIX)
    target_link_options(affinity_engine INTERFACE
        "$<INSTALL_INTERFACE:-Wl,-rpath,$<TARGET_FILE_DIR:AffinityEngine::m5_openblas>>")
endif()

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

# M5 line J: the pinned numerics ship inside the SDK (relocatable) under their
# sonames, so the installed AffinityEngine link interface needs no absolute
# paths and the consumer needs no separate numeric sysroot.  The companion
# AffinityEngineConfig.cmake redefines the imported targets relative to the
# package prefix.
install(FILES "${M5_HIGHS_REALPATH}"
    DESTINATION ${M5_NUMERIC_SHIP_DIR} RENAME "${M5_HIGHS_SONAME}" COMPONENT sdk)
install(FILES "${M5_OPENBLAS_REALPATH}"
    DESTINATION ${M5_NUMERIC_SHIP_DIR} RENAME "${M5_OPENBLAS_SONAME}" COMPONENT sdk)
install(FILES "${M5_LAPACKE_REALPATH}"
    DESTINATION ${M5_NUMERIC_SHIP_DIR} RENAME "${M5_LAPACKE_SONAME}" COMPONENT sdk)

# The thin CLI is part of the SDK; generation needs no Python, Lean or solver.
if(AFFINITY_ENGINE_BUILD_TOOLS)
    install(TARGETS affinity-extract
        RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR} COMPONENT sdk)

    # M5 line I: the pure C++ chain CLIs (frontier -> discover -> carry -> emit)
    # ship with the SDK so the generation end runs without the source tree, Python,
    # Lean or any in-process helper.  They never enter the static library.
    install(TARGETS ae-frontier ae-discover ae-carry ae-emit
        RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR} COMPONENT sdk)

    # M5 line D3: the SDK's own CLI tools must find the shipped numerics relative
    # to their install prefix (relocatable), so installing only the SDK suffices.
    # The exported link interface above bakes the *build-tree* sysroot path into
    # its consumers (including these tools) via a generator expression evaluated
    # at build time; that absolute path must be replaced in the installed
    # binaries.  ``$ORIGIN`` is the installed bin directory, so the SDK numerics
    # directory is ``../<M5_NUMERIC_SHIP_DIR>``.
    if(UNIX)
        set(_ae_sdk_rpath "$ORIGIN/../${M5_NUMERIC_SHIP_DIR}")
        foreach(_tool affinity-extract ae-frontier ae-discover ae-carry ae-emit)
            set_target_properties(${_tool} PROPERTIES
                INSTALL_RPATH "${_ae_sdk_rpath}"
                INSTALL_RPATH_USE_LINK_PATH OFF)
        endforeach()
    endif()

    # Fixed Lean support modules the proof-source generator copies into the
    # generated source (BoothMathSign / PartialProductModels / SignedArithmetic).
    # They are sources only; the Lean toolchain/foundation are distributed with
    # the audit package (M5 P5).
    install(FILES
        ${CMAKE_CURRENT_SOURCE_DIR}/../search/BoothMathSign.lean
        ${CMAKE_CURRENT_SOURCE_DIR}/../search/PartialProductModels.lean
        ${CMAKE_CURRENT_SOURCE_DIR}/../search/SignedArithmetic.lean
        DESTINATION ${CMAKE_INSTALL_DATADIR}/affinity_engine/support COMPONENT sdk)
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
