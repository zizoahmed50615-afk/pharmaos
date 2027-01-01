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

# EXPORTED, BECAUSE TWO OF THIS CHAIN'S STEPS RUN THEIR COMMANDS IN A CHILD SHELL. run-invariant-guards.sh
# hands each line to `bash -c`, so a PYTHON that is only a shell variable in this script arrives there empty:
# the guard that compares the suite manifest with the tree became `bash: line 1: : command not found`, failed,
# and aborted the chain at step 7 - on every tree, including main, so steps 8 to 12 have not been running
# there either. The same variable is what step 8's pytest and step 5's black read. One export, three steps.
export PYTHON="${PYTHON:-python3}"

# WHETHER A DATABASE IS PRESENT IS SAID BEFORE THE FIRST STEP, NOT DISCOVERED AT STEP 6. A reader who
# knows the run has no database knows which three steps below cannot measure anything, and does not read
# their silence as a pass.
NOT_RUN=()
SKIPPED=()
# THE SUMMARY PRINTS ON EVERY EXIT, INCLUDING THE ONE NOBODY PLANS FOR. It used to sit inline before step 12,
# so a step that went red stopped the shell before it printed - and a chain that dies at step 11 says nothing
# about steps 1 to 10 or about what it never reached. That is the same defect as step 6 hiding steps 7 to 12,
# one level up: the report has to survive the failure it is reporting.
# A COUNT AND ITS NOUN, because a summary that prints "0 step(s), 0 entr(y|ies)" reads like a script talking
# to itself, and this chain's output gets quoted in reports. Tested at 0, 1 and 2.
plural() { if [ "$1" -eq 1 ]; then echo "$2"; else echo "$3"; fi; }
print_land_summary() {
  local rc=$?
  # COUNT STEPS, NOT ENTRIES. Step 7 has two halves and both can abstain, so a count over the entries said
  # "4 not run" about three steps and then subtracted four from twelve. The leading number of each entry is
  # the step; dedupe it.
  local not_run_steps
  not_run_steps=$(printf '%s\n' "${NOT_RUN[@]:-}" | sed -n 's/^\([0-9][0-9]*\).*/\1/p' | sort -u | wc -l | tr -d ' ')
  local skipped_steps
  skipped_steps=$(printf '%s\n' "${SKIPPED[@]:-}" | sed -n 's/^\([0-9][0-9]*\).*/\1/p' | sort -u | wc -l | tr -d ' ')
  # THE HEADER NAMES THE CODE THE CHAIN WILL EXIT WITH, NOT THE ONE IT HAD WHEN THE TRAP FIRED. Measured on
  # probe 5d: the summary printed "== land summary (exit 0)" and the chain then exited 78, because the trap
  # raises 78 after printing. A header that disagrees with the exit status is the same defect as a sentence
  # that disagrees with it, one line lower down.
  local effective=$rc
  if [ "$rc" -eq 0 ] && [ "${#NOT_RUN[@]}" -gt 0 ]; then effective=78; fi
  local entry
  echo "== land summary (exit $effective)"
  # A PASSED COUNT IS A CLAIM ABOUT THE WHOLE CHAIN, SO IT IS ONLY PRINTED WHEN THE WHOLE CHAIN RAN. When a
  # step goes red the shell stops there, and "passed: 7 of 12" would be twelve minus the abstentions - a
  # number that counts steps the run never reached as passing. Measured on this tree: step 11 red, and the
  # summary claimed 7 passed when 6 had.
  if [ "$rc" -eq 0 ]; then
    echo "   passed:  $((12 - not_run_steps - skipped_steps)) of 12"
  else
    echo "   passed:  not counted - the chain stopped at exit $rc, so the steps after it did not run"
  fi
  echo "   not run: $not_run_steps $(plural "$not_run_steps" step steps)"
  for entry in "${NOT_RUN[@]}"; do echo "     - $entry"; done
  echo "   skipped: $skipped_steps $(plural "$skipped_steps" step steps)"
  for entry in "${SKIPPED[@]}"; do echo "     - $entry"; done
  if [ "$not_run_steps" -gt 0 ]; then
    echo "   NOT AN ALL-CLEAR: $not_run_steps $(plural "$not_run_steps" step steps) did not run, and a step that did not run has not passed."
  fi
  if [ "$rc" -ne 0 ]; then
    echo "   THE CHAIN STOPPED EARLY (exit $rc): the counts above are what it reached, not a verdict about the tree."
  fi
  # THE CODE AGREES WITH THE SENTENCE. A chain that printed "NOT AN ALL-CLEAR" and exited 0 handed every
  # wrapper, hook and script a success for a run that abstained - the same defect as a bare step failing on 78
  # and as pre-push printing NOT CERTIFIED and exiting 0. Three states, three codes: 1 red, 78 reached the end
  # with a step that did not run, 0 every step ran or was skipped for a stated reason. A caller that cannot
  # tell 78 from failure has to say so explicitly rather than have the default lie to it.
  if [ "$effective" -ne "$rc" ]; then
    exit "$effective"
  fi
}
trap print_land_summary EXIT
if [ -n "${TEST_DATABASE_URL:-}" ]; then
  echo "land: database: TEST_DATABASE_URL is set - every step can run"
else
  echo "land: database: none - steps 6, 7 (its migration half) and 8 cannot measure anything here; the summary at the end names them and refuses to call the run an all-clear"
fi

# THE CLUSTER'S BINARIES ON PATH, because the tests expect them there. gate_environment resolves
# initdb, pg_dump and the rest from PATH, so a gate that runs a touched test file in a different
# environment than the person did turns a green file red - measured on 2026-12-24, when the first land
# of the gate_environment change failed 5 of 6 for a PATH it had not set.
if [ -d "${PG_HOME:-/tmp/pgsql}/bin" ]; then
  export PATH="${PG_HOME:-/tmp/pgsql}/bin:$PATH"
  export LD_LIBRARY_PATH="${PG_HOME:-/tmp/pgsql}/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi

CHANGED="$(git status --porcelain)"

echo "== 1/12 ruff ratchet"
( cd apps/api && "$PYTHON" ../../tools/lint-rules/check_ruff.py --ratchet ../../tools/lint-rules/ruff.ratchet.json )

if echo "$CHANGED" | grep -qE "^.. (apps/web/|tools/|packages/|eslint\.config\.mjs)"; then
  # ESLINT IS IN THIS CHAIN BECAUSE IT WAS NOT, AND A BROKEN .mjs REACHED A RUNNER. On 2026-12-25 a batch
  # landed with an unused import in apps/web/scripts/check-register.mjs. Every step of this chain was green -
  # ruff for Python, tsc for types, i18n, copy register, the handoff, the suite manifest - and CI's
  # `Run pnpm lint` failed on the language most of this repository is written in. The instrument that
  # enforces the rule existed (eslint.config.mjs, and check:all runs `lint`); this chain had a hole the shape
  # of a language. The population is the repository's own lint script's, so there is one list and not two.
  echo "== 2/12 web: eslint, tsc, i18n, copy register"
  npx --no-install eslint apps/web packages/ui/src packages/db packages/shared tools
  ( cd apps/web && npx --no-install tsc --noEmit )
  ( cd apps/web && node scripts/check-i18n.mjs )
  ( cd apps/web && node ../../tools/design-rules/check-copy-register.mjs )
else
  echo "== 2/12 web: eslint, tsc, i18n, copy register - SKIPPED, nothing under apps/web, tools or packages changed"
  SKIPPED+=("2 web: eslint, tsc, i18n, copy register - the batch touched nothing under apps/web, tools or packages")
fi

# EVERY LANGUAGE WITH A LINTER GETS A STEP, AND A LANGUAGE WITH NO LINTER SAYS SO RATHER THAN PASSING.
# Asked of this chain on 2026-12-25, after eslint turned out to be missing: the languages here are Python
# (ruff, step 1), TypeScript/JavaScript/TSX (eslint, step 2), SQL (the migration gate, step 4), and shell.
# Shell has no linter installed in this repository - no shellcheck binary, no .shellcheckrc, nothing in any
# workflow - so the most this chain can honestly do is the parser: `bash -n` reads a whole file and reports
# a syntax error without running it. 34 tracked scripts, about a second, and it can fail the land.
# PowerShell (42 .ps1 files) has no analyzer here either; prettier formats it and nothing parses it, and
# that gap is written down here rather than left to be discovered by a broken installer.
echo "== 3/12 shell: every .sh parses, including the ones this batch adds"
# --others --exclude-standard, because a script this batch ADDS is untracked until the staging two steps
# down, and `git ls-files` alone would read the tree as it was before the batch. That is the exact defect
# the suite-manifest step below was moved for on 2026-12-25: a gate positioned before the thing it measures
# looked, reported success, and was looking at the wrong moment.
SHELL_FILES="$(git ls-files --cached --others --exclude-standard '*.sh')"
[ -n "$SHELL_FILES" ] || { echo "land: git ls-files named no .sh file, which cannot be true" >&2; exit 2; }
SHELL_COUNT=0
while IFS= read -r f; do
  bash -n "$f" || { echo "land: $f does not parse - bash -n refused it" >&2; exit 1; }
  SHELL_COUNT=$((SHELL_COUNT + 1))
done <<< "$SHELL_FILES"
echo "   $SHELL_COUNT script(s) parse"

# FORMATTING IS THE SAME QUESTION FOR THE FILE TYPES NO LINTER READS: YAML, Markdown, CSS and JSON have no
# eslint and no ruff, and prettier is the only thing in this repository that reads them. It is in check:all
# and it was not in this chain, so a land could push a workflow or a document that the register would reject
# on the next push. Its population is the owned list (tools/design-rules/prettier-owned.json), which is a
# ratchet: only owned files must be formatted, and a NEW file is unowned until someone adds it - that is a
# separate population gap, named here rather than fixed here.
echo "== 4/12 format: every owned file is formatted"
node tools/design-rules/check-format.mjs

# AND THE PYTHON, WITH THE SAME COMMAND THE QUEUE CHECK RUNS. check-format.mjs reads YAML, Markdown,
# CSS and JSON; it has never read a .py file, and this chain had no black step at all. So a batch
# could be formatted with ruff, pass every step here, and fail "Lint and the database-free tests" on
# the queue check for a wrapping difference - which is exactly what happened on 30f375e5. The tool
# that ships is black (queue-check.yml runs `python -m black --check src tests`), so it is the tool
# this chain runs, and tests/test_the_formatter_is_one_formatter.py fails if the two ever diverge.
echo "== 5/12 format: the API is black-clean, the same command the queue check runs"
( cd apps/api && "${PYTHON:-python3}" -m black --check src tests )

if [ -n "${TEST_DATABASE_URL:-}" ]; then
  # The handoff gate refuses a URL whose port is not PHARMAOS_QA_PORT, and a person setting one and
  # forgetting the other is a check that fails for a reason that has nothing to do with the batch.
  # Derived here, so the two cannot disagree.
  if [ -z "${PHARMAOS_QA_PORT:-}" ]; then
    PHARMAOS_QA_PORT="$(printf '%s' "$TEST_DATABASE_URL" | sed -n 's#.*:\([0-9][0-9]*\)/.*#\1#p')"
    export PHARMAOS_QA_PORT
  fi
  echo "== 6/12 lane handoff (database, port $PHARMAOS_QA_PORT)"
else
  echo "== 6/12 lane handoff (no TEST_DATABASE_URL: the touched tests will report NOT RUN)"
fi
# 78 IS NOT RUN, NOT FAILURE. The two are different and the chain used to conflate them: under `set -e` a
# bare call aborted the land at 78, so steps 7 to 12 never ran - including step 7's own branch written to
# report that it could not migrate. A check that cannot run has not passed; it has abstained, and an
# abstention is recorded and carried, not turned into a silent stop.
HANDOFF_RC=0
bash tools/preflight/lane-handoff.sh || HANDOFF_RC=$?
if [ "$HANDOFF_RC" -eq 78 ]; then
  NOT_RUN+=("6 lane handoff - two of its six checks need a database and abstained")
elif [ "$HANDOFF_RC" -ne 0 ]; then
  echo "land: lane handoff failed (exit $HANDOFF_RC)" >&2
  exit 1
fi

# THE BATCH'S OWN MIGRATIONS, BEFORE ITS OWN TESTS. On 2026-12-25 a batch that ADDED a migration
# failed its own tests because the QA database had not had it applied - lane-handoff runs the tests
# and does not migrate - and the only way past was to migrate by hand and land again. A chain that
# has to be corrected by hand once per batch will be corrected wrongly one day, and the wrong
# correction looks exactly like a green run.
echo "== 7/12 the batch's own migrations, then the cross-file invariant guards"
if [ -n "${TEST_DATABASE_URL:-}" ]; then
  DERIVED_DB="$(printf '%s' "$TEST_DATABASE_URL" | sed -n 's#.*/\([^/?]*\)$#\1#p')"
  if [ -n "$DERIVED_DB" ]; then export PG_DB="$DERIVED_DB"; fi
  export PG_PORT="${PHARMAOS_QA_PORT:-55432}"
  bash tools/preflight/qa-cluster.sh migrate || {
    echo "land: the batch's migrations did not apply to ${PG_DB:-the QA database}. The touched tests below would then measure the tree as it was before this batch." >&2
    exit 1
  }
else
  echo "   no database: the batch's own migrations are NOT RUN, and the commit says so"
  NOT_RUN+=("7 the batch's own migrations - no database to apply them to")
fi
# THE GUARDS WHOSE SUBJECT IS A PAIR OF FILES. A batch that breaks the pair cannot touch the guard,
# so the touched-tests step below can never be the population for these. The list is a file with the
# reason beside each line, so adding an invariant is adding a line rather than editing this chain.
# THE INVARIANT GUARDS ARE A STEP OF THEIR OWN AND THEY CAN ABSTAIN TOO. A guard that declares it needs a
# database, on a tree without one, exits 78 from its runner: recorded here and carried, exactly like step 6.
INV_RC=0
bash tools/preflight/run-invariant-guards.sh || INV_RC=$?
if [ "$INV_RC" -eq 78 ]; then
  NOT_RUN+=("7 the cross-file invariant guards - one of them needs a database and abstained")
elif [ "$INV_RC" -ne 0 ]; then
  exit 1
fi

# THE STEP'S NAME NOW SAYS WHICH TESTS IT RUNS AND WHEN IT CANNOT. It was "6/9 the suite files this batch
# touched", which read as "the batch's tests ran" while two conditions made it run nothing: no database,
# or no Python test file in the batch. Both cases printed a line, and a name that claims a suite is wider
# than a step that measured none of it. The step number, the denominator and the name are the same fact
# here, so they are written once: the chain printed "N/9" for most of its steps and "N/8" for two, and a
# reader counting the steps in the log got a different total from the one in the label.
echo "== 8/12 the Python test files this batch touched (needs TEST_DATABASE_URL; NOT RUN without one)"
# A RENAME PRINTS AS `R  old -> new`, SO `awk '{print $2}'` RETURNED THE OLD PATH - which no longer exists,
# so the `[ -f "$f" ]` filter dropped it and a renamed test file was touched and skipped. The path after the
# arrow is the file that is there now. Both populations (this one and step 9's) are built the same way, and
# both were wrong in the same direction: a batch could rename a test file and this chain would run nothing.
# A DELETED TEST FILE HAS NO TESTS TO RUN. The list came from `git status`, so removing a test file put
# its path in it and pytest answered "file or directory not found ... collected 0 items" - a red with no
# subject, on the batch that was trying to delete a file. Filtered to what is still on disk.
TOUCHED_TESTS="$(echo "$CHANGED" | sed -E 's/^.. //; s/^.* -> //' | grep -E '^apps/api/tests/test_.*\.py$' | while read -r f; do [ -f "$f" ] && echo "$f"; done || true)"
if [ -n "$TOUCHED_TESTS" ] && [ -n "${TEST_DATABASE_URL:-}" ]; then
  ( cd apps/api && "$PYTHON" -m pytest $(echo "$TOUCHED_TESTS" | sed 's#^apps/api/##') -q )
else
  echo "   no touched suite file to run (or no database): NOT RUN, and the commit says so"
  if [ -n "${TEST_DATABASE_URL:-}" ]; then
    SKIPPED+=("8 the touched Python tests - the batch touched no test file")
  else
    NOT_RUN+=("8 the touched Python tests - no database")
  fi
fi

# THE ANALYZER THAT DECIDED WHICH TESTS TO RUN KNEW ONE LANGUAGE, AND THE OTHER SUITE HAD NO STEP AT ALL.
# Step 8 selects the Python test files this batch touched; a batch that touched a `.test.tsx` ran nothing
# here, and the note on batch d63df2d3 is what that costs - 23 tests executed by hand, and 11 act warnings
# that only the person who ran them could see before the fix and none after. It is the same population
# defect as a gate pointed at the wrong files: the instrument worked, and it was not looking at these.
#
# THE TWO SUITES ARE TWO COMMANDS AND NEITHER NEEDS A DATABASE. apps/web runs its files with vitest from
# apps/web (node environment, `@/` alias); packages/ui runs its own from packages/ui (jsdom, its own config
# and setup). So there is no environment in which this step has an excuse to be absent, which is why it
# refuses rather than skips when a test file was touched and vitest is not installed: NOT RUN is not a pass.
# The population is what the batch changed, in either suite, including a file this batch adds.
echo "== 9/12 the UI test files this batch touched (vitest, no database needed)"
UI_TESTS="$(echo "$CHANGED" | sed -E 's/^.. //; s/^.* -> //' | grep -E '^(apps/web|packages/ui)/.*\.test\.tsx?$' | while read -r f; do [ -f "$f" ] && echo "$f"; done || true)"
if [ -z "$UI_TESTS" ]; then
  echo "   no touched UI test file: nothing to run, and the commit says so"
  SKIPPED+=("9 the touched UI tests - the batch touched no UI test file")
else
  WEB_TESTS="$(printf '%s\n' "$UI_TESTS" | grep -E '^apps/web/' | sed 's#^apps/web/##' || true)"
  UI_PKG_TESTS="$(printf '%s\n' "$UI_TESTS" | grep -E '^packages/ui/' | sed 's#^packages/ui/##' || true)"
  if [ -n "$WEB_TESTS" ]; then
    echo "   apps/web: $(printf '%s\n' "$WEB_TESTS" | wc -l) touched file(s)"
    ( cd apps/web && npx --no-install vitest run $WEB_TESTS ) || {
      echo "land: an apps/web test file this batch touched is red, or vitest is not installed there (NOT RUN is not a pass)" >&2
      exit 1
    }
  fi
  if [ -n "$UI_PKG_TESTS" ]; then
    echo "   packages/ui: $(printf '%s\n' "$UI_PKG_TESTS" | wc -l) touched file(s)"
    ( cd packages/ui && npx --no-install vitest run $UI_PKG_TESTS ) || {
      echo "land: a packages/ui test file this batch touched is red, or vitest is not installed there (NOT RUN is not a pass)" >&2
      exit 1
    }
  fi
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
echo "== 10/12 stage, then check the suite manifest names every test file in the tree"
git add -A
( cd apps/api && "$PYTHON" scripts/check-suite-population.py )

# THE CHEAP GATE SET BEFORE THE PUSH, because a push is a measurement of the whole tree and not a way to
# find the next red. On 25-26 Dec four pushes in twenty minutes each carried one fix for one gate, and each
# cancelled the runs the one before it had started; every one of those reds was found by a command that runs
# in under a minute. The set lives in tools/preflight/pre-push.sh so it is one command here and the same
# command anywhere else. SKIP_CHEAP_GATES=1 is for a batch whose only content is a message amend.
if [ "${SKIP_CHEAP_GATES:-0}" = "1" ]; then
  echo "== 11/12 the cheap gate set: SKIPPED by SKIP_CHEAP_GATES=1"
  SKIPPED+=("11 the cheap gate set - SKIP_CHEAP_GATES=1 was set")
else
  echo "== 11/12 the cheap gate set (tsc, i18n, copy, permissions, three-states, manifest, contract, black)"
  # 78 IS "NOT CERTIFIED", WHICH IS NOT THE SAME AS RED. pre-push exits 78 when nothing it ran is red but a
  # stage never reported, or abstained, or measured nothing - its own sentence says the tree is NOT certified.
  # Recording that as a red stopped the chain at step 11 on every worktree that has not built the app, so no
  # run could ever reach step 12; recording it as passed would be the green with a contradiction underneath.
  # It is NOT RUN: named, carried, and named again in the summary.
  PUSH_RC=0
  PHARMAOS_PYTHON="$PYTHON" bash "$ROOT/tools/preflight/pre-push.sh" || PUSH_RC=$?
  if [ "$PUSH_RC" -eq 78 ]; then
    NOT_RUN+=("11 the cheap gate set - pre-push reported the tree NOT certified and named the stages")
  elif [ "$PUSH_RC" -ne 0 ]; then
    echo "FAIL  a cheap gate is red; fix them in ONE commit rather than pushing to find the next one"
    exit 1
  fi
fi


echo "== 12/12 commit, push, confirm"
git commit -q -F "$MSG"
SHA="$(git rev-parse HEAD)"
# THE BRANCH IS THE ONE THIS CHECKOUT IS ON, NOT A NAME FROM DECEMBER. This step pushed every batch to
# feat/enterprise-transformation, which was the work branch when the line was written. The work branch is
# plan-execution now, so a land from plan-execution pushed a branch nobody reads and left the tip it had
# just measured unmoved - the same defect as a gate whose population is the wrong files: it looked like it
# did its job. A detached checkout has no branch to push to and says so instead of guessing.
BRANCH="$(git rev-parse --abbrev-ref HEAD)"
case "$BRANCH" in
  '' | HEAD)
    echo "land: this checkout is not on a branch, so there is no branch to push to" >&2
    exit 2
    ;;
esac
GIT_ASKPASS="${GIT_ASKPASS:-/tmp/ap.sh}" GIT_TERMINAL_PROMPT=0 \
  git push -q https://github.com/zizoahmed50615-afk/pharmaos "HEAD:refs/heads/${BRANCH}"
GIT_ASKPASS="${GIT_ASKPASS:-/tmp/ap.sh}" GIT_TERMINAL_PROMPT=0 \
  git ls-remote https://github.com/zizoahmed50615-afk/pharmaos "refs/heads/${BRANCH}"
# THE CLOSING LINE DOES NOT DO ARITHMETIC. It carried its own copy of "12 - not run - skipped", which is the
# same count the summary had to be fixed for: entries are not steps, and a step the chain never reached is not
# a step that passed. The summary above already says what ran; this line says where the commit went.
echo "landed $SHA on $BRANCH"
