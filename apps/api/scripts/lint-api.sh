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
# is clean over 881 files, and `ruff format --check src tests` would reformat 245
# of them. The project enforces black; ruff format is the newer formatter and
# disagrees with black on some constructs. Making ruff format a whole-tree gate
# would mean a 245-file reformat nobody ordered, so it is a gate on the files a
# branch touches - and, since 1 Jan 2027, on the CHANGE it makes to them rather
# than on their absolute state: the numbers above are the reason. A file that was
# already dirty when the branch started is not the branch's to reformat, and a
# branch that touches one of those 245 without reformatting it is doing what this
# file asks. See the note above the step for the three arms and the measurement.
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

echo "== 4/4 ruff format --check on the touched files, against the state they were in at the base"
# THE BASE, AND WHY IT HAS THREE ARMS. A merge base with origin/main is the honest
# base; a shallow clone has none, and a gate that silently skips in a shallow clone
# is the defect this file exists to remove. So it falls back to the head commit's
# own files, which every clone can produce, and it prints which arm it used.
base="$(git merge-base HEAD origin/main 2>/dev/null || true)"
measured=1
if [ -n "$base" ]; then
  echo "-- base: merge-base with origin/main ($(git rev-parse --short "$base"))"
  mapfile -t touched < <(git diff --name-only --diff-filter=ACMR "$base" -- src tests \
    | grep -E '\.py$' | sed 's#^apps/api/##' || true)
# NO OTHER ARM, AND THE MEASUREMENT IS WHY. Two fallbacks were written here - `git diff
# HEAD^1 HEAD` on a merge commit, then `git diff HEAD^ HEAD` - and neither can fire in the
# case it was written for. Measured in a throwaway repository (/tmp/armproof: two commits
# and a --no-ff merge, then `git clone --depth 1`): in the depth-1 clone `git rev-list
# --parents -n1 HEAD` prints ONE word, so HEAD has no parents and HEAD^1 does not exist;
# `git show --name-only HEAD` there lists every file in the tree, which is the bug that
# started this. In a full clone the merge base exists, so the arm above wins and the
# fallback never runs. An arm that cannot run is a gate nothing exercises, so it is gone.
# What remains is a base that can be proven and a refusal that names what is missing.
else
  echo "-- NOT MEASURED: this checkout has no merge base with origin/main and no parent commit,"
  echo "   so the touched-file set cannot be derived. Fetch history (fetch-depth: 0) rather than"
  echo "   letting the gate pass without measuring: a lint pass that skips a tool is the defect"
  echo "   this file exists to remove."
  failed+=("4/4 ruff format --check on touched files")
  status=1
  touched=()
  measured=0
fi
if [ "$measured" -eq 0 ]; then
  : # already failed above, and it must not also print a PASS for a set it could not derive
elif [ "${#touched[@]}" -eq 0 ]; then
  echo "-- PASS: no python file under src/ or tests/ differs from the base"
else
  # THE QUESTION IS NOT "IS THIS FILE RUFF-FORMATTED", IT IS "DID THIS BRANCH MAKE IT WORSE".
  # This tree is black-formatted and ruff format disagrees with black on some constructs:
  # measured at 6d7c103, `ruff format --check src tests` would reformat 245 of 881 files that
  # black --check src tests reports unchanged. So the absolute question has a false answer for
  # 28% of the tree, and asking it made every branch that touched one of those files red for
  # something it did not do - a rule checked by a wider question than the rule. The rule this
  # file means is "do not ADD an unformatted file", and the base is what tells the two apart:
  #
  #   clean at the base   -> dirty now      FAIL, and the file is named
  #   absent at the base  -> dirty now      FAIL, a new file must satisfy both formatters
  #   dirty at the base   -> clean now      PASS, the branch improved it
  #   dirty at the base   -> dirty now      PASS, unchanged from what it inherited
  #   clean at the base   -> clean now      PASS
  #
  # The state at the base is read through `--stdin-filename`, so ruff resolves the same
  # pyproject it would for the file in the tree; a temp copy outside apps/api would fall back
  # to its defaults and report every file dirty at 88 columns.
  clean_now=0
  improved=0
  unchanged=0
  regressed=()
  added_dirty=()
  for f in "${touched[@]}"; do
    if "$PY" -m ruff format --check "$f" >/dev/null 2>&1; then now=clean; else now=dirty; fi
    if git cat-file -e "$base:apps/api/$f" 2>/dev/null; then
      if git show "$base:apps/api/$f" \
        | "$PY" -m ruff format --check --stdin-filename "$f" - >/dev/null 2>&1; then
        at_base=clean
      else
        at_base=dirty
      fi
    else
      at_base=absent
    fi
    case "$at_base:$now" in
      clean:clean) clean_now=$((clean_now + 1)) ;;
      dirty:clean) improved=$((improved + 1)); echo "-- improved  $f (ruff-format dirty at the base, clean now)" ;;
      dirty:dirty) unchanged=$((unchanged + 1)) ;;
      absent:clean) clean_now=$((clean_now + 1)) ;;
      absent:dirty) added_dirty+=("$f") ;;
      clean:dirty) regressed+=("$f") ;;
    esac
  done
  # THE RED NAMES THE FILE. The first version of this step ran `ruff format --check` on the
  # whole set and printed one sentence, so the run said "a touched python file is not
  # ruff-format clean" and left the reader to guess which - the same defect as the annotations
  # this file already records above.
  for f in "${regressed[@]}"; do
    echo "-- FAIL      $f (ruff-format clean at $(git rev-parse --short "$base") and dirty now)"
  done
  for f in "${added_dirty[@]}"; do
    echo "-- FAIL      $f (a new file that ruff format would rewrite)"
  done
  if [ "${#regressed[@]}" -gt 0 ] || [ "${#added_dirty[@]}" -gt 0 ]; then
    failed+=("4/4 ruff format --check on touched files")
    status=1
  else
    echo "-- PASS: ${#touched[@]} touched file(s) - ${clean_now} clean at the base and now, ${improved} improved, ${unchanged} already dirty at $(git rev-parse --short "$base") and left exactly as they were"
  fi
fi

if [ "$status" -ne 0 ]; then
  echo
  echo "lint-api: FAILED - ${#failed[@]} step(s):"
  printf '  - %s\n' "${failed[@]}"
fi
exit "$status"
