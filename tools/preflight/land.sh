#!/usr/bin/env bash
# Land a batch: every check exits zero, or nothing is committed.
#
# WHY THIS EXISTS, in the words of the three failures that produced it. On 2026-12-24 the same defect
# happened three times in one night: a check ran, saw the problem, printed it, and the next command ran
# anyway. A commit went out with tsc reporting three errors because the check was chained behind a
# pipe. A commit went out with the ruff ratchet reporting a new finding because the check was chained
# with a semicolon. And an edit truncated a test file because a search anchor matched the wrong line.
# Each time the instrument worked and nothing downstream was told.
#
# The rule this script enforces: a check that cannot stop the thing it guards is a comment with a shell
# script around it. So every check here runs under `set -e`, in order, and the commit is the last thing
# that can happen. There is no flag to skip a check.
#
# TWO MORE RULES, both learned the same night and both about a check looking at the wrong thing:
#
#   1. A GUARD WHOSE SUBJECT IS THE WRONG SIGN IS NOT A GUARD. A collection reversal was made to ask
#      whether the drawer covered the ledger amount, which is negative - so the check asked whether a
#      drawer covers MINUS sixty, every drawer does, and the cash left. It is the same defect as a gate
#      whose population is the wrong files: not that it failed to look, but that it looked at something
#      else and reported success. Read the value the check is about, not the value that is nearby.
#
#   2. A TEST THAT ASSERTS A DEFECT IS NOT A REGRESSION TEST. A proof copied from a read-only lane shows
#      the product is broken, so it PASSES while the defect stands and would keep passing after a fix
#      that changed the behaviour it asserted. Invert it before it lands: the lane's "the drawer goes to
#      -60.00" becomes "the reversal is refused and the drawer stays at 0.00". pytest says so with
#      XPASS(strict) when you forget, and that is the second time in one night the same inversion was
#      needed.
#
#   3. A TEST THAT ASSERTS AN ABSENCE, A ZERO OR A COUNT MUST ALSO BE ABLE TO SAY WHAT IT WOULD HAVE
#      SEEN IF THE BEHAVIOUR WERE WRONG. This one is sharper than the two above, because it is not an
#      instrument pointed at the wrong thing - it is an instrument pointed at the defect and calling it
#      correct. On 2026-12-24 tests/test_payment_allocation_and_reversal.py asserted that the day's
#      collections NET to 0.00. That test was GREEN, and it was green because it locked in the netting
#      defect as the expected behaviour. The distinction worth carrying: the lane's proof was written
#      to demonstrate the bug and only needed inverting, but this one was written by whoever built the
#      feature, to pin down what they had built, and nobody ever asked whether what they had built was
#      right. The first is caught by inverting. The second is only caught by asking, of every assertion
#      of nothing, zero or a count: WHAT WOULD THIS HAVE SEEN IF IT WERE BROKEN? "count == 0" passes
#      when the feature is missing, when the query is empty, when the filter matches nothing, and when
#      the code is correct. If the assertion cannot tell those apart it is the same instrument as a
#      guard with the wrong sign, and it is worse, because it reports success.
#
#   4. A COUNTER MUST PROVE IT READ ITS WHOLE POPULATION. Not the first array, not the first file, not the
#      first match. check:manifest - the gate whose job is to find gates no machine runs - found the CI
#      step's gates by matching the FIRST `declared=(` block in ci.yml, so the design-gates loop twelve
#      lines below it was invisible and 23 gates that run every night were reported as running nowhere.
#      The instrument that exists to detect a count over the wrong population was itself counting one, and
#      it printed 66 as a fact. If a counter cannot say how many it expected to find, it cannot say it
#      found them all: read every form the file uses, and name the forms it does not read.
#
#   5. A NUMBER THAT FALLS BECAUSE THE MEASUREMENT GOT BETTER IS NOT A NUMBER THAT FELL BECAUSE WORK WAS
#      DONE, and the commit must say which. The 66 became 54 the night the counter was fixed - no gate was
#      wired, no defect repaired, and 23 gates stopped being slandered. The next reader will assume a
#      falling number means progress; when it means the opposite, say so in the same sentence.
#
# Usage:  bash tools/preflight/land.sh /tmp/commit-message.txt
#         (set TEST_DATABASE_URL and PYTHON to include the database checks)
set -euo pipefail

MSG="${1:?usage: land.sh <commit-message-file>}"
[ -s "$MSG" ] || { echo "land: the commit message file is empty" >&2; exit 2; }

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

PYTHON="${PYTHON:-python3}"

# THE CLUSTER'S BINARIES ON PATH, because the tests expect them there. gate_environment resolves
# initdb, pg_dump and the rest from PATH, so a gate that runs a touched test file in a different
# environment than the person did turns a green file red - measured on 2026-12-24, when the first land
# of the gate_environment change failed 5 of 6 for a PATH it had not set.
if [ -d "${PG_HOME:-/tmp/pgsql}/bin" ]; then
  export PATH="${PG_HOME:-/tmp/pgsql}/bin:$PATH"
  export LD_LIBRARY_PATH="${PG_HOME:-/tmp/pgsql}/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi

CHANGED="$(git status --porcelain)"

echo "== 1/5 ruff ratchet"
( cd apps/api && "$PYTHON" ../../tools/lint-rules/check_ruff.py --ratchet ../../tools/lint-rules/ruff.ratchet.json )

if echo "$CHANGED" | grep -q "^.. apps/web/"; then
  echo "== 2/5 web: tsc, i18n, copy register"
  ( cd apps/web && npx --no-install tsc --noEmit )
  ( cd apps/web && node scripts/check-i18n.mjs )
  ( cd apps/web && node ../../tools/design-rules/check-copy-register.mjs )
else
  echo "== 2/5 web gates skipped: nothing under apps/web changed"
fi

if [ -n "${TEST_DATABASE_URL:-}" ]; then
  # The handoff gate refuses a URL whose port is not PHARMAOS_QA_PORT, and a person setting one and
  # forgetting the other is a check that fails for a reason that has nothing to do with the batch.
  # Derived here, so the two cannot disagree.
  if [ -z "${PHARMAOS_QA_PORT:-}" ]; then
    PHARMAOS_QA_PORT="$(printf '%s' "$TEST_DATABASE_URL" | sed -n 's#.*:\([0-9][0-9]*\)/.*#\1#p')"
    export PHARMAOS_QA_PORT
  fi
  echo "== 3/5 lane handoff (database, port $PHARMAOS_QA_PORT)"
  bash tools/preflight/lane-handoff.sh
else
  echo "== 3/5 lane handoff (no TEST_DATABASE_URL: checks 5 and 6 will report NOT RUN)"
  bash tools/preflight/lane-handoff.sh
fi

echo "== 4/6 the suite files this batch touched"
# A DELETED TEST FILE HAS NO TESTS TO RUN. The list came from `git status`, so removing a test file put
# its path in it and pytest answered "file or directory not found ... collected 0 items" - a red with no
# subject, on the batch that was trying to delete a file. Filtered to what is still on disk.
TOUCHED_TESTS="$(echo "$CHANGED" | awk '{print $2}' | grep -E '^apps/api/tests/test_.*\.py$' | while read -r f; do [ -f "$f" ] && echo "$f"; done || true)"
if [ -n "$TOUCHED_TESTS" ] && [ -n "${TEST_DATABASE_URL:-}" ]; then
  ( cd apps/api && "$PYTHON" -m pytest $(echo "$TOUCHED_TESTS" | sed 's#^apps/api/##') -q )
else
  echo "   no touched suite file to run (or no database): NOT RUN, and the commit says so"
fi

# A NEW TEST FILE THAT NOBODY RUNS IS THE POPULATION DEFECT IN ITS PLAINEST FORM, and on 2026-12-24 it
# happened six times in one night: six test files were written, every one passed in the lane, none was in
# tests/suite-manifest.json, and the chunk runner CI actually uses could not see any of them. The gate that
# says so already existed (apps/api/scripts/check-suite-population.py) and its only caller was the Queue
# check workflow - which runs AFTER the push, which is why four pushes carried the same red.
#
# Not conditioned on the batch touching tests/: a gap in the manifest is a property of the tree, not of the
# batch, and the check costs 50ms. A land that leaves the tree in a state the chunk runner cannot see is a
# land that hid work, whether or not this batch is the one that created the file.
# THE CHECK READS GIT'S TRACKED FILES, SO IT HAS TO RUN AFTER THE STAGING THAT WILL BE COMMITTED.
# Measured on 2026-12-25: the first version of this step ran before `git add -A`, planted a test file that
# was in no chunk, and the gate printed "OK: the manifest and git name the same 471 test files" - an
# untracked file is invisible to `git ls-files`, so the population it compared was the tree as it was
# before the batch. The land went through. A gate positioned before the thing it measures is the same
# defect as a counter that reads one array: it looked, it reported success, and it was looking at the
# wrong moment. Staging first is what makes the check's population the batch.
echo "== 5/6 stage, then check the suite manifest names every test file in the tree"
git add -A
( cd apps/api && "$PYTHON" scripts/check-suite-population.py )

echo "== 6/6 commit, push, confirm"
git commit -q -F "$MSG"
SHA="$(git rev-parse HEAD)"
GIT_ASKPASS="${GIT_ASKPASS:-/tmp/ap.sh}" GIT_TERMINAL_PROMPT=0 \
  git push -q https://github.com/zizoahmed50615-afk/pharmaos HEAD:refs/heads/feat/enterprise-transformation
GIT_ASKPASS="${GIT_ASKPASS:-/tmp/ap.sh}" GIT_TERMINAL_PROMPT=0 \
  git ls-remote https://github.com/zizoahmed50615-afk/pharmaos refs/heads/feat/enterprise-transformation
echo "landed $SHA"
