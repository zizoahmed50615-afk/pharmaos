#!/usr/bin/env bash
# Refuse a merge or rebase between two refs that share no ancestor, and say why.
#
# A cross-root merge is a first-contact merge: `--allow-unrelated-histories`, and a deliberate
# decision about which tree wins everywhere the two lines disagree. That decision belongs to a
# person, not to a conflicted worktree that looks like a code problem. This script is the refusal,
# so the next lane gets a sentence instead of a mess.
#
# Usage: tools/preflight/refuse-cross-root.sh <from-ref> <onto-ref>
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT" || exit 1

from="${1:?usage: refuse-cross-root.sh <from-ref> <onto-ref>}"
onto="${2:?usage: refuse-cross-root.sh <from-ref> <onto-ref>}"

a=$(git rev-parse --verify "$from" 2>/dev/null) || { echo "REFUSING: $from is not a ref in this repository"; exit 78; }
b=$(git rev-parse --verify "$onto" 2>/dev/null) || { echo "REFUSING: $onto is not a ref in this repository"; exit 78; }

if base=$(git merge-base "$a" "$b" 2>/dev/null); then
  echo "ok: $from and $onto share ancestor $base"
  exit 0
fi

ra=$(git rev-list --max-parents=0 "$a" | tail -1)
rb=$(git rev-list --max-parents=0 "$b" | tail -1)
cat >&2 <<EOF
REFUSING: $from and $onto share NO ancestor - two unrelated histories.
  $from root: $ra
  $onto root: $rb

A merge between them is a first-contact merge: it needs --allow-unrelated-histories and a
deliberate decision about which tree wins wherever the two lines disagree. That is a person's
decision, not a conflicted worktree's. Do not run a plain merge or rebase across this line.
EOF
exit 78
