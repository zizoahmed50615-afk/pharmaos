#!/usr/bin/env bash
# Which history lines does this repository actually hold?
#
# MEASURED 22 DEC 2026: five unrelated roots exist here, and one of them is main's. main and the
# release branch (integration, feat/*) share NO ancestor, so the one merge the branch rule allows -
# integration into main, once - cannot be a plain merge: git has no base to three-way from, and a
# plain `git merge` produces a tree full of conflicts that reads like a code problem. A lane's clone
# also reported "no merge-base" for a pair that shares a root in this repository, which is why the
# answer has to come from the repository and not from a clone.
#
# Usage: tools/preflight/roots.sh [ref ...]
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT" || exit 1

if [ "$#" -gt 0 ]; then
  for ref in "$@"; do
    sha=$(git rev-parse --verify "$ref" 2>/dev/null) || { echo "$ref: NOT A REF HERE"; continue; }
    root=$(git rev-list --max-parents=0 "$sha" | tail -1)
    echo "$ref -> $sha  root=$root"
  done
  exit 0
fi

echo "roots in this repository (one line per unrelated history):"
for root in $(git rev-list --max-parents=0 --all); do
  refs=$(git for-each-ref --contains "$root" --format='%(refname:short)' | head -6 | tr '\n' ' ')
  echo "  $root  $refs"
done
