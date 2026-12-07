#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
exec "${CXX:-g++}" -std=c++20 -O2 -I cpp/include \
  search/p63_cold_affine_extract.cpp cpp/affine.cpp cpp/file_io.cpp \
  -lgmpxx -lgmp -o affine-extract
