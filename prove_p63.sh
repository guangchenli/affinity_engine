#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")" && pwd)"
usage='Usage: prove_p63.sh INPUT.aig [/tmp/NEW-OUTPUT] [--output-index N] [--product-bit K] [--model auto|radix8|radix4|simple]'
if [[ "${1:-}" == --help ]]; then
    printf '%s\n' "$usage"
    exit 0
fi
raw="${1:?$usage}"
shift
out=
if [[ $# -gt 0 && "$1" != --* ]]; then
    out="$1"
    shift
fi
out="${out:-$(mktemp -d /tmp/powsca-cold.XXXXXXXX)/result}"
lean="${LEAN:-$(command -v lean || true)}"
solver="${CADICAL:-$(command -v cadical || true)}"
lake_project="${PAC_SAT_LEAN_DIR:-$root/toolchain}"
if [[ ! -x "$lean" || ! -x "$solver" ]]; then
    echo 'Set LEAN and CADICAL to the executables.' >&2; exit 2
fi
if [[ ! -f "$lake_project/.lake/build/lib/lean/PacSat.olean" ]]; then
    echo 'First build the bundled toolchain with (cd toolchain && lake build), or set PAC_SAT_LEAN_DIR.' >&2
    exit 2
fi
[[ -x "$root/affine-extract" ]] || "$root/build_affine.sh"
paths=(--lean-path "$root/lean-foundation" --lean-path "$lake_project/.lake/build/lib/lean")
while IFS= read -r path; do paths+=(--lean-path "$path"); done < <(find "$lake_project/.lake/packages" -path '*/build/lib/lean' -type d)
echo "Proof output: $out"
exec python3 "$root/search/run_with_lean.py" "$raw" --out "$out" --lean "$lean" \
    --solver "$solver" --affine-extractor "$root/affine-extract" --jobs "${JOBS:-4}" \
    --solver-seconds "${SAT_SECONDS:-16}" "${paths[@]}" "$@"
