cmake_minimum_required(VERSION 3.20)
project(AffinityEngine VERSION 0.1.0 LANGUAGES CXX)

# M5 P1: the C++ public library, its CLI tools and the golden differential.
# M5 P5: the out-of-library audit package (ae-audit) is a separate deliverable.
option(AFFINITY_ENGINE_BUILD_TESTS "Build the C++ golden differential tests" ON)
option(AFFINITY_ENGINE_BUILD_TOOLS "Build the thin CLI tools" ON)
option(AFFINITY_ENGINE_BUILD_AUDIT "Build the separate out-of-library audit driver" ON)
option(AFFINITY_ENGINE_SANITIZE "Build with AddressSanitizer + UndefinedBehaviorSanitizer" OFF)
option(AFFINITY_ENGINE_BUILD_FUZZ "Build the LibFuzzer targets (Clang only)" OFF)

if(AFFINITY_ENGINE_SANITIZE)
    add_compile_options(-fsanitize=address,undefined -fno-omit-frame-pointer
                        -fno-sanitize-recover=all -g)
    add_link_options(-fsanitize=address,undefined)
endif()

if(AFFINITY_ENGINE_BUILD_TESTS)
    enable_testing()
endif()

# M5 deps phase2: vendored, version-locked dependencies (static + PIC).  Built
# before the C++ library so its imported targets (M5Deps::*) are defined.
add_subdirectory(deps)

add_subdirectory(cpp)

if(AFFINITY_ENGINE_BUILD_FUZZ)
    add_subdirectory(cpp/fuzz)
endif()

if(AFFINITY_ENGINE_BUILD_AUDIT)
    add_subdirectory(audit)
endif()

include(GNUInstallDirs)

# The audit package is installed separately from the SDK (M5 P5b): the Lean
# toolchain, the foundation and the fixed support modules ship with ae-audit, so
# generation and audit can be distributed independently.
install(DIRECTORY lean-foundation
        DESTINATION ${CMAKE_INSTALL_DATADIR}/affinity_engine/audit
        COMPONENT audit)
install(DIRECTORY toolchain
        DESTINATION ${CMAKE_INSTALL_DATADIR}/affinity_engine/audit
        COMPONENT audit)
