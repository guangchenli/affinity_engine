# M5 G3 fuzz targets.  Built only when AFFINITY_ENGINE_BUILD_FUZZ=ON (Clang,
# LibFuzzer).  Each links the instrumented static library (configure the parent
# with -DAFFINITY_ENGINE_SANITIZE=ON -DCMAKE_CXX_COMPILER=clang++).
set(AE_FUZZ_TARGETS fuzz_aiger fuzz_json fuzz_dimacs fuzz_lrat)

foreach(target ${AE_FUZZ_TARGETS})
    add_executable(${target} ${target}.cpp)
    target_link_libraries(${target} PRIVATE affinity_engine)
    target_compile_options(${target} PRIVATE -fsanitize=fuzzer,address,undefined
                                             -fno-sanitize-recover=all -g)
    target_link_options(${target} PRIVATE -fsanitize=fuzzer,address,undefined)
endforeach()

# Optional seed corpora: a few small, well-formed inputs so the fuzzers reach the
# parsing bodies.  Missing directories are simply skipped.
set(AE_FUZZ_CORPUS "${CMAKE_SOURCE_DIR}/cpp/fuzz/corpus")
foreach(target ${AE_FUZZ_TARGETS})
    string(REPLACE "fuzz_" "" name ${target})
    if(EXISTS "${AE_FUZZ_CORPUS}/${name}")
        add_test(NAME ${target}
                 COMMAND ${target} "${AE_FUZZ_CORPUS}/${name}" -runs=20000 -max_len=4096)
    else()
        add_test(NAME ${target} COMMAND ${target} -runs=20000 -max_len=4096)
    endif()
endforeach()
