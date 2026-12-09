#!/usr/bin/env bash
set -euo pipefail

# Link a checkout's bundled Lean toolchain dependencies (mathlib and friends)
# into a worktree so `lake build` reuses the already downloaded/compiled
# packages instead of cloning and rebuilding them. Shared by the Orca setup
# hook (scripts/orca_create_worktree.sh) and the manual worktree helper
# (scripts/create_worktree_manual.sh).
#
# Usage: link_lean_packages.sh <main-root> <worktree>
# Environment:
#   LEAN_PACKAGES_SRC  Override the source .lake/packages directory
#                      (default: <main-root>/toolchain/.lake/packages)

die() { printf 'link_lean_packages: %s\n' "$*" >&2; exit 1; }

main_root=${1:-}
worktree=${2:-}
[ -n "$main_root" ] || die "main checkout path is required"
[ -n "$worktree" ] || die "worktree path is required"

src=${LEAN_PACKAGES_SRC:-"$main_root/toolchain/.lake/packages"}
[ -d "$src" ] || die "Lean packages not found at $src (build the toolchain in the main worktree first: (cd \"$main_root/toolchain\" && lake build))"

lake_dir="$worktree/toolchain/.lake"
mkdir -p "$lake_dir"
dest="$lake_dir/packages"
if [ -L "$dest" ]; then
    [ "$(readlink "$dest")" = "$src" ] && { printf 'Already linked %s -> %s\n' "$dest" "$src"; exit 0; }
    die "destination already exists: $dest"
elif [ -e "$dest" ]; then
    die "destination already exists: $dest"
fi

ln -s "$src" "$dest"
printf 'Linked  %s\n     -> %s\n' "$dest" "$src"
