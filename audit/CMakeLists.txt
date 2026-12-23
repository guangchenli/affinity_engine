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
