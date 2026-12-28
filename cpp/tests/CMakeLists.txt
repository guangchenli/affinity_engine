add_executable(affinity-golden-diff golden_diff.cpp)
target_link_libraries(affinity-golden-diff PRIVATE affinity_engine)

add_executable(affinity-search-golden search_golden.cpp)
target_link_libraries(affinity-search-golden PRIVATE affinity_engine)

add_executable(affinity-frontier-golden frontier_golden.cpp)
target_link_libraries(affinity-frontier-golden PRIVATE affinity_engine)

add_executable(affinity-workspace-test workspace_test.cpp)
target_link_libraries(affinity-workspace-test PRIVATE affinity_engine)

# M5 deps phase4: this test uses only the public API, so it links the
# self-contained shared library (validated by ctest).
add_executable(affinity-engine-contract-test engine_contract_test.cpp)
target_link_libraries(affinity-engine-contract-test PRIVATE affinity_engine_shared)

add_executable(affinity-g3-consumer-test g3_consumer_test.cpp)
target_link_libraries(affinity-g3-consumer-test PRIVATE affinity_engine)

add_executable(affinity-candidates-golden candidates_golden.cpp)
target_link_libraries(affinity-candidates-golden PRIVATE affinity_engine)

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
add_test(NAME golden_frontier
         COMMAND affinity-frontier-golden ${AE_GOLDEN_DIR}/frontier.json)

add_test(NAME workspace_p5_1
         COMMAND affinity-workspace-test)

add_test(NAME engine_contract_p5
         COMMAND affinity-engine-contract-test)

add_test(NAME g3_consumer
         COMMAND affinity-g3-consumer-test)

add_test(NAME candidates_golden
         COMMAND affinity-candidates-golden ${AE_GOLDEN_DIR}/candidates.json)
