#!/usr/bin/env bash
# M5 G: fetch and extract the pinned numeric dependencies for the candidate
# discovery port.  There is no root on the verification host, so the .deb
# packages are downloaded (apt-get download, version-pinned) and unpacked into a
# local sysroot instead of installed system-wide.  Every artefact is verified
# against a recorded SHA-256 before it is accepted (M5-plan P1.2 dependency
# ledger).
#
# Usage:  scripts/fetch_m5_deps.sh [SYSROOT]
#         (default SYSROOT: build/third_party/sysroot)
# Then:   cmake -DAFFINITY_ENGINE_NUMERIC_SYSROOT="$SYSROOT" ...
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SYSROOT="${1:-$HERE/build/third_party/sysroot}"
ARCH="x86_64-linux-gnu"
STAGE="$(mktemp -d /tmp/m5deps.XXXXXX)"
trap 'rm -rf "$STAGE"' EXIT

# Package=version plus the frozen SHA-256 of the downloaded .deb.
PACKAGES=(
  "libhighs-dev=1.12.0+ds1-3ubuntu1|10aff864f9a955d043a46589e5f45d86099e7d3e206bcf57e02a6b0763f1f282"
  "libhighs1=1.12.0+ds1-3ubuntu1|2ef189bc2e2c1f1eb47c2514ca3d8ecbca934baa92bf3cb830011da5341996fd"
  "liblapack-dev=3.12.1-7ubuntu1|b206154b63bc63a3483e34ee62a81b21d43231b6a9719a9d5de2cf7957b9ac56"
  "liblapack3=3.12.1-7ubuntu1|f0893023771313599c1fe132dcbbfefa2a1d0a5db77654400f369f2e73325ed1"
  "liblapacke-dev=3.12.1-7ubuntu1|275844f2842ac502182f51cac1bb9fc190bb732989db59d2791697e69577de8e"
  "liblapacke=3.12.1-7ubuntu1|8253a8d68c52c0de2f70be1e903fe20032c73b95d3990bf03e0c3f827946b31f"
  "libopenblas-dev=0.3.32+ds-5|437e83632e209279152848ffa59eca1678c4d8f3e731fab43a45d91991fa5e3e"
  "libopenblas0=0.3.32+ds-5|75da691093f766ba0dd037e2792238fd111c2066a41e75c5fd8547b9b17b549a"
  "libopenblas0-pthread=0.3.32+ds-5|50b0ff9cf93ead2cee575807f77c3a534efb4fe5083f17a05c66e64964c1dd48"
  "libblas3=3.12.1-7ubuntu1|09cfdecf627a16e180938d81cb4208c519097f2434744ea6c93c919fa2049578"
)

echo "M5 numeric sysroot: $SYSROOT"
mkdir -p "$SYSROOT"

for entry in "${PACKAGES[@]}"; do
  spec="${entry%%|*}"
  want="${entry##*|}"
  ( cd "$STAGE" && apt-get download "$spec" >/dev/null 2>&1 )
  deb="$STAGE/$(ls "$STAGE" | grep -E "^${spec%%=*}_.*_amd64\.deb$" | head -1)"
  got="$(sha256sum "$deb" | cut -d' ' -f1)"
  if [ "$got" != "$want" ]; then
    echo "SHA-256 mismatch for $spec" >&2
    echo "  want $want" >&2
    echo "  got  $got" >&2
    exit 1
  fi
  dpkg-deb -x "$deb" "$SYSROOT"
done

# OpenBLAS ships as libopenblas.so.0 under openblas-pthread/; expose the linker
# and runtime names the imported targets expect.
lib="$SYSROOT/usr/lib/$ARCH"
ln -sf "openblas-pthread/libopenblas.so.0" "$lib/libopenblas.so"
ln -sf "openblas-pthread/libopenblas.so.0" "$lib/libopenblas.so.0"

echo "M5 numeric dependencies staged under $SYSROOT"
echo "  Eigen: system /usr/include/eigen3 (header-only)"
echo "  LAPACKE: $lib/liblapacke.a (+ OpenBLAS lapack symbols)"
echo "  HiGHS:   $lib/libhighs.so"
