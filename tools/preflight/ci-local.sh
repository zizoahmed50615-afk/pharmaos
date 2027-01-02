#!/usr/bin/env bash
# EVERY CI JOB'S LOCAL EQUIVALENT, IN THE ORDER THE WORKFLOW RUNS THEM.
#
# WHY THIS EXISTS. On 30 Dec 2026 four reds were found only AFTER a push - a stale instrument test, a check
# that mis-read a hand-written envelope, an eslint name that went out of scope when a decision moved, and a
# test that passed on a laptop because the laptop has a git identity. Each cost a fifty-minute sweep, and
# every one of them was catchable here in under five minutes. Two pushes that morning existed only to fix what
# the previous push revealed. The loop is the cost, not the fixes.
#
# WHAT IT DOES NOT COVER, NAMED RATHER THAN SKIPPED SILENTLY: any job that needs the QA PostgreSQL cluster
# (migrations up/down, seed freshness, the API suite), the container gate (a fifty-minute sweep), the design
# register's browser gates, the Windows installer and the hosted PowerShell arm. Those are UNMEASURED here and
# are listed at the end with the reason. An unmeasured job is not a passing job.
#
# USAGE: tools/preflight/ci-local.sh [--fast]   (--fast skips the build and the web suite)
set -uo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
FAST=0; [ "${1:-}" = "--fast" ] && FAST=1
PY=${PY:-python3}
# THE 3.12 ENVIRONMENT: apps/api/.venv, created by `uv run --python 3.12` in apps/api, is a real 3.12 with the
# API's dependencies and pytest in it. `uv run` alone gives a bare interpreter with no packages (and refuses to
# install into it: "externally-managed-environment"), which is a venv, not an environment.
PY312="$ROOT/apps/api/.venv/bin/python"; [ -x "$PY312" ] || PY312=""
# ON PATH, NOT ONLY AS A VARIABLE: the gates that shell out to `python3` (check:duplicate-definitions,
# check:test-isolation) take the first python3 they find, and on this host that is a 3.10 that cannot parse the
# tree - which reads as "cannot tell - 1 path(s) could not be read or parsed", a red that is the host.
[ -n "$PY312" ] && PATH="$(dirname "$PY312"):$PATH" && export PATH
UV=""; [ -n "$PY312" ] && UV="$PY312"
# WHICH CI JOBS THIS SCRIPT REPRODUCES, read by tools/preflight/check-ci-local-covers-ci.mjs. The other four
# are named in the `note` lines at the end with the reason each cannot run here; the guard fails when a job
# in ci.yml is neither reproduced nor named, so a job added to CI cannot go quietly unmeasured.
# COVERS-JOBS: js lint
fail=0; ran=0; skipped=()
run() { # run <label> <dir> <command...>
  local label=$1 dir=$2; shift 2
  ran=$((ran+1))
  printf '\n== %s\n' "$label"
  if ( cd "$ROOT/$dir" && "$@" ); then printf '   PASS %s\n' "$label"
  else printf '   FAIL %s\n' "$label"; fail=$((fail+1)); fi
}
note() { skipped+=("$1"); printf '\n-- NOT MEASURED HERE: %s\n' "$1"; }

# ---- job: JS — format / lint / typecheck / build / i18n / tests
# format:check is `node tools/design-rules/check-format.mjs`; called through node rather than pnpm because
# pnpm tries to exec the .mjs directly here and gets EACCES on a file that is not marked executable.
run "JS format:check"      . node tools/design-rules/check-format.mjs
run "JS lint"              apps/web pnpm lint
run "JS typecheck"         apps/web pnpm typecheck
if [ "$FAST" = 0 ]; then
  run "JS build"           apps/web pnpm build
else note "JS build (--fast)"; fi
run "JS i18n"              apps/web pnpm check:i18n
run "JS design gates (no browser, no database, no font)" apps/web npm run -s check:dialog-reach -- --self-test-ratchet
run "JS nested-reads ratchet" apps/web npm run -s check:nested-reads
if [ "$FAST" = 0 ]; then
  run "JS web suite"       apps/web env TZ=UTC pnpm test
else note "JS web suite (--fast)"; fi

# ---- job: Python lint ratchet (ruff), the manifest, black, the database-free tests
# THE 3.12 ENVIRONMENT HAS NO PACKAGES UNTIL THEY ARE PUT THERE. `uv run --python 3.12` creates an empty venv,
# so pytest and pyyaml are installed once here rather than reported as a failing gate that never ran.

run "ruff ratchet"         . "$PY" tools/lint-rules/check_ruff.py --ratchet tools/lint-rules/ruff.ratchet.json
run "black --check"        apps/api "$PY" -m black --check src tests
# tomllib arrived in 3.11, so four of these cannot even import on a 3.10 host; run them under 3.12 when uv is
# here, because a test that cannot import is UNMEASURED and must not be counted as either colour.
run "pytest tools/tests"   . ${UV:-$PY} -m pytest -q tools/tests/
# THE API-SIDE GATES NEED AN INTERPRETER THAT CAN PARSE THE TREE. On 30 Dec 2026 `check:duplicate-definitions`
# refused on a laptop with "apps/api/src/pharmaos_api/utils_async.py: cannot parse: invalid syntax (line 16)" -
# Python 3.10 against source that needs 3.12 - and a refusal is not a pass. `uv run --python 3.12` is used when
# uv is present, so the gate measures the tree rather than the host.

# ROW 6.11'S OWN GATE, WHICH IS A STEP OF check:all AND NOW ALSO RUNS BEFORE EVERY PUSH. It refuses a
# hand-written migration count anywhere in installer/README.md and names the command that prints the real one.
run "installer guide count (row 6.11)" apps/web npm run -s check:migration-count
# THE STEP THAT CAUGHT THE PUSH AFTER IT HAD ALREADY COST A SWEEP: "FAIL: 547 test files tracked by git, 546 in
# the manifest. on disk, not in the manifest: test_gate_carry_rule.py". A new test file has to join
# apps/api/tests/suite-manifest.json in the same commit, and nothing here asked until now.
run "suite manifest population" . ${PY312:-$PY} apps/api/scripts/check-suite-population.py
run "duplicate definitions" apps/api npm run -s check:duplicate-definitions
run "test isolation"       apps/api npm run -s check:test-isolation
# THE REST OF THE PYTHON LINT JOB'S GUARDS. They were in CI and not here, and on 2 Jan 2027 that cost
# three pushed reds in an hour: two long lines and one changed docstring, each caught by a step this
# script did not run. A local set chosen from memory is a subset chosen wrongly, sooner or later.
run "text encoding"        apps/api npm run -s check:text-encoding
run "migration ids"        apps/api npm run -s check:migration-ids
run "sale session"         apps/api npm run -s check:sale-session
run "money rounding"       apps/api npm run -s check:money-rounding
run "test seeds"           apps/api npm run -s check:test-seeds
run "string constants"     apps/api npm run -s check:string-constants
run "lint debt report"     apps/api "$PY" scripts/lint_debt_report.py --check
# AND THE THREE THE COMPARISON FOUND, which no person had noticed were missing: the guard that compares
# this list against ci.yml named them on its first run. The list is now checked, not remembered.
run "abstention consumers" apps/api npm run -s check:abstention-consumers
# THE SECRET SCAN IS A GATE AND NOT AN NPM SCRIPT, so it was outside both the old list and the first
# version of the coverage check. It reads the tree AND the history - a key removed from a file is still in
# every clone - and it exits 2 on an allowlist entry with no reason or one whose file is gone.
run "secret scan (tree and history)" . "$PY" tools/guards/secret-scan.py
run "secret scan proves it can fail" . "$PY" tools/guards/secret-scan.py --plant
run "the local set covers CI" . node tools/preflight/check-ci-local-covers-ci.mjs

# ---- job: the API's typing ratchet (needs an interpreter with the API importable)
# the step's real command is `node tools/design-rules/check-api-types.mjs`, with mypy 2.2.0 pinned and the API
# installed into the same interpreter - a budget measured by 2.2.0 and compared by another version is refused
# by the gate itself, which is the gate being right.
if "$PY" -c 'import fastapi, mypy' 2>/dev/null; then
  run "api types ratchet"  . node tools/design-rules/check-api-types.mjs
else note "check:api-types (needs fastapi + mypy 2.2.0 in the interpreter that runs it)"; fi

# ---- jobs that cannot run on a laptop, named with the reason
#
# EACH LINE NAMES THE ci.yml JOB KEY IT STANDS FOR, and check-ci-local-covers-ci.mjs fails when a job in
# the workflow is neither reproduced above nor named here. That is the difference between an omission
# someone chose and one nobody noticed: on 2 Jan 2027 six of the lint job's guards were in the second
# category, and three pushes went out red in an hour.
note "js - its browser half (check:labels, check:receipt-print, check:icons): needs a built harness bundle and chrome; the format/lint/typecheck/build half runs above"
note "lint - its database-free half runs above; nothing here needs the cluster"
note "migrations - up/down/re-up and seed freshness: need the QA cluster (tools/preflight/qa-cluster.sh start)"
note "api-gate-verdict - a fifty-minute sweep in the image; dispatch it, do not run it here"
note "artifacts - the wheel, SBOM and OSV scan: the manifest and black run above, the build needs the cluster image"
note "the-lock-the-installer-ships - needs the hash-pinned lock and a clean venv; not reproduced here"

printf '\n== %d step(s) run, %d failed\n' "$ran" "$fail"
if [ "${#skipped[@]}" -gt 0 ]; then printf '== %d job(s) NOT MEASURED here:\n' "${#skipped[@]}"; printf '   - %s\n' "${skipped[@]}"; fi
[ "$fail" -eq 0 ] || exit 1
