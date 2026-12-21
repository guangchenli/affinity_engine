cmake_minimum_required(VERSION 3.20)
project(AffinityEngine VERSION 0.1.0 LANGUAGES CXX)

# M5 P1: the C++ public library, its CLI tool and the golden differential
# skeleton.  The Lean auditor is a separate, out-of-library deliverable.
option(AFFINITY_ENGINE_BUILD_TESTS "Build the C++ golden differential tests" ON)
option(AFFINITY_ENGINE_BUILD_TOOLS "Build the thin CLI tools" ON)

if(AFFINITY_ENGINE_BUILD_TESTS)
    enable_testing()
endif()

add_subdirectory(cpp)
