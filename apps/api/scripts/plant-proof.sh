#!/usr/bin/env bash
# Prove a plant: green, plant, red, restore, green - in one command, with the evidence printed.
#
# Why this exists. TESTING-STANDARD.md section 1 says the API suite has no plant mechanism, so
# "red on defect" is a sentence in a report rather than something a reader can reproduce. This
# script is the reproduction: it runs one named test four times, in four separate processes, and
# refuses to call the plant proved unless each run ended the way the claim says it did.
#
#   apps/api/scripts/plant-proof.sh <plant-id> <test nodeid>
#   apps/api/scripts/plant-proof.sh --self-check <test nodeid>
#
# The plant itself lives in tests/planting.py and is applied by tests/plant_plugin.py in memory
# only. Nothing is written to the tree, so the "restore" step is not a repair - it is the proof
# that there was nothing to repair.
#
# Exit codes: 0 all steps as required; 1 a step was not as required (the reason is printed);
# 2 the harness refused to run (no database, gate environment, unknown plant).
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
API_DIR="$(cd "$HERE/.." && pwd)"
PY="${PYTHON:-python3}"

# THE CEILING IS A DEV DEPENDENCY, AND A RIG WITHOUT IT MUST NOT READ AS A FAILED PLANT. pytest-timeout
# is named twice in requirements-dev.lock and is not installed by a venv built for the tests alone
# (measured 31 Dec 2026: `import pytest_timeout` -> ModuleNotFoundError, and every run below then died on
# "unrecognized arguments: --timeout=240"). So the flag is passed only when the plugin is there, and the
# run says which way it went - a ceiling that silently disappears is the same defect as a skipped step.
TIMEOUT_ARG=""
if "$PY" -c "import pytest_timeout" >/dev/null 2>&1; then
    TIMEOUT_ARG="--timeout=240"
else
    echo "note: pytest-timeout is not installed, so these runs have no per-test ceiling; install" >&2
    echo "      requirements-dev.lock to get one. The proof does not depend on it." >&2
fi
PLUGIN="tests.plant_plugin"

usage() {
    sed -n '2,20p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 2
}

[ $# -ge 1 ] || usage
MODE="$1"
TARGET="${2:-}"

# A PLANTED RUN MUST NEVER BE A GATE OR CI RUN. The plugin refuses too; this refuses earlier, so a
# stray CI variable cannot even reach a planted process.
for gate_var in API_GATE_CHUNK API_GATE_PORT PHARMAOS_GATE CI GITHUB_ACTIONS; do
    if [ -n "${!gate_var:-}" ]; then
        echo "REFUSING TO RUN: $gate_var is set; a planted run must not be a gate or CI run." >&2
        echo "Unset it and run this by hand: env -u $gate_var $0 $*" >&2
        exit 2
    fi
done

# The table needs no database: it reads the registry, not the product.
if [ "$MODE" = "--table" ]; then
    cd "$API_DIR" || exit 2
    "$PY" -c "import sys; sys.path.insert(0, '.'); from tests.planting import clause_table; print(clause_table())"
    exit $?
fi

if [ -z "${TEST_DATABASE_URL:-}" ]; then
    echo "REFUSING TO RUN: TEST_DATABASE_URL is not set. This proof runs against the real database;" >&2
    echo "the rig recipe is docs/OPS-RIG.md (a PostgreSQL 17 with ICU ar-EG, port 55444)." >&2
    exit 2
fi

cd "$API_DIR" || exit 2

run_plain() { # name
    local log
    log="$(mktemp)"
    "$PY" -m pytest "$TARGET" -q -p no:cacheprovider ${TIMEOUT_ARG:+$TIMEOUT_ARG} >"$log" 2>&1
    local rc=$?
    printf '%s\n' "$log"
    return $rc
}

run_planted() { # plant-id
    local log
    log="$(mktemp)"
    PHARMAOS_PLANT_ID="$1" "$PY" -m pytest "$TARGET" -q -p no:cacheprovider -p "$PLUGIN" \
        ${TIMEOUT_ARG:+$TIMEOUT_ARG} >"$log" 2>&1
    local rc=$?
    printf '%s\n' "$log"
    return $rc
}

# The harness's own judgement of a planted run: 0 only when the test went red, the log names the
# plant, and the failure is an assertion rather than a crash. Extracted so the self-check can ask
# "would you call THIS a proof?" without re-implementing the answer.
judge_planted() { # rc log plant-id
    local rc="$1" log="$2" plant_id="$3"
    if [ "$rc" = "0" ]; then
        printf '  FAIL  planted run stayed green: either the plant does not reach the test, or the\n'
        printf '        test does not cover the defect the plant describes\n'
        return 1
    fi
    if ! grep -q "^\[plant\] $plant_id" "$log"; then
        printf '  FAIL  planted run failed, but the log does not name the plant - a red nobody can\n'
        printf '        attribute is not evidence\n'
        return 1
    fi
    if ! grep -qE "^E   (AssertionError|assert)" "$log"; then
        printf '  FAIL  planted run failed without an assertion: a crash is not a caught defect\n'
        tail -6 "$log" | sed 's/^/        /'
        return 1
    fi
    printf '  PASS  planted red, and the log names %s\n' "$plant_id"
    return 0
}

verdict() { # step-name pass(0/1) log
    # THE RIG HAS TO BE OURS ALONE. Two suites on one database sever each other's connections,
    # and the suite says so rather than failing: that is a refusal to measure, not a red step.
    if grep -q "another test suite is using this database\|REFUSING TO RUN PYTEST" "$3" 2>/dev/null; then
        printf '  STOP  %s could not run: the database is busy (another pytest holds the QA suite lock).\n' "$1"
        printf '        The proof needs the rig to itself; nothing was proved and nothing was written.\n'
        return 2
    fi
    if [ "$2" = "0" ]; then
        printf '  PASS  %s\n' "$1"
    else
        printf '  FAIL  %s\n' "$1"
        printf '        last lines of the run:\n'
        tail -6 "$3" | sed 's/^/        /'
    fi
}

echo "plant proof: $MODE $TARGET"
echo "  database: ${TEST_DATABASE_URL##*@}"

if [ "$MODE" = "--all" ]; then
    # EVERY PLANT THAT NAMES A TEST, one after another, then the table. This is the registry as a
    # report: a clause whose plant is missing is visible in the table rather than implied by a
    # green suite.
    ids="$("$PY" -c "import sys; sys.path.insert(0, '.'); from tests.planting import provable_plants; print(' '.join(p.id for p in provable_plants()))")"
    overall=0
    for plant_id in $ids; do
        nodeid="$("$PY" -c "import sys; sys.path.insert(0, '.'); from tests.planting import PLANTS; print(PLANTS['$plant_id'].nodeid)")"
        if bash "${BASH_SOURCE[0]}" "$plant_id" "$nodeid" >/tmp/plant-all-"$plant_id".log 2>&1; then
            printf '  PROVED  %s\n' "$plant_id"
        else
            printf '  NOT PROVED  %s  (see /tmp/plant-all-%s.log)\n' "$plant_id" "$plant_id"
            overall=1
        fi
    done
    echo
    "$PY" -c "import sys; sys.path.insert(0, '.'); from tests.planting import clause_table; print(clause_table())"
    exit $overall
fi

if [ "$MODE" = "--self-check" ]; then
    # THE HARNESS HAS TO NOTICE ITS OWN ABSENCE. Two ways a plant mechanism lies:
    #   (a) an id that names nothing runs green and is counted as proof;
    #   (b) a plant that does not plant leaves the test green and is counted as red-on-defect.
    failures=0

    log="$(mktemp)"
    PHARMAOS_PLANT_ID="not_a_plant" "$PY" -m pytest "$TARGET" -q -p no:cacheprovider -p "$PLUGIN" \
        ${TIMEOUT_ARG:+$TIMEOUT_ARG} >"$log" 2>&1
    rc=$?
    if [ "$rc" != "0" ] && grep -q "is not a plant in tests/planting.py" "$log"; then
        printf '  PASS  an unknown plant id is refused, not run\n'
    else
        printf '  FAIL  an unknown plant id ran anyway (exit %s)\n' "$rc"
        failures=$((failures + 1))
    fi

    log="$(mktemp)"
    PHARMAOS_PLANT_ID="noop" "$PY" -m pytest "$TARGET" -q -p no:cacheprovider -p "$PLUGIN" \
        ${TIMEOUT_ARG:+$TIMEOUT_ARG} >"$log" 2>&1
    rc=$?
    if [ "$rc" = "0" ]; then
        printf '  PASS  the control plant "noop" leaves the test green, as it must\n'
    else
        printf '  FAIL  the control plant "noop" turned the test red (exit %s): the harness would\n' "$rc"
        printf '        call a plant proved on the strength of a red the plant did not cause\n'
        failures=$((failures + 1))
    fi

    # A SELF-CHECK THAT CANNOT SEE ITS OWN GUARD BEING DELETED IS NOT A SELF-CHECK. The verifier deleted the
    # _refuse_if_a_gate_is_running() call from a copy of the plugin and --self-check still printed PASS 3/3,
    # identical to the real one: its three checks never exercised the refusal at all.
    #
    # So the refusal is now proved BOTH WAYS, and both halves are needed. The real plugin, run under CI with
    # a plant id, must refuse. A copy with the call removed, run identically, must NOT refuse. If the first
    # half is missing then deleting the guard leaves this check passing - which is exactly what happened -
    # and if the second half is missing then something other than the guard is doing the refusing.
    log="$(mktemp)"
    CI=1 PHARMAOS_PLANT_ID="noop" "$PY" -m pytest "$TARGET" -q -p no:cacheprovider -p "$PLUGIN" \
        ${TIMEOUT_ARG:+$TIMEOUT_ARG} >"$log" 2>&1
    rc=$?
    if [ "$rc" != "0" ] && grep -q "REFUSING TO PLANT: CI is set" "$log"; then
        printf '  PASS  the guard refuses a CI run, by its own sentence\n'
    else
        printf '  FAIL  the guard did not refuse a CI run (exit %s) - so the check below could pass with no\n' "$rc"
        printf '        guard at all, which is the defect this check exists for\n'
        failures=$((failures + 1))
    fi

    mutant="tests/_plant_plugin_mutant_$$.py"
    sed 's/^    _refuse_if_a_gate_is_running()$/    pass  # the refusal, removed/' \
        tests/plant_plugin.py >"$mutant"
    if grep -q '^    _refuse_if_a_gate_is_running()$' "$mutant"; then
        printf '  FAIL  the mutation did not remove the refusal from the copy, so this check proves nothing\n'
        failures=$((failures + 1))
    else
        log="$(mktemp)"
        CI=1 PHARMAOS_PLANT_ID="noop" "$PY" -m pytest "$TARGET" -q -p no:cacheprovider \
            -p "tests.$(basename "$mutant" .py)" ${TIMEOUT_ARG:+$TIMEOUT_ARG} >"$log" 2>&1
        rc=$?
        if [ "$rc" = "0" ]; then
            printf '  PASS  with the refusal removed the same run is no longer refused: the guard is what refuses\n'
        else
            printf '  FAIL  a copy with the refusal removed was still refused (exit %s), so this self-check\n' "$rc"
            printf '        cannot see its own guard disappear\n'
            tail -4 "$log" | sed 's/^/        /'
            failures=$((failures + 1))
        fi
    fi
    rm -f "$mutant"

    # And the harness's own judgement of a plant that did not plant must be FAIL. This is the
    # check that matters most: a green planted run must never be reported as a proof.
    log="$(mktemp)"
    PHARMAOS_PLANT_ID="noop" "$PY" -m pytest "$TARGET" -q -p no:cacheprovider -p "$PLUGIN" \
        ${TIMEOUT_ARG:+$TIMEOUT_ARG} >"$log" 2>&1
    rc=$?
    if judge_planted "$rc" "$log" "noop" >/dev/null 2>&1; then
        printf '  FAIL  the harness called a green planted run a proof\n'
        failures=$((failures + 1))
    else
        printf '  PASS  a plant that does not plant is judged NOT proved\n'
    fi

    echo
    if [ "$failures" = "0" ]; then
        echo "SELF-CHECK PASS: the harness refuses a missing plant, does not credit one that did not plant, and can see its own guard removed"
        exit 0
    fi
    echo "SELF-CHECK FAIL: $failures of 5 checks did not hold"
    exit 1
fi

PLANT_ID="$MODE"
failures=0

echo "  step 1/3  baseline: the test must pass on the tree as it is"
log1="$(run_plain)"; rc1=$?
verdict "baseline green" $([ "$rc1" = "0" ] && echo 0 || echo 1) "$log1"; v=$?
if [ "$v" = "2" ]; then exit 2; fi
[ "$rc1" = "0" ] || failures=$((failures + 1))

echo "  step 2/3  planted: $PLANT_ID - the test must go red, and the log must name the plant"
log2="$(run_planted "$PLANT_ID")"; rc2=$?
judge_planted "$rc2" "$log2" "$PLANT_ID" || failures=$((failures + 1))

echo "  step 3/3  restore: the same test must pass again, from the tree on disk"
log3="$(run_plain)"; rc3=$?
verdict "restored green (nothing was written, so this is the proof of that)" \
    $([ "$rc3" = "0" ] && echo 0 || echo 1) "$log3"; v=$?
if [ "$v" = "2" ]; then exit 2; fi
[ "$rc3" = "0" ] || failures=$((failures + 1))

echo
if [ "$failures" = "0" ]; then
    echo "PLANT PROVED: green, red under $PLANT_ID, green again"
    exit 0
fi
echo "PLANT NOT PROVED: $failures step(s) did not hold"
exit 1
