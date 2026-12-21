add_executable(affinity-golden-diff golden_diff.cpp)
target_link_libraries(affinity-golden-diff PRIVATE affinity_engine)

add_executable(affinity-search-golden search_golden.cpp)
target_link_libraries(affinity-search-golden PRIVATE affinity_engine)

set(AE_GOLDEN_DIR "${CMAKE_SOURCE_DIR}/tests/schema/golden")

add_test(NAME golden_aiger
         COMMAND affinity-golden-diff aiger ${AE_GOLDEN_DIR}/aiger_cases.json)
add_test(NAME golden_affine
         COMMAND affinity-golden-diff affine ${AE_GOLDEN_DIR}/affine_linear.json)
add_test(NAME golden_spec
         COMMAND affinity-golden-diff spec ${AE_GOLDEN_DIR}/legacy_fixtures.json)
add_test(NAME golden_diff
         COMMAND affinity-golden-diff diff ${AE_GOLDEN_DIR}/python_cpp_diff.json)
add_test(NAME golden_search
         COMMAND affinity-search-golden ${AE_GOLDEN_DIR}/search_edge.json)
