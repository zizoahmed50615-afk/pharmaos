#!/usr/bin/env bash
# The six things a lane runs before it hands a patch over, each printing HOW MANY things it looked at.
#
# WHY THIS EXISTS. Three defects reached a hand-off tonight that a gate would have caught, and every
# one of them was caught later by a gate that already existed:
#   - an API error code (E-PLN-001) shipped with no sentence in either dictionary
#   - a cost-shaped field shipped unregistered, so a caller without the financial permission would
#     have received the number
#   - two test files were listed in the suite manifest and placed in no chunk, so they would have
#     been counted present and never executed
# The gates were not broken. They were not run. A checklist in a person's head is a population of
# one, so the list lives here and prints its own denominators.
#
# THE SIXTH IS THE ONE TONIGHT ADDED. 20261225000100 extended the shared financial guard and read a
# field the row might not have; every guarded table then raised instead of refusing with its own
# sentence. That passes every static gate. The distinguishing question is not "does it refuse" but
# "does it refuse with its own sentence", and only a database answers it.
#
# Usage:  tools/preflight/lane-handoff.sh
#         TEST_DATABASE_URL=postgresql://... tools/preflight/lane-handoff.sh   # runs the database half
#
# EXIT: 0 every check ran and passed; 1 a check failed; 78 a check could not run (reported as NOT RUN,
#       never as a pass - a check that cannot run here has not passed, it has abstained).
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PY="${PYTHON:-python3}"
failed=0
abstained=0

say() { printf '\n== %s\n' "$*"; }

say "1/6 i18n: every API error code has a sentence in both dictionaries"
if (cd "$ROOT/apps/web" && node scripts/check-i18n.mjs 2>&1 | tail -3); then
  :
else
  failed=$((failed + 1)); echo "FAIL: i18n"
fi

say "2/6 suite manifest: the chunks are a partition of the files, with no duplicate and no gap"
partition="$(
  "$PY" - "$ROOT/apps/api/tests/suite-manifest.json" <<'PY'
import json, sys
m = json.load(open(sys.argv[1], encoding="utf-8"))
files = m.get("files") or []
flat = [n for c in (m.get("chunks") or []) for n in c]
missing = sorted(set(files) - set(flat))
extra = sorted(set(flat) - set(files))
dupes = sorted({n for n in flat if flat.count(n) > 1})
print(f"{len(files)} file(s), {len(flat)} chunk entr(ies), {len(missing)} missing, "
      f"{len(extra)} extra, {len(dupes)} duplicate")
for n in missing[:5]:
    print(f"  missing from a chunk: {n}")
for n in extra[:5]:
    print(f"  in a chunk, not in files: {n}")
for n in dupes[:5]:
    print(f"  in two chunks: {n}")
sys.exit(0 if not (missing or extra or dupes) else 1)
PY
)" || failed=$((failed + 1))
echo "$partition"

say "3/6 ruff: no file is above its ratchet"
if (cd "$ROOT/apps/api" && "$PY" ../../tools/lint-rules/check_ruff.py --ratchet ../../tools/lint-rules/ruff.ratchet.json 2>&1 | tail -2); then
  :
else
  failed=$((failed + 1)); echo "FAIL: ruff ratchet"
fi

say "4/6 migrations: no new number collision, and every number parses"
(cd "$ROOT/apps/api" && "$PY" scripts/check-migration-ids.py 2>&1 | tail -2) || { failed=$((failed + 1)); echo "FAIL: migration ids"; }
(cd "$ROOT" && node tools/design-rules/check-migration-versions.mjs 2>&1 | tail -2) || { failed=$((failed + 1)); echo "FAIL: migration versions"; }

say "5/6 a new error code cannot arrive without a sentence (database)"
say "6/6 a guard refuses with its OWN SENTENCE rather than raising (database)"
if [ -z "${TEST_DATABASE_URL:-}" ]; then
  echo "NOT RUN: no TEST_DATABASE_URL. These two need a real database, and a check that cannot run"
  echo "         here has not passed. Stand one up (initdb + the migrations) and re-run with"
  echo "         TEST_DATABASE_URL set; tonight's guard regression is invisible without it."
  abstained=$((abstained + 2))
else
  (cd "$ROOT/apps/api" && "$PY" -m pytest -q \
      tests/test_error_fallbacks.py \
      tests/test_cost_surface_ratchet.py \
      tests/test_financial_immutability.py 2>&1 | tail -5) || { failed=$((failed + 1)); echo "FAIL: database checks"; }
fi

printf '\n== lane handoff: %d failed, %d not run\n' "$failed" "$abstained"
if [ "$failed" -gt 0 ]; then exit 1; fi
if [ "$abstained" -gt 0 ]; then exit 78; fi
exit 0
