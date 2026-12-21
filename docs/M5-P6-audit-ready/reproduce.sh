#!/usr/bin/env bash
# M5 P6 candidate reproduction (single core: --jobs 1 --cpus 1).
#
# Every step is bounded and logs to $LOGS.  Run from the repository root.
# Prerequisites: Python 3.14, Lean 4.31.0 (lean/lake on PATH), CaDiCaL 2.1.3,
# GMP, g++ 15 (SDK), optional clang 21 (sanitizer/fuzz).
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1

export AFFINITY_ENGINE_CPUS=1
export PYTHONPATH="$PWD/search${PYTHONPATH:+:$PYTHONPATH}"
export LEAN="${LEAN:-/usr/bin/lean}"
export PAC_SAT_LEAN_DIR="${PAC_SAT_LEAN_DIR:-$PWD/toolchain}"
export AE_EMIT="$PWD/build/cpp/ae-emit"
export AE_CARRY="$PWD/build/cpp/ae-carry"
export AE_AUDIT="$PWD/build/audit/ae-audit"
export AE_GOLDEN_DIFF="$PWD/build/cpp/tests/affinity-golden-diff"
export AE_SEARCH_GOLDEN="$PWD/build/cpp/tests/affinity-search-golden"
export AE_ENGINE_P5="$PWD/build/cpp/affinity-engine-consumer"
export AE_EXTRACT="$PWD/build/cpp/affinity-extract"

LOGS="${LOGS:-/tmp/opencode/m5p6-reproduce}"
mkdir -p "$LOGS"

run() { echo "### $*"; "$@" >"$LOGS/$1.log" 2>&1; echo "exit=$?"; }

# --- G0 ---------------------------------------------------------------------
( cd toolchain && lake build )                                     # same-version PacSat
bash scripts/build_affine.sh
bash scripts/build_foundation.sh
bash scripts/build_foundation.sh --check
python3 -m unittest discover -s tests -v                           # expect 575 OK, 42 skipped
python3 -m unittest discover -s tests/differential -v              # expect 17 OK
AE_F2_REPLAY=1 python3 -m unittest discover -s tests/schema -v     # expect 150 OK, 2 skipped

cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
      -DAFFINITY_ENGINE_BUILD_TESTS=ON -DAFFINITY_ENGINE_BUILD_TOOLS=ON \
      -DAFFINITY_ENGINE_BUILD_AUDIT=ON
cmake --build build -j1
( cd build && ctest --output-on-failure )                          # expect 8/8

# --- G2 ---------------------------------------------------------------------
python3 scripts/freeze_inputs.py --check                           # F2 27/27
python3 -m unittest tests.test_m4_w14_b3b1 tests.test_m4_w16_fixes \
    tests.test_m4_w17_fixes tests.test_m4_w19_fixes \
    tests.schema.test_f2_bindings tests.schema.test_artifacts -v
python3 scripts/m5_p4_cross_replay.py --case irr-simple-1x1-b0 \
    --case fixed-simple-4x3-a0-b5 --out "$LOGS/p4-xreplay"
AE_M4_W14_E2E=1 python3 -m unittest tests.test_m4_w14_b3b1.ShadowingRootE2ETest -v
AE_M4_W17_E2E=1 python3 -m unittest tests.test_m4_w17_fixes.AggregateShadowingE2ETest -v
AE_M4_CERT=1 python3 -m unittest tests.test_fixed_mac_certificate -v
AE_M4_W5_TERMINAL=1 AE_M4_W6_DAG=1 AE_M4_W9_RADIX8=1 \
    python3 -m unittest tests.test_m4_w5_terminal tests.test_m4_w6_dag \
        tests.test_m4_w9_radix8_compact -v
AE_SIGNED_MAC_AUDIT=1 AE_SIGNED_ASSUME=1 \
    python3 -m unittest tests.test_signed_mac tests.test_conditional_end_to_end -v
AE_M4_AST_AUDIT=1 AE_M4_ROW_AUDIT=1 AE_M4_W10_E2E=1 AE_M4_W12_E2E=1 AE_WORD_FIX_E2E=1 \
    python3 -m unittest tests.test_m4_w2_ast_shared tests.test_m4_w2_row_geometry \
        tests.test_m4_w10_bindings tests.test_m4_w12_fixes tests.test_word_aggregate_identity -v
AE_WORD_E2E=1 python3 -m unittest \
    tests.test_word_end_to_end.WordEndToEndTest.test_mac_words_narrow_equal_wide_c -v
AE_WORD_E2E=1 python3 -m unittest tests.schema.test_cpp_engine_p5 -v

# --- G3 ---------------------------------------------------------------------
GCC_DIR=/usr/lib/gcc/x86_64-linux-gnu/15
cmake -S . -B build-asan -DCMAKE_BUILD_TYPE=Debug \
      -DCMAKE_CXX_COMPILER=clang++ -DCMAKE_C_COMPILER=clang \
      -DCMAKE_CXX_FLAGS="--gcc-install-dir=$GCC_DIR" -DAFFINITY_ENGINE_SANITIZE=ON \
      -DAFFINITY_ENGINE_BUILD_TESTS=ON -DAFFINITY_ENGINE_BUILD_TOOLS=ON \
      -DAFFINITY_ENGINE_BUILD_AUDIT=OFF
cmake --build build-asan -j1
( cd build-asan && ASAN_OPTIONS=detect_leaks=1:abort_on_error=1 \
      UBSAN_OPTIONS=print_stacktrace=1:halt_on_error=1 ctest --output-on-failure )   # 8/8

cmake -S . -B build-fuzz -DCMAKE_BUILD_TYPE=Debug \
      -DCMAKE_CXX_COMPILER=clang++ -DCMAKE_C_COMPILER=clang \
      -DCMAKE_CXX_FLAGS="--gcc-install-dir=$GCC_DIR" -DAFFINITY_ENGINE_SANITIZE=ON \
      -DAFFINITY_ENGINE_BUILD_FUZZ=ON -DAFFINITY_ENGINE_BUILD_TESTS=OFF \
      -DAFFINITY_ENGINE_BUILD_TOOLS=OFF -DAFFINITY_ENGINE_BUILD_AUDIT=OFF
cmake --build build-fuzz -j1
for t in fuzz_aiger fuzz_json fuzz_dimacs fuzz_lrat; do
    corpus="cpp/fuzz/corpus/${t#fuzz_}"
    "./build-fuzz/cpp/fuzz/$t" "$corpus" -runs=50000 -max_len=4096
done
echo "done; logs in $LOGS"
