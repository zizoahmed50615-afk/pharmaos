#!/usr/bin/env bash
# Run every guard in tools/preflight/invariant-guards.txt, with its reason printed above it.
#
# The list is a FILE rather than a list in this script because the chain's population is the thing
# that keeps going wrong: a guard that lives in a script is a guard nobody adds to, and the reason it
# exists is lost the moment the person who added it stops reading the diff.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
LIST="$ROOT/tools/preflight/invariant-guards.txt"
[ -f "$LIST" ] || { echo "run-invariant-guards: $LIST is missing - an empty guard list is not a pass" >&2; exit 2; }
cd "$ROOT"
fail=0
count=0
while IFS= read -r line; do
  case "$line" in ''|\#*) continue ;; esac
  case "$line" in *" ||| "*) ;; *) echo "run-invariant-guards: a line has no ' ||| ' reason: $line" >&2; exit 2 ;; esac
  cmd="${line%% ||| *}"
  why="${line#* ||| }"
  count=$((count + 1))
  echo "   guard $count: $why"
  if ! bash -c "$cmd" >/tmp/invariant-guard.$$.log 2>&1; then
    echo "   FAIL  $why" >&2
    tail -12 /tmp/invariant-guard.$$.log >&2
    fail=1
  fi
done < "$LIST"
rm -f /tmp/invariant-guard.$$.log
if [ "$fail" = 1 ]; then
  echo "land: a cross-file invariant is broken. The batch's own tests cannot see this one - fix it before landing." >&2
  exit 1
fi
echo "   $count invariant guard(s) green"
