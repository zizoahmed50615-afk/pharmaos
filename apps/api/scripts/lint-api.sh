#!/usr/bin/env bash
# THE ONLY DEFINITION OF A LINT PASS FOR apps/api.
#
# WHY THIS EXISTS. Twice in one hour a local check was narrower than the job it
# stood in for, and the second one cost a red on a required check: I ran
# `ruff format` and the job also runs `black`, and the two disagree on how a
# `cur.execute("""...""")` call is broken. A habit is not a fix. The fix is that
# there is one definition, it lives here, and the CI job calls it instead of
# listing tools of its own. "I ran the lint" now means this file and nothing else.
#
# WHAT IT RUNS, IN ORDER, ON THE PATHS THE JOB USES:
#   1. ruff check --select F821  src tests ../../tools/catalog-egypt   (a name that does not exist)
#   2. the ruff ratchet          the whole population, with its recorded debt
#   3. black --check             src tests
#   4. ruff format --check       the python files this branch touches
#
# WHY 4 IS SCOPED AND 3 IS NOT. Measured on this tree: `black --check src tests`
# is clean over 880 files, and `ruff format --check src tests` would reformat 243
# of them. The project enforces black; ruff format is the newer formatter and
# disagrees with black on some constructs. Making ruff format a whole-tree gate
# would mean a 243-file reformat nobody ordered, so it is a gate on the files a
# branch touches - which is exactly where the disagreement bit, and where a new
# file must satisfy both formatters.
#
# Exit 0 only when every step passes. A step that cannot run prints NOT MEASURED
# and fails: a lint pass that silently skips a tool is the defect this file is.
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1
PY="${PY:-python}"
status=0
failed=()

run() { # run <label> <command...>
  local label="$1"
  shift
  echo "== $label"
  if "$@"; then
    echo "-- PASS: $label"
  else
    local code=$?
    echo "-- FAIL: $label (exit $code)"
    failed+=("$label")
    status=1
  fi
}

run "1/4 ruff check --select F821" \
  "$PY" -m ruff check --select F821 src tests ../../tools/catalog-egypt

run "2/4 ruff ratchet (the recorded debt, per file)" \
  "$PY" ../../tools/lint-rules/check_ruff.py --ratchet ../../tools/lint-rules/ruff.ratchet.json

run "3/4 black --check src tests" \
  "$PY" -m black --check src tests

echo "== 4/4 ruff format --check on the files this branch touches"
# THE BASE, AND WHY IT HAS THREE ARMS. A merge base with origin/main is the honest
# base; a shallow clone has none, and a gate that silently skips in a shallow clone
# is the defect this file exists to remove. So it falls back to the head commit's
# own files, which every clone can produce, and it prints which arm it used.
base="$(git merge-base HEAD origin/main 2>/dev/null || true)"
if [ -n "$base" ]; then
  echo "-- base: merge-base with origin/main ($(git rev-parse --short "$base"))"
  mapfile -t touched < <(git diff --name-only --diff-filter=ACMR "$base" -- src tests \
    | grep -E '\.py$' | sed 's#^apps/api/##' || true)
elif git rev-parse -q --verify HEAD^1 >/dev/null 2>&1 && [ "$(git rev-list --parents -n1 HEAD | wc -w)" -ge 3 ]; then
  # A PR MERGE COMMIT WITH NO MERGE BASE: the first parent is the base it was merged into,
  # so the diff against it is the branch's own change. This arm exists because the shallow
  # checkout in CI produced a merge commit whose own file list was every file in the tree,
  # and the gate then failed on 243 files nobody had touched.
  echo "-- base: HEAD^1 of the merge commit (no merge base with origin/main in this checkout)"
  mapfile -t touched < <(git diff --name-only --diff-filter=ACMR HEAD^1 HEAD -- src tests \
    | grep -E '\.py$' | sed 's#^apps/api/##' || true)
elif git rev-parse -q --verify HEAD^ >/dev/null 2>&1; then
  echo "-- base: HEAD^ (no merge base with origin/main in this checkout)"
  mapfile -t touched < <(git diff --name-only --diff-filter=ACMR HEAD^ HEAD -- src tests \
    | grep -E '\.py$' | sed 's#^apps/api/##' || true)
else
  echo "-- NOT MEASURED: this checkout has no merge base with origin/main and no parent commit,"
  echo "   so the touched-file set cannot be derived. Fetch history (fetch-depth: 0) rather than"
  echo "   letting the gate pass without measuring: a lint pass that skips a tool is the defect"
  echo "   this file exists to remove."
  failed+=("4/4 ruff format --check on touched files")
  status=1
  touched=()
fi
if [ "${#touched[@]}" -eq 0 ]; then
  echo "-- PASS: no python file under src/ or tests/ differs from the base"
elif "$PY" -m ruff format --check "${touched[@]}"; then
  echo "-- PASS: ${#touched[@]} touched python file(s) are ruff-format clean"
else
  echo "-- FAIL: a touched python file is not ruff-format clean; run 'ruff format' on it"
  failed+=("4/4 ruff format --check on touched files")
  status=1
fi

if [ "$status" -ne 0 ]; then
  echo
  echo "lint-api: FAILED - ${#failed[@]} step(s):"
  printf '  - %s\n' "${failed[@]}"
fi
exit "$status"
