#!/usr/bin/env bash
# THE CHEAP GATE SET, IN ONE COMMAND, BEFORE A PUSH.
#
# Why this file exists: on the night of 25-26 Dec the tree was pushed four times in twenty minutes, each
# push carrying one fix for one gate, and every push cancelled the runs the one before it had started. Each
# of those reds was found by a command that runs in under a minute. A push is a measurement of the whole
# tree; it is not a way to search for the next thing to fix.
#
# Usage: tools/preflight/pre-push.sh [--stage tree|db|lint|web|all]
# Before pushing, run tools/preflight/push-guard.sh: it refuses a push that would discard an in-flight
# CI verdict on a commit the push leaves behind, and allows one that contains it (saying which).
# Exit: 0 the stage(s) that ran are green; 1 something is red (its own output is above the line).
#       The closing "every cheap gate is green" line is printed only when all four stages have
#       reported for the tree being pushed; anything else names what is still unreported.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
WEB="$ROOT/apps/web"
API="$ROOT/apps/api"
PY="${PHARMAOS_PYTHON:-$ROOT/.venv/bin/python}"
[ -x "$PY" ] || PY="$(command -v python3)"

fail=0
hard=0

# ---------------------------------------------------------------------------------------------------
# STAGES, BECAUSE THE WHOLE SCRIPT NO LONGER FITS IN ONE CALL.
#
# Measured 28 Dec 2026: run whole, this script was cut off by a 118-second call budget at the web-lint
# step - before it could print its own final line. A script that cannot reach its final line is a
# script whose last checks silently do not run, while the caller sees rc=0 from a cut. Raising the
# timeout only moves the cliff, so the script is split into stages that each finish:
#
#   --stage tree   the register's cheap gates, the migration/ruff/black/scanner checks, the harness
#                  lint, and the coverage count
#   --stage db     check-schema-parity and the ten invariants (both need a migrated database)
#   --stage lint   eslint, with CI's config, over every web file that differs from what is pushed
#   --stage web    the whole web suite (~106 seconds on its own)
#   --stage all    every stage in order (the default; it will still exceed one call, and that is
#                  now VISIBLE rather than a cut that looks like a pass)
#
# Each stage records that it ran against THIS tree (HEAD plus a dirty marker) in a state directory,
# and the closing line is printed only when all four have reported for it. A stale stage file - the
# tree changed since - is not a report about this tree, and the aggregate names it instead of
# certifying a mixture.
# ---------------------------------------------------------------------------------------------------
STAGE=all
while [ $# -gt 0 ]; do
  case "$1" in
    --stage) STAGE="${2:-all}"; shift 2 ;;
    *) shift ;;
  esac
done
case "$STAGE" in tree|gates|db|lint|web|all) ;; *) echo "pre-push: --stage must be tree, gates, db, lint, web or all" >&2; exit 2 ;; esac
STATE_DIR="${PRE_PUSH_STATE_DIR:-/tmp/pre-push-state}"
mkdir -p "$STATE_DIR"
# ONE STAGE AT A TIME, BECAUSE A STAGE'S COLOUR MUST NOT DEPEND ON WHAT ELSE IS RUNNING.
#
# Measured 28 Dec 2026: the db stage went red on tests/test_response_key_audit_cycle.py - a CPU-bound
# walk of every route's return shape, 50 seconds on an idle box, no database, no clock, no port, no lock
# in it - because two other stages were running at the same time and the walk ran into pytest's per-test
# deadline. The same stage alone is green, and the test alone passes in 50s. So the red was a measurement
# of the machine's load, not of the tree, and the next person to meet it would have raised a timeout,
# marked it green, or re-run until it passed. All three leave a row nobody can defend.
#
# The invariant this lock serves: THE SAME TREE, RUN TWICE, GIVES THE SAME COLOUR. A stage that shares
# the machine with another stage does not measure the tree, so it does not run: it refuses, names the
# process it would have run beside, and exits 2 - a refusal, never a red, because nothing about the tree
# was measured. The stages are meant to be run one after another; that is what the header above says and
# this is the line that makes it true instead of a hope.
STAGE_LOCK="$STATE_DIR/running.lock"
if ! mkdir "$STAGE_LOCK" 2>/dev/null; then
  holder="$(cat "$STAGE_LOCK/pid" 2>/dev/null || echo unknown)"
  if [ "$holder" != "unknown" ] && kill -0 "$holder" 2>/dev/null; then
    echo "REFUSED (stage '$STAGE' would run beside pid $holder, which is running another stage: a stage's colour must not depend on the machine's load - run them one after another)" >&2
    exit 2
  fi
  rm -rf "$STAGE_LOCK"
  if ! mkdir "$STAGE_LOCK" 2>/dev/null; then
    echo "REFUSED (could not take the stage lock at $STAGE_LOCK, and it was not held by a live process)" >&2
    exit 2
  fi
fi
echo $$ >"$STAGE_LOCK/pid"
trap 'rm -rf "$STAGE_LOCK"' EXIT INT TERM
TREE="$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo no-git)"
if [ -n "$(git -C "$ROOT" status --porcelain 2>/dev/null | head -1)" ]; then TREE="$TREE+dirty"; fi
record_stage() { printf '%s %s\n' "$TREE" "$STAGE_CHECKS" >"$STATE_DIR/$1.tree"; }
record_red()   { printf '%s %s red\n' "$TREE" "$STAGE_CHECKS" >"$STATE_DIR/$1.tree"; }
stage_fresh() { [ -f "$STATE_DIR/$1.tree" ] && [ "$(cut -d" " -f1 "$STATE_DIR/$1.tree")" = "$TREE" ]; }
stage_checks() { cut -d" " -f2 "$STATE_DIR/$1.tree" 2>/dev/null || echo 0; }
stage_red() { [ -f "$STATE_DIR/$1.tree" ] && [ "$(cut -d" " -f3 "$STATE_DIR/$1.tree")" = "red" ]; }
# A THIRD STATE, BECAUSE "NOT RUN" IS NOT A PASS AND NOT A RED. A stage whose dependency is missing
# measured nothing; recording it green is the defect this file keeps meeting, and recording it red
# blames the tree for a process nobody started. It records "notrun", and the aggregate refuses to
# certify a tree whose stages did not all measure.
record_notrun() { printf '%s %s notrun\n' "$TREE" "$STAGE_CHECKS" >"$STATE_DIR/$1.tree"; }
stage_notrun() { [ -f "$STATE_DIR/$1.tree" ] && [ "$(cut -d" " -f3 "$STATE_DIR/$1.tree")" = "notrun" ]; }
NOTRUN=0
# --stage all means every stage; a named stage means only that one. One predicate, so a stage that
# is named in the header cannot be missing from the guards below without the file disagreeing with
# its own usage line.
want() { [ "$STAGE" = "$1" ] || [ "$STAGE" = "all" ]; }
# A STAGE THAT PRINTED NO CHECK LINE MEASURED NOTHING, and on 28 Dec 2026 this file proved it the hard
# way: a mis-nested guard put the whole db stage inside the tree stage, `--stage db` ran for 0 seconds,
# printed nothing, and recorded itself green - the aggregate line said "db reported" about a stage that
# never executed a command. Every check line goes through check(), the count is recorded with the tree,
# and a stage record with a count of 0 is not a report.
STAGE_CHECKS=0
check() { STAGE_CHECKS=$((STAGE_CHECKS + 1)); printf '%-30s ' "$1"; }

# WHAT IS ALREADY PUSHED, AND WHICH WEB FILES DIFFER FROM IT - computed ONCE, above the stage split,
# because both stages use it: the api stage lints the changed web files, the web stage decides whether
# to run the suite at all. When this tree cannot name what is pushed, both check MORE than asked for,
# never less, because a base that cannot be resolved is not a reason to look at nothing.
HARNESS_BASE="$(git -C "$ROOT" rev-parse --abbrev-ref --symbolic-full-name '@{upstream}' 2>/dev/null || true)"
if [ -n "$HARNESS_BASE" ] && git -C "$ROOT" rev-parse --verify -q "$HARNESS_BASE" >/dev/null 2>&1; then
  mapfile -t WEB_CHANGED < <(git -C "$ROOT" diff --name-only "$HARNESS_BASE"...HEAD -- \
    ':(glob)apps/web/src/**/*.ts' ':(glob)apps/web/src/**/*.tsx' \
    ':(glob)apps/web/scripts/**/*.mjs' ':(glob)apps/web/scripts/**/*.ts')
  WEB_SCOPE="differing from $HARNESS_BASE"
else
  mapfile -t WEB_CHANGED < <(cd "$ROOT" && git ls-files ':(glob)apps/web/src/**/*.ts' ':(glob)apps/web/src/**/*.tsx' \
    ':(glob)apps/web/scripts/**/*.mjs' ':(glob)apps/web/scripts/**/*.ts')
  WEB_SCOPE="ALL of them, because this tree could not name what is already pushed"
fi
web_here=()
for f in "${WEB_CHANGED[@]:-}"; do [ -f "$ROOT/$f" ] && web_here+=("$f"); done
if [ "${#web_here[@]}" -gt 0 ]; then WEB_CHANGED=("${web_here[@]}"); else WEB_CHANGED=(); fi
# THE SECOND SUITE'S POPULATION, THE SAME WAY: the files whose change means packages/ui's tests are worth
# running. Without it the widened row would still be gated on apps/web alone and a change that touches only
# packages/ui would report "OK (no ... file)" - the same narrower-than-its-name answer, one level down.
mapfile -t UI_PKG_CHANGED < <(cd "$ROOT" && git ls-files ':(glob)packages/ui/src/**/*.ts' ':(glob)packages/ui/src/**/*.tsx')
ui_here=()
for f in "${UI_PKG_CHANGED[@]:-}"; do [ -f "$ROOT/$f" ] && ui_here+=("$f"); done
if [ "${#ui_here[@]}" -gt 0 ]; then UI_PKG_CHANGED=("${ui_here[@]}"); else UI_PKG_CHANGED=(); fi
run() {  # run <label> <dir> <command...>
  local label="$1" dir="$2"; shift 2
  check "$label"
  if ( cd "$dir" && "$@" ) >"/tmp/pre-push-${label//[^a-zA-Z0-9]/_}.log" 2>&1; then
    echo OK
  else
    echo FAIL
    tail -6 "/tmp/pre-push-${label//[^a-zA-Z0-9]/_}.log"
    fail=1; hard=1
  fi
}

# THE CHEAP SET IS EXECUTED, NOT LISTED HERE.
#
# Every line below used to be a hand-written `run check:...`. A hand-written list is always one gate
# behind the next red - on 27 Dec 2026 two pushes in a row went red in CI on gates that existed and
# that this script never ran - so the list is gone: the register declares what each gate needs
# (apps/web/scripts/gate.mjs NEEDS, printed by `--needs`), and this runs every gate whose needs it
# can supply. What it cannot supply - a browser, a database, Windows - stays in the register and is
# named on the coverage line below rather than silently skipped.
#
# A GATE ADDED TO THE REGISTER IS NOW RUN HERE OR NAMED, never forgotten: it is either declared
# cheap, or declared to need something this script cannot give, or UNCLASSIFIED and the coverage
# line says so on every push.
# THE REGISTER LOOP IS ITS OWN STAGE. With 71 gates declared cheap it runs for about a minute on its
# own, and inside the tree stage it pushed that stage past a call budget - the same defect this file
# was split to remove, one level down. Measured 28 Dec 2026: tree 42s without the loop, the loop ~60s.
if want gates; then
# THE STDERR IS KEPT, BECAUSE THE SENTENCE BELOW COMPLAINS ABOUT SILENCE. This line used to be
# `node scripts/gate.mjs --needs --json 2>/dev/null`, and two lines later the stage printed "the register's
# needs report printed nothing" - so the reason was thrown away immediately before the check reported that
# it had no reason. A failure whose explanation is discarded one line above the complaint cannot be
# diagnosed on any machine, and that is the same defect this repository keeps finding: an instrument
# reporting its own silence as the finding.
needs_err="$(mktemp)"
if ! cheap_report="$( cd "$WEB" && node scripts/gate.mjs --needs --json 2>"$needs_err" )"; then
  check "cheap gates (from the register)"
  echo "FAIL (the register's needs report itself failed; its own output follows)"
  sed 's/^/    /' "$needs_err" | tail -20
  rm -f "$needs_err"
  fail=1; hard=1
elif [ -z "$cheap_report" ]; then
  check "cheap gates (from the register)"
  echo "FAIL (the register's needs report printed nothing and exited 0; nothing below it could be run)"
  if [ -s "$needs_err" ]; then echo "  it said, on stderr:"; sed 's/^/    /' "$needs_err" | tail -20; fi
  rm -f "$needs_err"
  fail=1; hard=1
else
  cheap_here="$(printf '%s' "$cheap_report" | jq -r '
    ( .cheap[] ), ( .skipped[] | select((.needs - ["python"]) | length == 0) | .gate )' | sort -u)"
  while IFS= read -r gate; do
    [ -n "$gate" ] || continue
    run "$gate" "$WEB" env PHARMAOS_PYTHON="$PY" npm run --silent "$gate"
  done <<< "$cheap_here"
  rm -f "$needs_err"
fi
fi

if want tree; then

# EVERY MIGRATION HAS ITS INVERSE, AND THIS IS WHERE THAT IS CHEAP. On 27 Dec 2026 the tip went red
# in CI's migration job with one sentence - "FAIL: missing down migration for
# 20261227000300_the_reason_is_a_code" - because packages/db/scripts/verify-up-down.sh requires
# packages/db/downs/<version>_down.sql beside every migration and the batch shipped without one. The
# pairing check is the first thing that script does, before it touches a database; here it is the
# same rule without the cluster, so the same mistake costs seconds instead of a red tip found twenty
# minutes later. THE RULE LIVES IN THAT SCRIPT (its "== pairing check ==" loop); this repeats its
# predicate, and if the rule changes there, this line is what should change with it.
check "migration pairs (downs/)"
missing_pairs=""
for up in "$ROOT"/supabase/migrations/*.sql; do
  version="$(basename "$up" .sql)"
  [ -f "$ROOT/packages/db/downs/${version}_down.sql" ] || missing_pairs="$missing_pairs $version"
done
if [ -z "$missing_pairs" ]; then
  echo "OK ($(ls "$ROOT"/supabase/migrations/*.sql | wc -l) migration(s), each with its inverse)"
else
  echo "FAIL (no packages/db/downs/<version>_down.sql for:$missing_pairs)"
  fail=1; hard=1
fi
# AND THE ONE THAT WAS RED, NOW THAT IT IS GREEN FOR A REASON RATHER THAN AN EXEMPTION. check:secrets found
# itself (a literal fake token in the --plant fixtures at secret-scan.py:177-179), which is why CI was red on
# 40888cb5 and why it was left out of the five above. The fixtures are joined at runtime now - the tree carries
# 0 findings and --plant still catches both - and the three historical findings are excused by one entry scoped
# to that path AT THAT COMMIT, which never excuses the working tree. It costs 11s, and a credential is the one
# thing a push cannot take back.
# THE RATCHET WAS MISSING FROM THIS CHAIN AND ITS NAME HID IT. tools/preflight/land.sh runs the ruff
# ratchet as step 1; this script did not, and because both are called "preflight" an exit 0 from here was
# read as lint-clean. On 26 Dec a batch went out on this script alone and landed 12 findings above its
# per-file ceilings - five files over, one of them 16 against a ceiling of 0. A pre-push that does not
# check lint is a pre-push that will be trusted for the wrong thing again, so the ratchet runs here too,
# with the same command and the same file land.sh reads.
check "ruff ratchet"
if ( cd "$API" && "$PY" ../../tools/lint-rules/check_ruff.py --ratchet ../../tools/lint-rules/ruff.ratchet.json ) >/tmp/pre-push-ruff.log 2>&1; then
  echo OK
else
  echo FAIL; grep -E "^  |^FAIL|^A new finding" /tmp/pre-push-ruff.log | head -8; fail=1; hard=1
fi

# SIX CHECKS THAT EACH TAKE SECONDS, AND TWO OF THEM WOULD HAVE CAUGHT TONIGHT'S REDS BEFORE THE
# PUSH. The sixth, check-string-constants, compares every changed python file's string values to
# the base branch: on 1 Jan a reflow wrapped lines inside a SQL literal and the query carried a bare
# "to" line, and no gate on main could see it - the file parsed, typed and formatted. On 26 Dec a batch landed with two migration numbers each carried by two files
# (check-migration-ids) and two money quantize calls relying on the interpreter default
# (check-money-rounding); both were found by another agent on a clean worktree after the push, not
# here. The other three ask the questions a schema change can break: the models against the
# migrations, the migrated schema against what the app declares, and whether one test's data can
# reach another's.
for checker in check-migration-ids check-money-rounding check-test-isolation check_duplicate_definitions check-sale-session check-string-constants; do
  check "$checker"
  if ( cd "$API" && "$PY" "scripts/$checker.py" ) >"/tmp/pre-push-$checker.log" 2>&1; then
    echo OK
  else
    echo FAIL; grep -E "^FAIL|^  " "/tmp/pre-push-$checker.log" | head -6; fail=1; hard=1
  fi
done
check "check:models-match-migrations"
if ( cd "$WEB" && npm run --silent check:models-match-migrations ) >/tmp/pre-push-models.log 2>&1; then
  echo OK
else
  echo FAIL; tail -4 /tmp/pre-push-models.log; fail=1; hard=1
fi

# black reads the API tree, not the web one.
check "black --check"
if ( cd "$API" && "$PY" -m black --check src tests ) >/tmp/pre-push-black.log 2>&1; then
  echo OK
else
  echo FAIL; tail -4 /tmp/pre-push-black.log; fail=1; hard=1
fi

# TWO SOURCE-SCANNING GATES THAT NOTHING INVOKED, AND THAT CHANGE WHEN A DEFECT IS CAUGHT.
#
# Found by asking the tree which gates are in no chain at all: check:null-on-error and
# check:numeric-isolation read source rather than a rendered page, so they belong here rather than in the
# browser job, and their verdict arrives before the push instead of forty minutes after it.
#
# check:error-subjects joins them now that its own construction bug is fixed: an exemption written as
# `key@file:line` was checked against the population of BARE keys, so naming a site made the entry report
# itself as stale and the only way to use the mechanism was to delete the entry. Staleness now branches -
# a site exemption is stale when its key leaves the population or that file:line stops rendering it - and
# the gate prints its exemption count beside its failure count so a green is never bare.
#
# check:ratchet-hygiene is NOT wired here: it runs the manifest generator in --check mode, which belongs
# with the manifest gate, and its two findings tonight were the tree's (two ratchet files ported from a
# branch nobody ships, read by no gate) rather than its own.
for scanner in check-null-on-error check-numeric-isolation check-error-subjects; do
  check "$scanner"
  if ( cd "$ROOT" && node "tools/design-rules/$scanner.mjs" ) >"/tmp/pre-push-$scanner.log" 2>&1; then
    echo OK
  else
    echo FAIL; grep -E "^FAIL|^  " "/tmp/pre-push-$scanner.log" | head -5; fail=1; hard=1
  fi
done

# THE TEN INVARIANTS THE API GATE MEASURES, AND NOTHING ELSE DID.
#
# On 26 Dec this script exited 0 on a tree that then failed ten chunks of the API gate, every one of them
# under a test that had not changed: the invariants were nobody's job between a push and a verdict that
# arrives forty minutes later, on a tree nobody is watching. Six of the ten read the tree; four need a
# migrated database (and the suite's own session hook needs one even for the six, which is why this is one
# block rather than two).
#
# When a DSN is present all ten run. When it is not, this prints ABSTAINED and NAMES what did not run, and
# says the tree is not certified - because a gate that prints NOT RUN when it means "I had nothing to
# measure against" is the same defect as a green that measured the wrong tree.
# HARNESS FILES ARE GATES, AND THIS SET DID NOT LOOK AT THEM. On 26 Dec a push carried a harness edit with a
# parse error in it: eslint names it in seconds, but nothing here read harness/*.mjs, so CI found it twenty
# minutes later on a tree nobody was watching. Every harness/*.mjs that differs from what is already pushed
# is parsed and linted before the push. When this tree cannot name what is pushed, it checks ALL of them -
# more than asked for, never less, because a base that cannot be resolved is not a reason to look at nothing.
if [ -n "$HARNESS_BASE" ] && git -C "$ROOT" rev-parse --verify -q "$HARNESS_BASE" >/dev/null 2>&1; then
  mapfile -t HARNESS_CHANGED < <(git -C "$ROOT" diff --name-only "$HARNESS_BASE"...HEAD -- 'apps/web/harness/*.mjs')
  HARNESS_SCOPE="differing from $HARNESS_BASE"
else
  mapfile -t HARNESS_CHANGED < <(cd "$ROOT" && ls apps/web/harness/*.mjs 2>/dev/null)
  HARNESS_SCOPE="ALL of them, because this tree could not name what is already pushed"
fi
# A DELETED FILE HAS NO PARSE. The diff names what changed, deletions included, and `node --check` on a path
# that is gone reports a missing module as though the tree were broken - which is how a correct deletion
# (check-frame-height.mjs, whose subject moved into the capture) read as a red gate. Filtered to what exists,
# so the set is every harness gate still here that differs from what is pushed.
harness_here=()
for f in "${HARNESS_CHANGED[@]:-}"; do [ -f "$ROOT/$f" ] && harness_here+=("$f"); done
if [ "${#harness_here[@]}" -gt 0 ]; then HARNESS_CHANGED=("${harness_here[@]}"); else HARNESS_CHANGED=(); fi
check "harness lint+parse"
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
    fail=1; hard=1
  fi
fi

# THE TREE STAGE ENDS HERE.
fi

# THE DATABASE STAGE. Both of these need a migrated database, and both were the slow half of what
# used to be one call: the schema/model comparison and the ten invariants the API gate measures. A
# cluster that is not running is named as NOT RUN with the command that opens it, never as a pass.
if want db; then
# THIS ONE NEEDS A MIGRATED DATABASE, so it runs when one is named and says so when it is not.
# A check that silently passes without its subject is the failure mode this whole chain exists to stop.
#
# AND A CLUSTER THAT IS NOT RUNNING IS NOT A SCHEMA DEFECT. The QA cluster does not survive a sandbox
# restart, and on 27 Dec 2026 this line printed "check-schema-parity FAIL" three times in one session
# for a database nobody was serving - a product-shaped red about a missing process, which is the exact
# class of misleading verdict this chain exists to refuse. The port is probed first, and a closed port
# is NOT RUN with the command that opens it.
check "check-schema-parity"
# GUARDED, because line 124 tests the variable and these three lines expanded it unguarded: with
# PHARMAOS_SCHEMA_DSN unset the script died here under `set -u` and EVERY check after this point
# never ran - the chain stopped before it measured and printed nothing about what it skipped.
schema_hostport="${PHARMAOS_SCHEMA_DSN:-}"
schema_hostport="${schema_hostport#*@}"
schema_hostport="${schema_hostport%%/*}"
schema_port="${schema_hostport##*:}"
if [ -n "${PHARMAOS_SCHEMA_DSN:-}" ] && ! (exec 3<>"/dev/tcp/${schema_hostport%%:*}/${schema_port}") 2>/dev/null; then
  echo "NOT RUN (nothing is listening on ${schema_hostport} - start it with: PG_PORT=${schema_port} PG_DATA=/tmp/pgdata-${schema_port} PG_DB=pharmaos_qa_fresh bash tools/preflight/qa-cluster.sh start, then migrate)"
  NOTRUN=1
elif [ -n "${PHARMAOS_SCHEMA_DSN:-}" ]; then
  if ( cd "$API" && "$PY" scripts/check-schema-parity.py "$PHARMAOS_SCHEMA_DSN" ) >/tmp/pre-push-check-schema-parity.log 2>&1; then
    echo OK
  else
    echo FAIL; tail -6 /tmp/pre-push-check-schema-parity.log; fail=1; hard=1
  fi
else
  echo "NOT RUN (set PHARMAOS_SCHEMA_DSN to a migrated database; it compares the schema to the models)"
  NOTRUN=1
fi
INVARIANT_DSN="${PHARMAOS_INVARIANT_DSN:-${TEST_DATABASE_URL:-}}"
INVARIANTS_TREE_ONLY="tests/test_error_code_registry_parity.py tests/test_response_key_audit_cycle.py tests/test_order_totality.py tests/test_no_naive_today.py tests/test_lint_ratchet.py tests/test_response_models.py"
INVARIANTS_NEED_DB="tests/test_route_query_budget.py tests/test_transaction_boundary.py tests/test_eptts_location_code.py tests/test_license_gate_m2.py"
check "api invariants (10)"
# THE SAME MISSING PROCESS, IN THE SAME WORDS. On 28 Dec 2026 these two database checks disagreed about
# one dead cluster on one screen: check-schema-parity printed NOT RUN with the command that starts it,
# and the invariants printed a RED, because pytest's conftest refuses to wait for a database nobody is
# serving. A red that means "I could not look" is the defect this chain exists to remove, so the
# invariants probe the port first and say the same thing the parity check says. The conftest refusal is
# untouched: it is the backstop for every other route into pytest, and this stops BEFORE the command
# that would fail rather than softening what happens when that command runs.
inv_hostport="${INVARIANT_DSN#*@}"; inv_hostport="${inv_hostport%%/*}"; inv_port="${inv_hostport##*:}"
if [ -n "$INVARIANT_DSN" ] && ! (exec 3<>"/dev/tcp/${inv_hostport%%:*}/${inv_port}") 2>/dev/null; then
  echo "NOT RUN (nothing is listening on ${inv_hostport} - start it with: PG_PORT=${inv_port} PG_DATA=/tmp/pgdata-${inv_port} PG_DB=pharmaos_qa_fresh bash tools/preflight/qa-cluster.sh start, then migrate)"
  NOTRUN=1
elif [ -n "$INVARIANT_DSN" ]; then
  if ( cd "$API" && env PYTHONPATH="$API/src" TEST_DATABASE_URL="$INVARIANT_DSN" \
        PHARMAOS_QA_PORT="${PHARMAOS_QA_PORT:-55444}" "$PY" -m pytest \
        $INVARIANTS_TREE_ONLY $INVARIANTS_NEED_DB -q -p no:cacheprovider ) \
        >/tmp/pre-push-invariants.log 2>&1; then
    # THE NUMBER PRINTED IS THE NUMBER THAT RAN. "collected" would be the plan; "executed" is the fact.
    executed="$(grep -oE 'executed [0-9]+' /tmp/pre-push-invariants.log | tail -1 | grep -oE '[0-9]+')"
    echo "OK ($(grep -oE 'passed [0-9]+' /tmp/pre-push-invariants.log | tail -1 | grep -oE '[0-9]+') passed of ${executed:-0} executed, 10 invariant file(s), imports from $API/src)"
  else
    echo "FAIL"; grep -E "^(FAILED|ERROR)|SUITE:|REFUSING" /tmp/pre-push-invariants.log | head -8; fail=1; hard=1
  fi
else
  echo "ABSTAINED (no PHARMAOS_INVARIANT_DSN or TEST_DATABASE_URL)"
  echo "  10 invariants NOT RUN - 6 read the tree: error-code registry parity, response keys, order totality,"
  echo "  no naive today, lint ratchet, response models; 4 need a database: route query budget, transaction"
  echo "  boundary, eptts location code, license gate. THE TREE IS NOT CERTIFIED."
  NOTRUN=1
fi

fi

# THE WEB-LINT STAGE. Its own stage because the suite below is ~106s on its own and eslint over every
# changed web file does not fit in the same call: two stages that each finish beat one that gets cut.
if want lint; then
# EVERY CHANGED WEB FILE IS LINTED, NOT ONLY THE HARNESS ONES. On 26 Dec pre-push was green twice while CI
# went red twice on the same class of thing: `black` on a Python test a patch brought, and a raw design
# literal (pharmaos-design-values/no-raw-design-values) in a screen this set had no opinion about. The
# harness block above linted its own files with eslint and nothing linted the files a reader actually sees.
# Same base, same eslint config, the file set widened from apps/web/harness to apps/web/src.
#
# AND THEN IT STOPPED ONE DIRECTORY SHORT, WHICH COST A THIRD RED. CI's `pnpm lint` lints `apps/web`, and
# this set was apps/web/src only - so apps/web/scripts, where check-register.mjs and the gate runner live,
# was linted by nothing before a push. Commit 11cee381 generalised --prove-union over two-or-four slices
# and left the merge beside it still naming the old variables: eslint reports 18 "no-undef" errors, CI's
# lint step went red, and pre-push had been green because the file was outside this glob. The scripts
# directory is in the set for the same reason the src directory is: it is what CI lints.
check "web lint (changed files)"
if [ "${#WEB_CHANGED[@]}" -eq 0 ]; then
  echo "OK (no apps/web/src or apps/web/scripts file $WEB_SCOPE)"
else
  web_rel=()
  for f in "${WEB_CHANGED[@]}"; do web_rel+=("${f#apps/web/}"); done
  if ( cd "$WEB" && npx eslint "${web_rel[@]}" ) >/tmp/pre-push-web-eslint.log 2>&1; then
    echo "OK (${#web_rel[@]} file(s) $WEB_SCOPE linted)"
  else
    echo "FAIL (${#web_rel[@]} file(s) $WEB_SCOPE linted with CI's config)"
    tail -12 /tmp/pre-push-web-eslint.log
    fail=1; hard=1
  fi
fi

fi

# THE WHOLE WEB SUITE, BECAUSE A TEST CAN DEPEND ON A FILE IT NEVER IMPORTS.
#
# This step used to run `vitest related`, which follows imports: the tests that `import` a changed
# module. That is the wrong relation for this tree, and it let a red tip through on 27 Dec 2026.
# Commit 3265d3dd converted the compliance page's tables to the DataTable primitive; a test in
# src/lib/ereceipt-surface.test.ts pins the page's render path by reading the page's SOURCE with
# readFileSync. There is no import edge for `related` to follow, so pre-push ran green while CI's
# `pnpm test` failed on exactly that file (run 52093573353: "column.the-table-says-what-the-
# authority-did" and "type.a-credit-note-is-not-a-sale-on-this-screen"). A red tip that CI finds
# twenty minutes later costs more than two minutes here.
#
# MEASURED: the whole suite is about two minutes on this machine, against a pre-push that was
# already ~3.5 minutes. So the filter is gone rather than widened: any change under apps/web/src
# runs every web test, and the count on the line is vitest's own.
if want web; then
check "web tests (whole suite)"
# "WHOLE SUITE" MEANT ONE PACKAGE'S SUITE. This row ran `npx vitest run` inside apps/web and called that the
# whole suite, while packages/ui carries ten .test.tsx files with their own vitest.config.ts - run by CI's
# recursive `pnpm test` and by nothing here. A name wider than its population, in the tool that guards the
# push. Both suites now run, with the same `vitest run` each package's own `test` script uses, and the two
# packages that have a test script are the whole JS test population: apps/web and packages/ui are the only
# workspace members with one, so CI's turbo run reaches exactly these two.
if [ "${#WEB_CHANGED[@]}" -eq 0 ] && [ "${#UI_PKG_CHANGED[@]}" -eq 0 ]; then
  echo "OK (no apps/web/src, apps/web/scripts or packages/ui/src file $WEB_SCOPE)"
else
  # BOTH LOGS ARE TRUNCATED BEFORE EITHER ARM RUNS. The ui arm only runs when the web arm succeeds (the &&),
  # so on a red web arm the else branch below grepped a file left by an earlier run and printed another tree's
  # numbers under this tree's name. A misleading red rather than a false green, but a reader cannot tell them
  # apart from the line, and a stale file is not a measurement.
  : > /tmp/pre-push-web-vitest.log
  : > /tmp/pre-push-ui-vitest.log
  if ( cd "$WEB" && npx vitest run ) >/tmp/pre-push-web-vitest.log 2>&1 &&
     ( cd "$ROOT/packages/ui" && npx vitest run ) >/tmp/pre-push-ui-vitest.log 2>&1; then
    # The count comes from vitest's own summary line, with the colour codes stripped: a grep that
    # misses it must say it did not parse the count, never that no test file imports the change -
    # a change to i18n.ts or layout.tsx is imported by nearly every test, and the first version of
    # this line printed "no test file imports the change" after running the whole suite green.
    web_tests=$(sed 's/\x1b\[[0-9;]*m//g' /tmp/pre-push-web-vitest.log | grep -E '^ +Tests +[0-9]' | tail -1 | tr -s ' ')
    ui_tests=$(sed 's/\x1b\[[0-9;]*m//g' /tmp/pre-push-ui-vitest.log | grep -E '^ +Tests +[0-9]' | tail -1 | tr -s ' ')
    echo "OK (apps/web ${web_tests:-ran green, summary line not parsed}; packages/ui ${ui_tests:-ran green, summary line not parsed})"
  else
    echo "FAIL (a JS test suite is red - apps/web or packages/ui, named below)"
    grep -E "FAIL |AssertionError|Tests +[0-9]" /tmp/pre-push-web-vitest.log | tail -6
    echo "  -- packages/ui:"
    grep -E "FAIL |AssertionError|Tests +[0-9]" /tmp/pre-push-ui-vitest.log | tail -6
    fail=1; hard=1
  fi
fi
# THE PRODUCT IS SERVED ONCE, FROM THIS TREE, AND THE PAGE IS ALIVE. The two defects this catches were
# both invisible to a status code: a stylesheet the product could not serve, and a page that answered
# 200, loaded every chunk, logged nothing and never mounted. It runs whether or not a web file changed,
# because the failure is a property of the tree.
check "app serves and mounts"
# REQUIRES: BUILD. The row serves the product from this tree with `next dev`, so on a worktree that has never
# built the app it fails with "ENOENT ... .next/dev/server/pages/_app/build-manifest.json" - a red about a
# missing artefact, not about the tree. That was the fourth instance in one night of a check reporting a
# precondition as a defect (the register reader's 78, the land chain's step 6, the guard list's database), so
# it is declared here, where the row lives, and recorded as NOT RUN rather than fixed by making the chain
# build the app: a chain that builds is a chain nobody runs on a small change.
if [ ! -d "$WEB/.next" ]; then
  echo "NOT RUN (requires: build - this worktree has no apps/web/.next, and the row serves the product from this tree)"
  NOTRUN=1
else
( cd "$WEB" && npm run -s check:app-serves ) >/tmp/pre-push-serve.log 2>&1
serve_rc=$?
if [ "$serve_rc" -eq 0 ]; then
  # BOTH ARMS MEASURED. The login line first, then the authenticated one, each its own sentence.
  tail -2 /tmp/pre-push-serve.log
elif [ "$serve_rc" -eq 78 ]; then
  # THE LOGIN ARM MEASURED AND THE AUTHENTICATED ONE COULD NOT. That is not a green - the arm that
  # catches the defect this gate was built for did not run - and it is not a red about the tree either.
  # It is NOT RUN, with the missing piece named on the line, and the tree is not certified by this stage.
  grep -E '^OK |^NOT RUN ' /tmp/pre-push-serve.log | tail -2
  NOTRUN=1
elif grep -qE 'ENOENT[^|]*\.next/dev/server/pages/_app/build-manifest\.json' /tmp/pre-push-serve.log 2>/dev/null; then
  # REQUIRES: BUILD, DETECTED WHERE IT IS REPORTED. The row's precondition is not "there is no .next" - a
  # worktree can have a .next that never served a page - it is the dev build artefact the row needs, and the
  # only place that is named with certainty is the row's own failure: "ENOENT ... .next/dev/server/pages/
  # _app/build-manifest.json". Measured on this tree: the directory exists, so a `[ ! -d .next ]` guard let
  # the row run and it went red on the missing artefact - a precondition reported as a defect, again.
  echo "NOT RUN (requires: build - the row needs a tree that has served a page, and this one has no dev build: $(grep -oE 'ENOENT[^|]*\.next/dev/server/pages/_app/build-manifest\.json' /tmp/pre-push-serve.log | head -1))"
  NOTRUN=1
else
  echo "FAIL (the product could not be served and mounted - the state is named above)"
  tail -4 /tmp/pre-push-serve.log
  fail=1; hard=1
fi
fi
fi

# WHAT THIS RUN MEASURED, IN THE REGISTER'S OWN TERMS.
#
# Two pushes in a row on 27 Dec 2026 went red in CI on gates that existed and that this script never
# ran - the web suite behind a `vitest related` filter, then the migration pairing check. The list
# above is now generated from the register's declaration rather than written here, so the drift that
# caused both is gone by construction: a gate is either cheap and runs above, or it needs something
# this script cannot supply, or it is unclassified and this line says so.
#
# THE UNCLASSIFIED COUNT IS PRINTED ON EVERY PUSH, not only when something fails: an unclassified
# gate is the next red nobody has met, and a number in front of whoever pushes falls, while a number
# discovered one CI failure at a time does not.
# The coverage count belongs to the tree stage: it is the count of gates the register let THIS box run,
# and the other stages run one gate each. In those stages the count would read "ran 0 cheap gate(s)",
# which is a true sentence saying a false thing.
if want tree; then
check "gate coverage"
coverage_report="$( cd "$WEB" && node scripts/gate.mjs --needs --json 2>/dev/null )"
if [ -z "$coverage_report" ]; then
  echo "FAIL (the register's needs report printed nothing; a count over silence proves nothing)"
  fail=1; hard=1
else
  ran="$(printf '%s\n' "${cheap_here:-}" | grep -c . || true)"
  total="$(printf '%s' "$coverage_report" | jq -r '.total')"
  unclassified="$(printf '%s' "$coverage_report" | jq -r '.unclassified | length')"
  blocked="$(printf '%s' "$coverage_report" | jq -r '
    [ .skipped[] | select((.needs - ["python"]) | length > 0) ] | length')"
  reasons="$(printf '%s' "$coverage_report" | jq -r '
    [ .skipped[] | select((.needs - ["python"]) | length > 0) | .needs[] ] | unique | join(",")')"
  echo "OK (ran ${ran} cheap gate(s) from the register; ${blocked} need what this box cannot give (${reasons:-none}); ${unclassified} unclassified of ${total})"
fi
fi

# A stage is recorded only when the script REACHES this line: a cut, a red, or a `set -u` death
# above records nothing, and the aggregate keeps saying "unreported" - which is the truth.
if [ "$STAGE" = "all" ]; then
  for st in tree gates db lint web; do
    if [ "$NOTRUN" -eq 1 ]; then record_notrun "$st"; else record_stage "$st"; fi
  done
elif [ "$NOTRUN" -eq 1 ]; then
  record_notrun "$STAGE"
else
  record_stage "$STAGE"
fi

# A STAGE THAT RAN AND WAS RED IS A DIFFERENT FACT FROM A STAGE THAT NEVER RAN. The evening has been
# about not letting those two blur, so a red is RECORDED before the exit, with its check count: the
# next invocation reads "db ran and was red" instead of filing it under unreported beside a stage
# nobody started. An --stage all run cannot attribute a red to one stage, so it records nothing and
# says why - a guess about which stage failed is the thing this file refuses to print.
if [ "$fail" -ne 0 ]; then
  echo ""
  echo "PRE-PUSH: at least one gate above is red. Fix them in ONE commit - do not push to find the next one."
  if [ "$STAGE" = "all" ]; then
    echo "PRE-PUSH: an --stage all run cannot say which stage went red, so nothing is recorded. Run the stages one per call."
  else
    record_red "$STAGE"
    echo "PRE-PUSH: stage $STAGE ran and is RED ($STAGE_CHECKS check line(s) printed); recorded red for $TREE."
  fi
fi
echo ""
# THREE WAYS A STAGE CAN FAIL TO BE A REPORT, kept apart so the line names the fact rather than a
# category: ran and was red, never recorded for this tree, and recorded but measured nothing.
red=""
notrun=""
missing=""
empty=""
for st in tree gates db lint web; do
  if ! stage_fresh "$st"; then missing="${missing:+$missing }$st"
  elif stage_red "$st"; then red="${red:+$red }$st"
  elif stage_notrun "$st"; then notrun="${notrun:+$notrun }$st"
  elif [ "$(stage_checks "$st")" -lt 1 ]; then empty="${empty:+$empty }$st"; fi
done
if [ -z "$red" ] && [ -z "$notrun" ] && [ -z "$missing" ] && [ -z "$empty" ]; then
  echo "PRE-PUSH: every cheap gate is green - all five stages (tree, gates, db, lint, web) reported for $TREE. A push now measures the whole tree, which is what a push is for."
else
  # THE AGGREGATE LINE IS EARNED, NOT PRINTED. One stage green is not a green tree, and saying so is
  # the whole reason this file was split: the alternative was a cut that read like a pass.
  if [ "$fail" -eq 0 ]; then
    echo "PRE-PUSH: stage $STAGE reported for $TREE, and the tree is NOT certified: ran and was RED: ${red:-none}; NOT RUN for a missing dependency: ${notrun:-none}; never reported: ${missing:-none}; recorded but measured nothing (0 checks): ${empty:-none}."
  else
    echo "PRE-PUSH: stage $STAGE ran and is RED for $TREE; ran and was RED: ${red:-none}; NOT RUN for a missing dependency: ${notrun:-none}; never reported: ${missing:-none}; recorded but measured nothing (0 checks): ${empty:-none}."
  fi
  # ONE STAGE PER CALL, because that is the whole point of the split: a line that told you to run
  # three stages in one command would hand back the cut this file exists to remove.
  for st in $red $notrun $missing $empty; do
    echo "          next: tools/preflight/pre-push.sh --stage $st"
  done
  # A TREE THIS SCRIPT HAS JUST CALLED UNCERTIFIED IS NOT A GREEN RUN. `fail` used to be set only by a red
  # check, so a stage that never reported, or recorded NOT RUN for a missing dependency, or recorded with zero
  # checks left fail=0: the script printed its own NOT CERTIFIED sentence and exited 0, and land.sh - which
  # runs this at step 11 and reads only the exit code - recorded step 11 as passed on a tree this file had
  # just declared uncertified. A green with a contradiction printed underneath it is worse than a red.
  #
  # IT APPLIES TO --stage all, WHICH IS WHAT land.sh RUNS, AND NOT TO A SINGLE-STAGE RUN. A `--stage tree`
  # invocation is one stage reporting what it measured; the other four are absent by construction, and
  # failing every single-stage call would make the one-stage-per-call workflow this file prescribes look
  # broken. So what changes: an --stage all run that leaves any stage unreported, NOT RUN or empty now exits
  # 1. What does not change: a single stage still exits 0 when its own checks are green.
  if [ "$STAGE" = "all" ]; then fail=1; fi
fi
# A RED TREE AND AN UNCERTIFIED TREE ARE TWO FACTS, AND THE EXIT CODE SAYS WHICH. `hard` is set wherever a
# check went red; `fail` alone means the stages were not all reported, or one abstained, or one measured
# nothing - the sentence this script prints says NOT certified, and that is 78, this tree's "not measured".
# land.sh records 78 as NOT RUN and carries on to step 12; it records 1 as a red and stops. Without the
# distinction a chain could never reach its last step on a worktree that has not built the app, which is the
# same defect as every other one tonight: two states, one exit code.
# THE STAGES THIS INVOCATION COVERED, AND ONLY THOSE. The block above sets fail for an --stage all run, which
# is what land.sh runs. A SINGLE-STAGE RUN WAS STILL EXITING 0 WHILE PRINTING ITS OWN NOT-CERTIFIED SENTENCE:
# `pre-push.sh --stage db` with no cluster printed "NOT RUN for a missing dependency: db ... the tree is NOT
# certified" and exited 0, so a caller that reads only the exit code - which is every caller, including the
# hook - recorded a pass on a stage that measured nothing. The three states are the same three the sentence
# names: never reported for this tree, recorded NOT RUN, recorded with zero check lines. A stage this call did
# not cover is not this call's failure: `--stage tree` cannot be failed by `db` being absent, because that is
# the one-stage-per-call workflow this file prescribes.
if [ "$STAGE" = "all" ]; then covered="tree gates db lint web"; else covered="$STAGE"; fi
for st in $covered; do
  # A RECORDED RED IS RED, NOT UNMEASURED, so `hard` is set here as well as `fail`: 78 says "nobody looked",
  # and a stage with a recorded red is one where somebody looked and found a failure. No path is known to
  # reach this today - an --stage all run sets hard above when a check goes red in the same run, and a
  # single-stage run re-records its own stage - so this is set for the case a later change makes reachable,
  # and the comment says that instead of describing a state the code cannot enter. The hard check therefore
  # sits BELOW the loop, after the only place the loop can set it.
  if ! stage_fresh "$st"; then fail=1
  elif stage_red "$st"; then fail=1; hard=1
  elif stage_notrun "$st"; then fail=1
  elif [ "$(stage_checks "$st")" -lt 1 ]; then fail=1; fi
done
if [ "$hard" -ne 0 ]; then exit 1; fi
if [ "$fail" -ne 0 ]; then exit 78; fi
exit 0
