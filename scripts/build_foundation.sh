#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

# Compile the shared Lean foundation sources (lean-foundation/*.lean) into
# .olean files. These are build artifacts and are not tracked; run this once
# after checking out the repository (and again whenever a foundation .lean
# file changes). Requires the bundled toolchain to be built first.
lake_dir=${PAC_SAT_LEAN_DIR:-$(pwd)/toolchain}
core=$lake_dir/.lake/build/lib/lean
if [ ! -f "$core/PacSat.olean" ]; then
  echo "build the bundled toolchain first: (cd $lake_dir && lake build), or set PAC_SAT_LEAN_DIR" >&2
  exit 1
fi

lean=${LEAN:-$(command -v lean || true)}
if [ -z "$lean" ]; then
  echo "set LEAN or put the Lean executable on PATH" >&2
  exit 1
fi

# Modules in dependency order.
modules=(
  OriginalAIG BoothArithmetic CertifiedLRAT IntervalBridge Tseitin
  OrTree FreeCutTruth WeightedTraceGeneric LinearTrace LinearBinding
  ModularWeights CarryArithmetic FreshBoothBase FiniteMux FiniteThreshold
  PairCheck ListAlias AffineCertificate SearchArithmetic TseitinLast
)

pkgpath=
for d in "$lake_dir"/.lake/packages/*/.lake/build/lib/lean; do
  [ -d "$d" ] && pkgpath="$pkgpath:$d"
done

export LEAN_PATH="lean-foundation:$core$pkgpath"
ulimit -s 65536 2>/dev/null || true
for m in "${modules[@]}"; do
  echo "compiling lean-foundation/$m.lean"
  "$lean" -R lean-foundation -o "lean-foundation/$m.olean" "lean-foundation/$m.lean"
done
echo "lean foundation built"
