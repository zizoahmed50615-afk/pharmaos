#!/usr/bin/env bash
# The gates that catch a landing which forgot its registration.
#
# WHY THIS EXISTS. On 2026-12-22 four separate landings each added something to the API and not to
# its mirror: eight error codes with no client entry, a response shape with no contract re-export, a
# permission name spelled out in a migration, and a seed that no longer matched the migrations. Every
# one of those gates existed and every one of them was red for hours, because they ran at sweep time
# instead of at landing time. The codes were the symptom; not running the gate on each landing was
# the cause.
#
# Run this before any landing that touches errors.py, a response model, a permission name, the RBAC
# seed or the harness contract. It is cheap: no database, no browser.
#
# Usage: tools/preflight/registrations.sh
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT/apps/api" || exit 1

export PYTHONPATH=src
PY=""
for candidate in /tmp/env312/bin/python "$ROOT/.venv/bin/python" python3; do
  if "$candidate" -c "import pharmaos_api" >/dev/null 2>&1; then PY="$candidate"; break; fi
done
if [ -z "$PY" ]; then
  echo "REFUSING: no Python that can import pharmaos_api. Activate the API venv first." >&2
  exit 78
fi

if [ -z "${TEST_DATABASE_URL:-}" ]; then
  echo "REFUSING: TEST_DATABASE_URL is not set. These gates open the QA database (the conftest" >&2
  echo "refuses to run without it), so point it at the isolated QA database first." >&2
  exit 78
fi
failed=0
for gate in \
  tests/test_error_code_registry_parity.py \
  tests/test_financial_redaction_single_source.py \
  tests/test_rbac.py \
  tests/test_harness_contract.py
do
  if "$PY" -m pytest "$gate" -q -p no:cacheprovider >/tmp/registration-gate.log 2>&1; then
    echo "ok    $gate"
  else
    echo "FAIL  $gate"
    tail -5 /tmp/registration-gate.log
    failed=1
  fi
done
exit "$failed"
