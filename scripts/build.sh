#!/usr/bin/env bash
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/.." && pwd)
cd "$root"

usage() {
    cat <<'EOF'
Usage: build.sh [target ...] [-f|--force]

Build the AffinityEngine prerequisites. With no target, builds all of them
in order.

Targets:
    toolchain   compile the bundled Lean/Lake toolchain (toolchain/)
    foundation  compile the shared Lean foundation modules into .olean files
    affine      build the C++ affine extractor at ./affine-extract
    all         toolchain + foundation + affine (default)

Options:
    -f, --force  rebuild even when the artifact already exists
    -h, --help   show this message and exit

Environment:
    CXX                C++ compiler for the affine extractor (default: g++)
    LEAN               Lean executable for the foundation modules
    PAC_SAT_LEAN_DIR   toolchain location (default: toolchain/)
EOF
}

die() { printf 'build: %s\n' "$*" >&2; exit 1; }

targets=()
force=0
for arg in "$@"; do
    case "$arg" in
        -h|--help) usage; exit 0 ;;
        -f|--force) force=1 ;;
        toolchain|foundation|affine|all) targets+=("$arg") ;;
        *) die "unknown target '$arg'" ;;
    esac
done
[ ${#targets[@]} -gt 0 ] || targets=(all)

has_target() {
    local want=$1 t
    for t in "${targets[@]}"; do
        if [ "$t" = "$want" ] || [ "$t" = "all" ]; then return 0; fi
    done
    return 1
}

build_toolchain() {
    local dir="${PAC_SAT_LEAN_DIR:-toolchain}"
    local core="$dir/.lake/build/lib/lean"
    if [ "$force" -eq 0 ] && [ -f "$core/PacSat.olean" ]; then
        printf 'toolchain: up to date\n'
        return 0
    fi
    (
        cd "$dir"
        if [ ! -d .lake/packages ]; then
            lake exe cache get
        fi
        lake build
    )
}

build_foundation() {
    if [ "$force" -eq 0 ] && "$here/build_foundation.sh" --check >/dev/null 2>&1; then
        printf 'foundation: up to date\n'
        return 0
    fi
    "$here/build_foundation.sh"
}

build_affine() {
    if [ "$force" -eq 0 ] && [ -x affine-extract ]; then
        printf 'affine: up to date\n'
        return 0
    fi
    "$here/build_affine.sh"
}

if has_target toolchain; then build_toolchain; fi
if has_target foundation; then build_foundation; fi
if has_target affine; then build_affine; fi
printf 'build: done\n'
