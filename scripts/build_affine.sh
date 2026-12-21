#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
# The affine extractor CLI links the AffinityEngine static library sources
# directly for the Python-driven search.  The full CMake build (cpp/CMakeLists.txt)
# produces the installed AffinityEngine::affinity_engine target instead.
exec "${CXX:-g++}" -std=c++20 -O2 -I cpp/include \
  search/affine_extract.cpp cpp/src/aig.cpp cpp/src/affine.cpp cpp/src/io.cpp \
  -lgmpxx -lgmp -o affine-extract
