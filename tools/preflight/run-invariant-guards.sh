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
not_run=()
while IFS= read -r line; do
  case "$line" in ''|\#*) continue ;; esac
  case "$line" in *" ||| "*) ;; *) echo "run-invariant-guards: a line has no ' ||| ' reason: $line" >&2; exit 2 ;; esac
  cmd="${line%% ||| *}"
  rest="${line#* ||| }"
  why="${rest%% ||| *}"
  needs=""
  case "$rest" in *" ||| "*) needs="${rest##* ||| }" ;; esac
  count=$((count + 1))
  echo "   guard $count: $why"
  # A GUARD THAT DECLARES IT NEEDS A DATABASE, ON A TREE WITH NONE, HAS NOT FAILED - IT HAS ABSTAINED, and an
  # abstention is recorded and carried. The chain used to call it a broken invariant and stop at step 7, which
  # is why steps 8 to 12 never ran on a tree without a database.
  if [ "$needs" = "requires: db" ] && [ -z "${TEST_DATABASE_URL:-}" ]; then
    not_run+=("guard $count: $why")
    echo "   NOT RUN  guard $count needs a database and TEST_DATABASE_URL is not set" >&2
    continue
  fi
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
if [ "${#not_run[@]}" -gt 0 ]; then
  echo "   $((count - ${#not_run[@]})) of $count invariant guard(s) green, ${#not_run[@]} not run:"
  for entry in "${not_run[@]}"; do echo "     - $entry"; done
  echo "   NOT AN ALL-CLEAR: a guard that did not run has not passed."
  # 78 IS THIS TREE'S "NOT MEASURED", SO THE CALLER CAN RECORD IT RATHER THAN GUESS FROM A SENTENCE.
  exit 78
fi
echo "   $count invariant guard(s) green"
