#!/usr/bin/env bash
set -euo pipefail

# Orca setup hook (see orca.yaml): link the primary checkout's bundled Lean
# toolchain dependencies into the new worktree so `lake build` reuses the
# already downloaded/compiled packages. Orca exports:
#   ORCA_ROOT_PATH      primary checkout path
#   ORCA_WORKTREE_PATH  new worktree path
# LEAN_PACKAGES_SRC may override the source .lake/packages directory.

main_root=${ORCA_ROOT_PATH:-${CONDUCTOR_ROOT_PATH:-}}
worktree=${ORCA_WORKTREE_PATH:-}
exec "$(dirname "$0")/link_lean_packages.sh" "$main_root" "$worktree"
