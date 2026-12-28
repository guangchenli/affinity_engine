# The separate out-of-library audit package (M5 P5b/P5c).
#
# This project is independent of the AffinityEngine SDK: ae-audit shares no code
# with libaffinity_engine and links nothing from it.  It is installed as its own
# component together with the statement-reconstruction schema; the Lean
# toolchain, the foundation and the fixed support modules it compiles are
# installed separately (see the audit-setup target and the packaging docs).
cmake_minimum_required(VERSION 3.20)
if(CMAKE_SOURCE_DIR STREQUAL CMAKE_CURRENT_SOURCE_DIR)
    project(AffinityEngineAudit LANGUAGES CXX)
endif()

option(AFFINITY_ENGINE_AUDIT_INSTALL "Emit install rules for the audit package" ON)

add_executable(ae-audit
    src/audit.cpp
    src/support.cpp)
target_include_directories(ae-audit PRIVATE src)
target_compile_features(ae-audit PRIVATE cxx_std_20)
set_target_properties(ae-audit PROPERTIES POSITION_INDEPENDENT_CODE ON)

# M5 deps phase3: link the vendored CaDiCaL in-process for the raw<->spec miter
# (no exec).  The shared helper is header-only, so ae-audit still links no
# affinity_engine symbol (tests/test_g3_coexist.py).
if(TARGET M5Deps::cadical)
    target_include_directories(ae-audit PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/../cpp/include)
    target_link_libraries(ae-audit PRIVATE M5Deps::cadical)
    target_compile_definitions(ae-audit PRIVATE AE_AUDIT_INPROC_CADICAL=1)
else()
    # Standalone audit build: locate the vendored prefix built by the main tree.
    set(AE_M5_DEPS_PREFIX "${CMAKE_CURRENT_SOURCE_DIR}/../build/deps/prefix" CACHE PATH
        "Vendored M5 deps prefix holding libcadical.a")
    if(EXISTS "${AE_M5_DEPS_PREFIX}/lib/libcadical.a")
        add_library(AE_AUDIT::cadical STATIC IMPORTED)
        set_target_properties(AE_AUDIT::cadical PROPERTIES
            IMPORTED_LOCATION "${AE_M5_DEPS_PREFIX}/lib/libcadical.a"
            INTERFACE_INCLUDE_DIRECTORIES "${AE_M5_DEPS_PREFIX}/include/cadical")
        target_include_directories(ae-audit PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/../cpp/include)
        target_link_libraries(ae-audit PRIVATE AE_AUDIT::cadical)
        target_compile_definitions(ae-audit PRIVATE AE_AUDIT_INPROC_CADICAL=1)
    else()
        message(WARNING "M5 deps: vendored CaDiCaL not found at ${AE_M5_DEPS_PREFIX}; "
                        "ae-audit keeps the external 'cadical' miter")
    endif()
endif()

if(AFFINITY_ENGINE_AUDIT_INSTALL)
    include(GNUInstallDirs)
    install(TARGETS ae-audit RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR} COMPONENT audit)
    install(FILES statement-schema.json
            DESTINATION ${CMAKE_INSTALL_DATADIR}/affinity_engine/audit COMPONENT audit)
    install(FILES ${CMAKE_CURRENT_SOURCE_DIR}/../schemas/axiom-policy.json
            DESTINATION ${CMAKE_INSTALL_DATADIR}/affinity_engine/audit COMPONENT audit)
    # The trusted canonical semantics sources (AEAudit/Semantics.lean,
    # Finish.lean, Check.lean).  The auditor takes a read-only snapshot of these
    # and recompiles them into its private build directory (M5 design §2, §4).
    install(DIRECTORY lean
            DESTINATION ${CMAKE_INSTALL_DATADIR}/affinity_engine/audit COMPONENT audit)
endif()
