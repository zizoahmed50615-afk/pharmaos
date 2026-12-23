#!/usr/bin/env bash
# THE PUSH CANNOT HAPPEN WITHOUT THE ARM HAVING RUN.
#
# WHY THIS EXISTS. On 23 Dec a returns patch landed at e2260a87 with four new ruff findings in
# return_service.py. pre-land.sh had the arm the whole time - `python: ruff ratchet`, line 90 - and
# the patch was landed without invoking pre-land at all: the checks that ran were a hand-picked set
# (pytest, tsc, eslint, prettier, i18n) and the ratchet was not among them. The gate was not
# missing; it was not run. A gate you choose per patch is a gate that runs when you remember it,
# and the same person chooses the subset every time, so the misses are systematic rather than
# random. CI caught it one push later, which costs a full run and puts a red in a place nobody is
# watching the tree from.
#
# So the wrapper is the discipline. It runs pre-land's arms first and refuses on any red, and it
# refuses when the run reported NO arm, because a wrapper that silently skips an arm recreates the
# exact problem one level up.
#
# WHAT IT DOES NOT DO: it does not decide which arms a patch needs. It takes the same mode pre-land
# takes (--js, --api, or nothing for both), and it prints how many arms actually ran so a mode that
# selected nothing is visible rather than assumed.
#
# Usage:  tools/preflight/push.sh --api origin HEAD:refs/heads/branch
#         tools/preflight/push.sh --js  <git push arguments>
#         tools/preflight/push.sh       <git push arguments>      # both halves
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
MODE="all"

case "${1:-}" in
  --js|--api|--all) MODE="$1"; shift ;;
esac

if [ "$#" -eq 0 ]; then
  echo "REFUSING: no push target. Usage: push.sh [--js|--api|--all] <git push arguments>" >&2
  exit 2
fi

log="$(mktemp)"
echo "== pre-land (mode: $MODE) - the arms run before anything leaves this machine"
bash "$ROOT/tools/preflight/pre-land.sh" "$MODE" 2>&1 | tee "$log"
status="${PIPESTATUS[0]}"

arms="$(grep -cE '^-- .* OK$' "$log" || true)"
echo "== arms that ran: $arms"
if [ "$arms" -eq 0 ]; then
  echo "REFUSING TO PUSH: pre-land reported no arm. An arm set of zero is not a pass - it is a run" >&2
  echo "that measured nothing, which is the defect this wrapper exists to stop." >&2
  rm -f "$log"
  exit 1
fi
if [ "$status" -ne 0 ]; then
  echo "REFUSING TO PUSH: pre-land failed (exit $status); the failing arms are named above." >&2
  rm -f "$log"
  exit 1
fi

rm -f "$log"
echo "== pre-land green ($arms arms). Pushing: git push $*"
git -C "$ROOT" push "$@"
