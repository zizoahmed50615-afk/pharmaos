#!/usr/bin/env bash
# EVERY FILE THIS PUSH TOUCHES, JUDGED BY THE CHECK THAT OWNS ITS KIND.
#
# WHY THIS EXISTS, in five instances from one night (30 Dec 2026), each caught by a gate after a push and
# none by the person who pushed:
#   * a docstring re-flowed to satisfy check:text-guards left apps/api/src/pharmaos_api/cli.py at 101
#     characters and the ruff ratchet went red on the next Queue check;
#   * a patch of aria-labels satisfied the field gate and did not type-check;
#   * a workflow fix wrote its state file inside the checkout, so the certificate step refused the tree;
#   * the same fix read RUNNER_TEMP under `set -u` in a test's fixed environment, so the carry-back step
#     died before it called the recorder;
#   * eleven E501s landed in apps/api/tests/test_record_gate_verdict.py, which the ratchet counts at a
#     per-file allowance of zero.
# Five verbal rules did not stop the sixth. This is the rule as a command.
#
# WHAT IT DOES. Takes the files the commits being pushed touch (git diff --name-only <base>...HEAD, plus
# anything uncommitted unless --committed-only), groups them by kind, and runs the check that owns each
# kind over exactly that list. A file no check owns is NAMED rather than skipped: silence about a file is
# how a file nobody checks reads as checked.
#
# WHAT IT DOES NOT DO, named rather than implied: it does not run the rendered gates (they need a bundle
# and a browser), it does not run the API suite (the container gate does that on the sha), and it cannot
# know about a check that exists but is not listed below - a new kind of file means a new line here.
#
# USAGE: tools/preflight/check-touched.sh [base] [--committed-only]
#        base defaults to origin/main.
set -uo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
BASE=origin/main
COMMITTED_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --committed-only) COMMITTED_ONLY=1 ;;
    *) BASE="$arg" ;;
  esac
done

cd "$ROOT" || exit 2
# THE BASE REF MUST BE CURRENT, and a local origin/main is not: pushes here go by URL, so the ref is
# only as fresh as the last fetch. Fetched rather than trusted.
git fetch --no-tags --quiet origin "+refs/heads/main:refs/remotes/origin/main" 2>/dev/null || true
if ! git rev-parse --verify --quiet "$BASE" > /dev/null; then
  echo "check-touched: REFUSING - $BASE is not a ref this clone knows; pass the base explicitly" >&2
  exit 2
fi

mapfile -t FILES < <(
  {
    git diff --name-only "${BASE}...HEAD"
    if [ "$COMMITTED_ONLY" = "0" ]; then
      git diff --name-only
      git diff --name-only --cached
      git ls-files --others --exclude-standard
    fi
  } | sed '/^$/d' | sort -u
)

if [ "${#FILES[@]}" -eq 0 ]; then
  echo "check-touched: nothing between $BASE and HEAD, and nothing uncommitted. Nothing to judge."
  exit 0
fi

echo "check-touched: $BASE...HEAD plus working tree - ${#FILES[@]} file(s)"
printf '  %s\n' "${FILES[@]}"

python_files=(); web_files=(); workflow_files=(); shell_files=(); owned_elsewhere=(); unowned=()
for f in "${FILES[@]}"; do
  case "$f" in
    *.py) python_files+=("$f") ;;
    apps/web/*.ts | apps/web/*.tsx | apps/web/*.mjs | apps/web/*.js) web_files+=("$f") ;;
    .github/workflows/*.yml | .github/workflows/*.yaml) workflow_files+=("$f") ;;
    *.sh) shell_files+=("$f") ;;
    tools/design-rules/*.json | apps/web/scripts/gate.mjs) owned_elsewhere+=("$f") ;;
    *) unowned+=("$f") ;;
  esac
done

fail=0
ran=0
run() { # run <label> <dir> <command...>
  local label=$1 dir=$2; shift 2
  ran=$((ran + 1))
  printf '\n== %s\n' "$label"
  if ( cd "$ROOT/$dir" && "$@" ); then printf '   PASS %s\n' "$label"
  else printf '   FAIL %s\n' "$label"; fail=$((fail + 1)); fi
}

PY312="$ROOT/apps/api/.venv/bin/python"
if [ "${#python_files[@]}" -gt 0 ]; then
  if [ -x "$PY312" ]; then
    # FROM THE REPO ROOT AND WITH FULL PATHS: the list can hold a python file from anywhere, and a
    # prefix-stripping shortcut silently mis-paths every file that is not under apps/api.
    run "ruff over the touched python" . "$PY312" -m ruff check "${python_files[@]}"
    run "black over the touched python" . "$PY312" -m black --check "${python_files[@]}"
  else
    printf '\n-- NOT MEASURED: apps/api/.venv/bin/python is missing, so ruff and black could not run over %s\n' \
      "${#python_files[@]} python file(s)"
  fi
  run "the ruff ratchet" . "$ROOT/apps/api/.venv/bin/python" tools/lint-rules/check_ruff.py \
    --ratchet tools/lint-rules/ruff.ratchet.json
fi

if [ "${#workflow_files[@]}" -gt 0 ]; then
  # THE SUITE'S CONFTEST REFUSES WITHOUT A QA DATABASE, so the same environment the suite expects is
  # exported here rather than left to whoever runs this script.
  export PHARMAOS_ENV=test
  export PYTHONPATH="$ROOT/apps/api/src"
  export TEST_DATABASE_URL="${TEST_DATABASE_URL:-postgresql://postgres@localhost:55432/pharmaos_qa_x}"
  export PHARMAOS_QA_PORT="${PHARMAOS_QA_PORT:-55432}"
  run "the tests that execute the workflow's own blocks" apps/api "$PY312" -m pytest \
    tests/test_gate_verdict_is_carried.py tests/test_gate_carry_rule.py tests/test_gate_claim.py \
    tests/test_api_gate_measured_paths.py tests/test_gate_last_green.py -q
fi

if [ "${#web_files[@]}" -gt 0 ]; then
  run "typecheck over the touched web tree" apps/web npx tsc --noEmit -p tsconfig.json
  run "the register's own question about itself" apps/web node ../../tools/design-rules/check-gate-manifest.mjs
fi

if [ "${#owned_elsewhere[@]}" -gt 0 ]; then
  run "the gate register and its audits" apps/web node ../../tools/design-rules/check-gate-manifest.mjs
fi

if [ "${#shell_files[@]}" -gt 0 ]; then
  if command -v shellcheck > /dev/null; then
    run "shellcheck over the touched shell" . shellcheck "${shell_files[@]}"
  else
    printf '\n-- NOT MEASURED: shellcheck is not installed here, so %s shell file(s) were not judged\n' \
      "${#shell_files[@]}"
  fi
fi

if [ "${#unowned[@]}" -gt 0 ]; then
  printf '\n-- NO CHECK OWNS THESE, named rather than skipped:\n'
  printf '     %s\n' "${unowned[@]}"
fi

printf '\ncheck-touched: %d check(s) run, %d failed\n' "$ran" "$fail"
[ "$fail" -eq 0 ] || exit 1
