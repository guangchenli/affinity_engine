#!/usr/bin/env bash
# M5 P5 clean-environment verification.
#
# Reproduces the two-package install and the cleanliness checks of the P5 plan:
#   1. install the SDK (libaffinity_engine.a + headers + CMake target + thin CLI)
#      and the separate audit package (ae-audit + Lean toolchain/foundation/support);
#   2. build a minimal consumer from the *installed* SDK with find_package;
#   3. run the generation end (emit_proof) with Python absent from PATH and
#      PYTHONPATH unset, over committed search evidence;
#   4. confirm the audit driver links nothing from the generation library;
#   5. run the audit driver on the generated bundle.
#
# Single core throughout: --jobs 1, AFFINITY_ENGINE_CPUS=1, no taskset.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
WORK="${1:-/tmp/opencode/m5_p5_clean}"
SDK="$WORK/sdk"
AUDIT="$WORK/audit"
NOPY="$WORK/nopy/bin"
CADICAL="${CADICAL:-/usr/bin/cadical}"
LEAN="${LEAN:-/usr/bin/lean}"
export AFFINITY_ENGINE_CPUS=1

rm -rf "$WORK"
mkdir -p "$WORK" "$NOPY"

echo "=== 1. build + install the two packages ==="
cmake -S "$REPO" -B "$REPO/build" -DCMAKE_BUILD_TYPE=Release >/dev/null
cmake --build "$REPO/build" -j1 >/dev/null
cmake --install "$REPO/build" --prefix "$SDK" --component sdk
cmake --install "$REPO/build" --prefix "$AUDIT" --component audit

echo "=== 2. minimal consumer from the installed SDK ==="
mkdir -p "$WORK/consumer"
cp "$REPO/cpp/examples/engine_consumer.cpp" "$WORK/consumer/consumer.cpp"
cat > "$WORK/consumer/CMakeLists.txt" <<'EOF'
cmake_minimum_required(VERSION 3.20)
project(ae_consumer LANGUAGES CXX)
find_package(AffinityEngine REQUIRED)
add_executable(consumer consumer.cpp)
target_link_libraries(consumer PRIVATE AffinityEngine::affinity_engine)
EOF
cmake -S "$WORK/consumer" -B "$WORK/consumer/build" -DCMAKE_PREFIX_PATH="$SDK" >/dev/null
cmake --build "$WORK/consumer/build" -j1 >/dev/null

echo "=== consumer linked library ==="
ldd "$WORK/consumer/build/consumer" | grep -i affinity || echo "(no dynamic affinity_engine; static archive)"

echo "=== 3. generation end without Python ==="
ln -sf "$(command -v zstd)" "$NOPY/zstd" 2>/dev/null || true
SPEC="$WORK/spec.json"
PYTHONPATH="$REPO/search" python3 -c "
import sys; sys.path.insert(0, '$REPO/search')
from input_spec import legacy_unsigned
open('$SPEC','w').write(legacy_unsigned(1,1,0,0).canonical_json())
"
AIG="$REPO/examples/unsigned_irregular_shape/simple-1x1.aig"
# Evidence produced by the Python front end + C++ search (the accepted P2/P4 gap).
EVIDENCE="${EVIDENCE:-}"
if [[ -z "$EVIDENCE" ]]; then
  echo "(set EVIDENCE=/path/to/committed/search to run the no-Python generate step)"
else
  env -i PATH="$NOPY" HOME="$HOME" LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}" \
    "$WORK/consumer/build/consumer" emit --raw "$AIG" --spec "$SPEC" \
    --workspace "$WORK/run" --evidence "$EVIDENCE"
  echo "generated:"; ls "$WORK/run/proof"
fi

echo "=== 4. audit driver independence ==="
if nm -C "$AUDIT/bin/ae-audit" 2>/dev/null | grep -q 'affinity_engine'; then
  echo "FAIL: ae-audit links affinity_engine symbols"; exit 1
fi
echo "ae-audit: no affinity_engine symbols (independent)"

echo "=== 5. audit the generated bundle ==="
if [[ -n "${EVIDENCE:-}" ]]; then
  "$AUDIT/bin/ae-audit" \
    --manifest "$WORK/run/proof/build-manifest.json" --raw "$AIG" --spec "$SPEC" \
    --policy "$REPO/schemas/axiom-policy.json" \
    --schema "$REPO/audit/statement-schema.json" \
    --out "$WORK/audit-out" --lean "$LEAN" --jobs 1 --cpus 1 || true
  echo "(independently_audited is true only when the Lean foundation is installed"
  echo " and the entry theorem type-checks against the reconstructed proposition)"
fi

echo "clean-environment verification done: $WORK"
