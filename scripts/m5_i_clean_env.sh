#!/usr/bin/env bash
# M5 line I clean-environment verification (P5 completion condition).
#
# After building and installing the two packages, the *source tree* is moved out
# of reach: the pure C++ chain is run from a scratch area that contains only
#   * the installed SDK        (<prefix>/bin/ae-frontier, ae-discover, ae-carry,
#                               ae-emit, affinity-extract, lib/, share/support),
#   * the installed audit pkg  (<prefix>/bin/ae-audit + share/affinity_engine/audit),
#   * the frozen inputs        (raw AIG, canonical spec, front-end records),
# with Python removed from PATH and PYTHONPATH unset.  The generation end
# (ae-emit prepare-lean + ae-audit) then runs without Python or Lean in-process
# helpers, and the *independent* ae-audit (which links no generation symbol)
# confirms the bundle.
#
# CPU budget: single core throughout (--jobs 1, AFFINITY_ENGINE_CPUS=1, no taskset).
#
# Usage:  scripts/m5_i_clean_env.sh [WORK] [CASE]
#   CASE in {fixed-simple-4x3-a0-b5, irr-simple-1x1-b0, signed-mac-2x2-c2}
# Env overrides: CADICAL, LEAN, PAC_SAT_LEAN_DIR.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
WORK="${1:-/tmp/opencode/m5_i_clean}"
CASE="${2:-fixed-simple-4x3-a0-b5}"
SDK="$WORK/sdk"
AUDIT="$WORK/audit"
INPUTS="$WORK/inputs"
NOPY="$WORK/nopy/bin"
export AFFINITY_ENGINE_CPUS=1
export LEAN="${LEAN:-/usr/bin/lean}"
export CADICAL="${CADICAL:-/usr/bin/cadical}"

case "$CASE" in
  fixed-simple-4x3-a0-b5) RAW="examples/fixed_bits/and-4x3-a0fixed.aig" ;;
  irr-simple-1x1-b0)      RAW="examples/unsigned_irregular_shape/simple-1x1.aig" ;;
  signed-mac-2x2-c2)      RAW="examples/signed_mac/signed-mac-2x2-c2.aig" ;;
  *) echo "unknown case $CASE" >&2; exit 2 ;;
esac

rm -rf "$WORK"
mkdir -p "$WORK" "$INPUTS/records" "$NOPY" "$WORK/foundation" "$WORK/foundation-logs"

echo "=== 1. build + install the two packages (the only step using the source tree) ==="
cmake -S "$REPO" -B "$REPO/build" -DCMAKE_BUILD_TYPE=Release \
      -DAFFINITY_ENGINE_BUILD_TESTS=ON -DAFFINITY_ENGINE_BUILD_TOOLS=ON \
      -DAFFINITY_ENGINE_BUILD_AUDIT=ON \
      -DAFFINITY_ENGINE_NUMERIC_SYSROOT="${AFFINITY_ENGINE_NUMERIC_SYSROOT:-/tmp/opencode/m5deps/root}" \
      >"$WORK/cmake-configure.log" 2>&1
cmake --build "$REPO/build" -j1 >"$WORK/cmake-build.log" 2>&1
cmake --install "$REPO/build" --prefix "$SDK" --component sdk >"$WORK/install-sdk.log" 2>&1
cmake --install "$REPO/build" --prefix "$AUDIT" --component audit >"$WORK/install-audit.log" 2>&1

echo "=== 2. freeze the inputs out of the source tree ==="
cp "$REPO/$RAW" "$INPUTS/raw.aig"
cp "$REPO/tests/fixtures/m5i/$CASE/input-spec.json" "$INPUTS/records/input-spec.json"
cp "$REPO/tests/fixtures/m5i/$CASE/splice.json" "$INPUTS/records/splice.json"
cp "$REPO/tests/fixtures/m5i/$CASE/repairs.json" "$INPUTS/records/repairs.json"
cp "$AUDIT/share/affinity_engine/audit/statement-schema.json" "$INPUTS/statement-schema.json"
cp "$AUDIT/share/affinity_engine/audit/axiom-policy.json" "$INPUTS/axiom-policy.json"

# The declared Lean toolchain (PacSat + Mathlib oleans) is a separately installed
# dependency (M5-P2-status §4); the fixed foundation is compiled here from the
# audit package sources into the scratch area.
PACSAT="${PAC_SAT_LEAN_DIR:-/home/phil/development/affinity_engine/toolchain}"
[ -f "$PACSAT/.lake/build/lib/lean/PacSat.olean" ] || { echo "PacSat oleans not found under $PACSAT" >&2; exit 2; }
LEANPATH_ALL="$PACSAT/.lake/build/lib/lean"
for d in "$PACSAT"/.lake/packages/*/.lake/build/lib/lean; do [ -d "$d" ] && LEANPATH_ALL="$LEANPATH_ALL:$d"; done
cp "$AUDIT/share/affinity_engine/audit/lean-foundation"/*.lean "$WORK/foundation/"
FOUNDATION_MODULES="OriginalAIG BoothArithmetic CertifiedLRAT IntervalBridge Tseitin OrTree FreeCutTruth \
WeightedTraceGeneric LinearTrace LinearBinding ModularWeights CarryArithmetic FreshBoothBase FiniteMux \
AffineFrontier FiniteThreshold PairCheck ListAlias AffineCertificate SearchArithmetic TseitinLast WordAggregation"
echo "compiling the fixed foundation from the installed audit package"
ulimit -s 65536 2>/dev/null || true
for m in $FOUNDATION_MODULES; do
  LEAN_PATH="$WORK/foundation:$LEANPATH_ALL" "$LEAN" -R "$WORK/foundation" \
      -o "$WORK/foundation/$m.olean" "$WORK/foundation/$m.lean" >"$WORK/foundation-logs/$m.log" 2>&1 \
      || { echo "foundation module $m failed; see $WORK/foundation-logs/$m.log" >&2; exit 3; }
done
LEAN_PATH_ASSEMBLY="$WORK/foundation:$LEANPATH_ALL"

echo "=== 3. a Python-free, source-tree-free PATH ==="
for prog in "$CADICAL" "$(command -v zstd)" "$LEAN"; do ln -sf "$prog" "$NOPY/$(basename "$prog")"; done
echo "isolated PATH: $NOPY ($(ls "$NOPY" | tr '\n' ' '))"

echo "=== 4. run the pure C++ chain with only the installed packages ==="
run_isolated() {
  env -i PATH="$NOPY" HOME="$HOME" AFFINITY_ENGINE_CPUS=1 \
      LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}" "$@"
}
cd "$WORK"
run_isolated "$SDK/bin/ae-frontier" "$INPUTS/raw.aig" \
    --input-spec "$INPUTS/records/input-spec.json" \
    --splice "$INPUTS/records/splice.json" \
    --repairs "$INPUTS/records/repairs.json" \
    --out "$WORK/frontier" >"$WORK/step1-frontier.log" 2>&1
run_isolated "$SDK/bin/ae-discover" "$INPUTS/raw.aig" "$WORK/frontier" \
    --out "$WORK/candidates" --jobs 1 >"$WORK/step2-discover.log" 2>&1
run_isolated "$SDK/bin/ae-carry" "$INPUTS/raw.aig" \
    --frontier "$WORK/frontier" --roster "$WORK/candidates/candidate-roster.json" \
    --out "$WORK" --solver "$CADICAL" --checker "" --seconds 16 --conflicts 5000000 \
    --jobs 1 >"$WORK/step3-carry.log" 2>&1
run_isolated "$SDK/bin/ae-emit" prepare-lean "$INPUTS/raw.aig" "$WORK" "$WORK/proof" \
    --solver "$CADICAL" --support-dir "$SDK/share/affinity_engine/support" \
    >"$WORK/step4-emit.log" 2>&1
run_isolated "$AUDIT/bin/ae-audit" --manifest "$WORK/proof/build-manifest.json" \
    --raw "$INPUTS/raw.aig" --spec "$INPUTS/records/input-spec.json" \
    --policy "$INPUTS/axiom-policy.json" --schema "$INPUTS/statement-schema.json" \
    --trusted-lean "$AUDIT/share/affinity_engine/audit/lean" \
    --out "$WORK/audit" --lean "$LEAN" --lean-path "$LEAN_PATH_ASSEMBLY" \
    --jobs 1 --cpus 1 >"$WORK/step5-audit.log" 2>&1

echo "=== 5. results ==="
python3 - "$WORK" <<'PY'
import json, sys
from pathlib import Path
w = Path(sys.argv[1])
res = json.loads((w / 'terminal' / 'result.json').read_text())
print('search terminal attempts:', len(res.get('attempts', [])),
      'closed_by_external_screen:', res.get('closed_by_external_screen'))
idx = json.loads((w / 'audit' / 'index.json').read_text())
print('independently_audited:', idx['independently_audited'],
      'audit_theorem:', idx['audit_theorem'],
      'axiom_violations:', idx['axiom_violations'])
gen = json.loads((w / 'proof' / 'build-manifest.json').read_text())
print('producer audit target:', gen['audit_theorem'])
assert res.get('closed_by_external_screen'), 'search did not close'
assert idx['independently_audited'], 'audit did not confirm'
assert gen['audit_theorem'].startswith('AffinityEngine.End2End.'), gen['audit_theorem']
print('clean-environment verification OK')
PY

echo "=== 6. audit-driver independence (links nothing from the generation library) ==="
if nm -C "$AUDIT/bin/ae-audit" 2>/dev/null | grep -q 'affinity_engine'; then
  echo "FAIL: ae-audit links affinity_engine symbols"; exit 1
fi
echo "ae-audit: no affinity_engine symbols (independent)"

# Prove Python is absent from the isolated environment used above.
env -i PATH="$NOPY" /bin/sh -c 'command -v python3 python >/dev/null 2>&1 && { echo "FAIL: python on isolated PATH"; exit 1; } || echo "isolated PATH: python absent"'
echo "clean-environment verification done: $WORK ($CASE)"
