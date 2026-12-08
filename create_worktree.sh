#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: create_worktree.sh <branch> [worktree-path]

Create a git worktree and link the bundled Lean toolchain dependencies
(mathlib and friends) from the main worktree so `lake build` reuses the
already-downloaded/compiled packages instead of cloning and rebuilding them.

Arguments:
    branch         Branch to check out (created from the current HEAD if it
                   does not already exist)
    worktree-path  Where to create the worktree
                   (default: ../<repo-name>_<branch>)

Options:
    -h, --help     Show this message and exit

Environment:
    LEAN_PACKAGES_SRC  Override the source .lake/packages directory
                       (default: <main-worktree>/toolchain/.lake/packages)
EOF
}

die() { printf 'create_worktree: %s\n' "$*" >&2; exit 1; }

case "${1:-}" in
    -h|--help) usage; exit 0 ;;
esac
[ $# -ge 1 ] || { usage >&2; exit 1; }

branch=$1
worktree=${2:-}

git rev-parse --git-dir >/dev/null 2>&1 || die "not inside a git repository"

# The first porcelain entry is the main worktree.
main_root=$(git worktree list --porcelain | awk 'NR==1 { sub(/^worktree /, ""); print }')
[ -n "$main_root" ] || die "could not determine the main worktree"

repo_name=$(basename "$main_root")
if [ -z "$worktree" ]; then
    worktree="$(dirname "$main_root")/${repo_name}_${branch}"
fi

[ -e "$worktree" ] && die "worktree path already exists: $worktree"

if git show-ref --verify --quiet "refs/heads/$branch"; then
    git worktree add "$worktree" "$branch"
else
    git worktree add -b "$branch" "$worktree"
fi

src=${LEAN_PACKAGES_SRC:-"$main_root/toolchain/.lake/packages"}
[ -d "$src" ] || die "Lean packages not found at $src (build the toolchain in the main worktree first: (cd \"$main_root/toolchain\" && lake build))"

lake_dir="$worktree/toolchain/.lake"
mkdir -p "$lake_dir"
dest="$lake_dir/packages"
if [ -e "$dest" ] || [ -L "$dest" ]; then
    die "destination already exists: $dest"
fi

ln -s "$src" "$dest"
printf 'Linked  %s\n     -> %s\n' "$dest" "$src"
printf 'Worktree ready at %s\n' "$worktree"
