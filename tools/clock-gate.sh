#!/usr/bin/env bash
# Run the same tests twice - once as they are, once with the host a day behind the pharmacy - and fail
# if the two failure lists differ. A difference is a test whose result depends on the machine's zone
# rather than on the code, which is what made two runs of one commit report different failures on
# 22 Dec 2026.
#
# Usage: tools/clock-gate.sh [path ...]     (default: every file the host-clock ratchet still lists)
#
# Exit codes: 0 the two runs agree, 1 they differ, 2 the runs could not be made (no venv, no database).
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
API="$REPO_ROOT/apps/api"
PY="${PYTHON:-$REPO_ROOT/.venv/bin/python}"
[ -x "$PY" ] || PY="$(command -v python3)"
[ -n "${TEST_DATABASE_URL:-}" ] || { echo "REFUSING: TEST_DATABASE_URL is not set, so neither run can happen" >&2; exit 2; }

if [ "$#" -gt 0 ]; then
  targets=("$@")
else
  mapfile -t targets < <("$PY" - "$REPO_ROOT" <<'PY'
import json, pathlib, sys
root = pathlib.Path(sys.argv[1])
files = json.loads((root / "apps/api/tests/naive-today.ratchet.json").read_text())["files"]
for name in sorted(files):
    print(f"tests/{name.split('tests/', 1)[1]}")
PY
)
  # THE BACKLOG REACHED ZERO ON 26 DEC 2026, and a tool whose default target list IS the backlog then
  # refuses to run on the day the backlog is done - the day it matters most, because the conversion the
  # ratchet measured is now the only thing that could silently regress. So when the ratchet is empty the
  # default becomes the converted set: every test file that asks the pharmacy for its own day. It is the
  # slow default (138 files, two runs) and the argument form above is the fast path; what it must never
  # be is a default that cannot run once the work is finished.
  if [ "${#targets[@]}" -eq 0 ]; then
    echo "clock gate: the host-clock ratchet lists no files (backlog zero); checking every file that calls pharmacy_today"
    mapfile -t targets < <(grep -rl --include='*.py' 'pharmacy_today' "$API/tests" | sed "s|^$API/||" | sort)
  fi
fi
[ "${#targets[@]}" -gt 0 ] || { echo "REFUSING: no files to run" >&2; exit 2; }

work="$(mktemp -d)"
run() {  # run <logfile> [env assignments...]
  local log="$1"; shift
  ( cd "$API" && env "$@" "$PY" -m pytest "${rel[@]}" -q -ra ) >"$log" 2>&1
  local rc=$?
  # A pytest that could not collect or was interrupted is not a run: an unreadable list must not read
  # as "no failures", which is the same mistake as an empty population reading as a pass.
  if [ "$rc" -ge 2 ]; then
    echo "REFUSING a verdict: pytest exited $rc (collection error or interruption); its output:" >&2
    tail -20 "$log" >&2
    return 2
  fi
  grep -E '^FAILED ' "$log" | awk '{print $2}' | sort -u > "$log.ids"
  return 0
}

# targets are given relative to the repository; pytest runs from apps/api
rel=()
for t in "${targets[@]}"; do rel+=("${t#apps/api/}"); done

echo "== the tree as it is"
run "$work/baseline.log" || exit 2
echo "   $(wc -l < "$work/baseline.log.ids") failing"

echo "== the same tree, host a day behind the pharmacy"
run "$work/faked.log" PHARMAOS_FAKE_HOST_DAY_BEHIND=1 || exit 2
echo "   $(wc -l < "$work/faked.log.ids") failing"

"$PY" "$REPO_ROOT/tools/compare-failure-lists.py" "$work/baseline.log.ids" "$work/faked.log.ids"
status=$?
echo "logs: $work"
exit "$status"
