#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

# Modules in dependency order.
modules=(
  OriginalAIG BoothArithmetic CertifiedLRAT IntervalBridge Tseitin
  OrTree FreeCutTruth WeightedTraceGeneric AffineFrontier LinearTrace LinearBinding
  ModularWeights CarryArithmetic FreshBoothBase FiniteMux FiniteThreshold
  PairCheck ListAlias AffineCertificate SearchArithmetic TseitinLast
  WordAggregation
)

lake_dir=${PAC_SAT_LEAN_DIR:-$(pwd)/toolchain}
core=$lake_dir/.lake/build/lib/lean

check_only=0
case "${1:-}" in
  --check) check_only=1 ;;
  "") ;;
  *) echo "usage: build_foundation.sh [--check]" >&2; exit 2 ;;
esac

foundation_ready() {
  [ -f "$core/PacSat.olean" ] || return 1
  local m
  for m in "${modules[@]}"; do
    [ -f "lean-foundation/$m.olean" ] || return 1
  done
  return 0
}

if [ "$check_only" -eq 1 ]; then
  foundation_ready
  exit $?
fi

if [ ! -f "$core/PacSat.olean" ]; then
  echo "build the bundled toolchain first: (cd $lake_dir && lake build), or set PAC_SAT_LEAN_DIR" >&2
  exit 1
fi

lean=${LEAN:-$(command -v lean || true)}
if [ -z "$lean" ]; then
  echo "set LEAN or put the Lean executable on PATH" >&2
  exit 1
fi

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
