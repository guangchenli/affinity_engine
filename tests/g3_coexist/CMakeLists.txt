# M5 G3 naming/link coexistence regression (plan: a second static library, two
# header include orders, one consumer linking and calling both libraries).
#
# Built from the *installed* SDK via find_package(AffinityEngine); the driver
# test tests/test_g3_coexist.py installs the SDK and points CMAKE_PREFIX_PATH at
# it.  The foreign library defines same-named entities in the global scope (Engine,
# search, read_file) that must not collide with the AffinityEngine ones.
cmake_minimum_required(VERSION 3.20)
project(ae_coexist LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 20)
find_package(AffinityEngine REQUIRED)
add_library(other STATIC other.cpp)
add_executable(coexist consumer_a.cpp consumer_b.cpp)
target_link_libraries(coexist PRIVATE AffinityEngine::affinity_engine other)
