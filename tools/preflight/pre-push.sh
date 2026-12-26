#!/usr/bin/env bash
# THE CHEAP GATE SET, IN ONE COMMAND, BEFORE A PUSH.
#
# Why this file exists: on the night of 25-26 Dec the tree was pushed four times in twenty minutes, each
# push carrying one fix for one gate, and every push cancelled the runs the one before it had started. Each
# of those reds was found by a command that runs in under a minute. A push is a measurement of the whole
# tree; it is not a way to search for the next thing to fix.
#
# Usage: tools/preflight/pre-push.sh [--from-here <repo-root>]
# Exit: 0 every gate below is green; 1 something is red (its own output is above the line).
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
WEB="$ROOT/apps/web"
API="$ROOT/apps/api"
PY="${PHARMAOS_PYTHON:-$ROOT/.venv/bin/python}"
[ -x "$PY" ] || PY="$(command -v python3)"

fail=0
run() {  # run <label> <dir> <command...>
  local label="$1" dir="$2"; shift 2
  printf '%-30s ' "$label"
  if ( cd "$dir" && "$@" ) >"/tmp/pre-push-${label//[^a-zA-Z0-9]/_}.log" 2>&1; then
    echo OK
  else
    echo FAIL
    tail -6 "/tmp/pre-push-${label//[^a-zA-Z0-9]/_}.log"
    fail=1
  fi
}

run typecheck        "$WEB" npx tsc --noEmit -p tsconfig.json
run check:i18n       "$WEB" npm run --silent check:i18n
run check:copy-register "$WEB" npm run --silent check:copy-register
run check:perm-coverage "$WEB" npm run --silent check:perm-coverage
run check:permission-strings "$WEB" npm run --silent check:permission-strings
run check:three-states "$WEB" npm run --silent check:three-states
run check:manifest   "$WEB" npm run --silent check:manifest
# THE CONTRACT IS A SNAPSHOT OF THE API'S DECLARED SHAPES, so it goes stale the moment a response model
# gains a field - measured on 26 Dec when `accent` was added to PreferencesData and this check was the one
# thing that noticed. It needs a 3.12 interpreter that can import the app.
run check:api-contract "$WEB" env PHARMAOS_PYTHON="$PY" npm run --silent check:api-contract
# black reads the API tree, not the web one.
printf '%-30s ' "black --check"
if ( cd "$API" && "$PY" -m black --check src tests ) >/tmp/pre-push-black.log 2>&1; then
  echo OK
else
  echo FAIL; tail -4 /tmp/pre-push-black.log; fail=1
fi

# HARNESS FILES ARE GATES, AND THIS SET DID NOT LOOK AT THEM. On 26 Dec a push carried a harness edit with a
# parse error in it: eslint names it in seconds, but nothing here read harness/*.mjs, so CI found it twenty
# minutes later on a tree nobody was watching. Every harness/*.mjs that differs from what is already pushed
# is parsed and linted before the push. When this tree cannot name what is pushed, it checks ALL of them -
# more than asked for, never less, because a base that cannot be resolved is not a reason to look at nothing.
HARNESS_BASE="$(git -C "$ROOT" rev-parse --abbrev-ref --symbolic-full-name '@{upstream}' 2>/dev/null || true)"
if [ -n "$HARNESS_BASE" ] && git -C "$ROOT" rev-parse --verify -q "$HARNESS_BASE" >/dev/null 2>&1; then
  mapfile -t HARNESS_CHANGED < <(git -C "$ROOT" diff --name-only "$HARNESS_BASE"...HEAD -- 'apps/web/harness/*.mjs')
  HARNESS_SCOPE="differing from $HARNESS_BASE"
else
  mapfile -t HARNESS_CHANGED < <(cd "$ROOT" && ls apps/web/harness/*.mjs 2>/dev/null)
  HARNESS_SCOPE="ALL of them, because this tree could not name what is already pushed"
fi
printf '%-30s ' "harness lint+parse"
if [ "${#HARNESS_CHANGED[@]}" -eq 0 ]; then
  echo "OK (no harness/*.mjs $HARNESS_SCOPE)"
else
  harness_bad=()
  for f in "${HARNESS_CHANGED[@]}"; do
    node --check "$ROOT/$f" >/tmp/pre-push-harness-node.log 2>&1 || harness_bad+=("node --check $f")
  done
  rel=()
  for f in "${HARNESS_CHANGED[@]}"; do rel+=("${f#apps/web/}"); done
  if ( cd "$WEB" && npx eslint "${rel[@]}" ) >/tmp/pre-push-harness-eslint.log 2>&1; then
    :
  else
    harness_bad+=("eslint ${#rel[@]} file(s)")
    tail -8 /tmp/pre-push-harness-eslint.log
  fi
  if [ "${#harness_bad[@]}" -eq 0 ]; then
    echo "OK (${#rel[@]} file(s) $HARNESS_SCOPE parsed and linted)"
  else
    echo "FAIL (${#harness_bad[@]} problem(s) in ${#rel[@]} file(s) $HARNESS_SCOPE)"
    for b in "${harness_bad[@]}"; do echo "  $b"; done
    tail -4 /tmp/pre-push-harness-node.log 2>/dev/null
    fail=1
  fi
fi

if [ "$fail" -ne 0 ]; then
  echo ""
  echo "PRE-PUSH: at least one gate above is red. Fix them in ONE commit - do not push to find the next one."
  exit 1
fi
echo ""
echo "PRE-PUSH: every cheap gate is green. A push now measures the whole tree, which is what a push is for."
