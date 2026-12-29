#!/usr/bin/env bash
# A served-route shoot, in one command: migrate, serve, activate, seed through the API,
# capture, tear down.
#
# WHY THIS FILE EXISTS. Every visual proof this programme produced before it was a harness
# frame: production components, fixture data, no API, no database, no `next start`. That
# proves the render, not the served product - and the differences a harness hides (routing,
# session and auth, server rendering, a numeral read from real data rather than a literal)
# are the ones a pharmacy meets first. A frame from here cannot hide them, because there is
# nothing between the browser and the built app but the app.
#
# The capture instrument is `apps/web/harness/real-route.mjs`; this script is the rig that
# puts something real behind it. The licence half is documented in docs/dev/stores-rig.md
# and is the part that blocks everybody, so it is a precondition here rather than a step
# that half-works: without a licence the API answers E-LIC-001 at login and every frame
# after that is a lie.
#
# PRECONDITIONS (each one cost somebody an hour):
#   * a licence file for THIS device's HWID, issued per docs/dev/stores-rig.md section 1
#     and passed as LICENCE_FILE=/path/device.license;
#   * PHARMAOS_CHAIN_WRITER_URL set to the ASYNC DSN (postgresql+asyncpg://), because the
#     chain writer builds an async engine and refuses a sync driver - activation then answers
#     a bare E-SYS-001. Measured: plain postgresql:// is what the licence doc shows and what
#     fails here, since asyncpg is only loaded through the +asyncpg dialect;
#   * PostgreSQL running on PG_PORT, and the repo's migrations applyable to a scratch db;
#   * a built web app (`pnpm build` in apps/web) - this script does not build, because a
#     build is minutes and a shoot is seconds, and a script that silently rebuilds makes a
#     stale-build frame look fresh.
#
# USAGE
#   tools/rig/served-route-shoot.sh --route /catalog --tag catalog-stock --sha "$(git rev-parse --short HEAD)"
#   ... with LICENCE_FILE, and optionally DB_NAME, PG_PORT, API_PORT, WEB_PORT, OUT_DIR.
#
# EXIT CODES: 0 every frame captured and read back; 1 a step failed (the step says which);
# 78 the licence precondition is missing, which is "not run", not "failed".
set -uo pipefail

ROUTE="/catalog"
TAG="shoot"
SHA="$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
WIDTHS="1440x1000:desktop,390x844:phone"
THEMES="light,dark"

while [ $# -gt 0 ]; do
  case "$1" in
    --route) ROUTE="$2"; shift 2 ;;
    --tag) TAG="$2"; shift 2 ;;
    --sha) SHA="$2"; shift 2 ;;
    --widths) WIDTHS="$2"; shift 2 ;;
    --themes) THEMES="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 1 ;;
  esac
done

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DB_NAME="${DB_NAME:-pharmaos_shoot}"
PG_PORT="${PG_PORT:-55445}"
API_PORT="${API_PORT:-8000}"
WEB_PORT="${WEB_PORT:-3100}"
OUT_DIR="${OUT_DIR:-$REPO/evidence/served-route}"
DATA_DIR="${DATA_DIR:-/tmp/shootdata}"
DB_URL="postgresql://postgres@127.0.0.1:${PG_PORT}/${DB_NAME}"
ASYNC_DB_URL="postgresql+asyncpg://postgres@127.0.0.1:${PG_PORT}/${DB_NAME}"

if [ -z "${LICENCE_FILE:-}" ] || [ ! -f "${LICENCE_FILE:-/nonexistent}" ]; then
  echo "NOT RUN (exit 78): no LICENCE_FILE. Issue one for this device's HWID first -" >&2
  echo "  docs/dev/stores-rig.md section 1. Without it the API refuses login with E-LIC-001" >&2
  echo "  and every frame after that documents a screen nobody can reach." >&2
  exit 78
fi

API_PID=""
cleanup() {
  local code=$?
  if [ -n "$API_PID" ] && kill -0 "$API_PID" 2>/dev/null; then
    kill "$API_PID" 2>/dev/null || true
    # BOUNDED, because a bare `wait` hung the first end-to-end run after the frames were
    # written: the script had done its work and never returned, so a caller waiting on it
    # saw a shoot that never finished. Five seconds, then SIGKILL, then stop caring.
    for _ in $(seq 1 10); do
      kill -0 "$API_PID" 2>/dev/null || break
      sleep 0.5
    done
    kill -9 "$API_PID" 2>/dev/null || true
  fi
  # real-route.mjs kills its own `next start`; a listener left on the port is what makes the
  # next shoot capture the previous build, so it is checked rather than assumed.
  if command -v fuser >/dev/null 2>&1; then fuser -k "${WEB_PORT}/tcp" >/dev/null 2>&1 || true; fi
  exit $code
}
trap cleanup EXIT INT TERM

step() { printf '\n== %s\n' "$1"; }

step "1/7 database: $DB_NAME on port $PG_PORT"
psql "postgresql://postgres@127.0.0.1:${PG_PORT}/postgres" -q -c "DROP DATABASE IF EXISTS ${DB_NAME}" || exit 1
psql "postgresql://postgres@127.0.0.1:${PG_PORT}/postgres" -q -c "CREATE DATABASE ${DB_NAME}" || exit 1
"${PYTHON:-python3}" "$REPO/tools/apply-migrations.py" --database-url "$DB_URL" --repo-root "$REPO" >/tmp/shoot-migrate.log 2>&1 || {
  echo "migrations failed; see /tmp/shoot-migrate.log" >&2; exit 1; }
tail -1 /tmp/shoot-migrate.log

step "2/7 API: dev_server.py on :$API_PORT (development trust, this process only)"
mkdir -p "$DATA_DIR"
(
  cd "$REPO/apps/api" || exit 1
  PYTHONPATH=src \
  DATABASE_URL="$ASYNC_DB_URL" \
  PHARMAOS_CHAIN_WRITER_URL="$ASYNC_DB_URL" \
  PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY=1 \
  PHARMAOS_DATA_DIR="$DATA_DIR" \
  "${PYTHON:-python3}" scripts/dev_server.py --port "$API_PORT"
) >/tmp/shoot-api.log 2>&1 &
API_PID=$!
for _ in $(seq 1 40); do
  if curl -fsS "http://127.0.0.1:${API_PORT}/api/v1/health" >/dev/null 2>&1; then break; fi
  sleep 0.5
done
curl -fsS "http://127.0.0.1:${API_PORT}/api/v1/health" >/dev/null || {
  echo "API did not answer on :$API_PORT; see /tmp/shoot-api.log" >&2; exit 1; }

step "3/7 licence: activate, then assert the state the shoot needs"
curl -sS -X POST "http://127.0.0.1:${API_PORT}/api/v1/license/activate" \
  -H 'Content-Type: application/octet-stream' --data-binary "@${LICENCE_FILE}" \
  >/tmp/shoot-activate.json 2>&1
STATUS=$(curl -sS "http://127.0.0.1:${API_PORT}/api/v1/license/status" | "${PYTHON:-python3}" -c \
  'import json,sys; print(json.load(sys.stdin)["data"]["status"])' 2>/dev/null)
echo "licence status: ${STATUS:-unreadable}"
if [ "$STATUS" != "active" ] && [ "$STATUS" != "grace" ]; then
  echo "licence is not active - E-LIC-001 is what the next step would hit. See /tmp/shoot-activate.json" >&2
  exit 1
fi

step "4/7 seed: branch, owner and the three roles, through the product's own routes"
(
  cd "$REPO/apps/api" || exit 1
  DATABASE_URL="$ASYNC_DB_URL" PHARMAOS_ENV=development PYTHONPATH=src \
  PHARMAOS_DATA_DIR="$DATA_DIR" \
  "${PYTHON:-python3}" scripts/dev_seed_stores_rig.py
) >/tmp/shoot-seed.log 2>&1 || { echo "seed failed; see /tmp/shoot-seed.log" >&2; exit 1; }
tail -3 /tmp/shoot-seed.log
echo "tokens: /tmp/rig-tokens.json"

step "5/7 the two products this shoot is about, created through POST /api/v1/medications"
# One product is created and never received; the other is received and then written off to
# zero. They must be two different facts on the screen, so the script asserts they are two
# different facts on the wire first: a frame that shows two zeroes proves nothing.
"${PYTHON:-python3}" "$REPO/tools/rig/seed_two_stock_facts.py" \
  --api "http://127.0.0.1:${API_PORT}" --tokens /tmp/rig-tokens.json || exit 1

step "5b/7 the dispense-review facts, when this shoot is about that screen"
# THE REVIEW QUEUE'S FRAME NEEDS TWO DIFFERENT FAILURES, not one: an unscanned dispense and a
# return that could not reverse its dispense. The seeder asserts both are on the wire before the
# capture runs, so a frame of a half-seeded queue is a picture of a bug rather than evidence.
if [ "${SEED_DISPENSE_REVIEW:-0}" = "1" ]; then
  "${PYTHON:-python3}" "$REPO/tools/rig/seed_dispense_review_facts.py" \
    --api "http://127.0.0.1:${API_PORT}" --tokens /tmp/rig-tokens.json || exit 1
else
  echo "skipped (set SEED_DISPENSE_REVIEW=1 for the compliance review frame)"
fi

step "6/7 capture: real-route.mjs against next start on :$WEB_PORT"
mkdir -p "$OUT_DIR"
(
  cd "$REPO/apps/web" || exit 1
  # The tokens the seeder wrote are the browser's session; real-route.mjs reads them from
  # the environment so no cookie is ever typed on a command line.
  eval "$("${PYTHON:-python3}" "$REPO/tools/rig/tokens_to_env.py" --tokens /tmp/rig-tokens.json)"
  PHARMAOS_API_INTERNAL_URL="http://127.0.0.1:${API_PORT}" REAL_PORT="$WEB_PORT" REAL_COMMIT="$SHA" \
  node harness/real-route.mjs "$ROUTE" --widths "$WIDTHS" --themes "$THEMES" \
    --out "$OUT_DIR" --tag "${TAG}-${SHA}"
) 2>&1 | tee /tmp/shoot-capture.log
grep -c '"path"' /tmp/shoot-capture.log >/dev/null || {
  echo "no frame line in the capture log - nothing was captured" >&2; exit 1; }

step "7/7 frames written"
"${PYTHON:-python3}" - <<'PY'
import json
for line in open('/tmp/shoot-capture.log', encoding='utf-8'):
    line = line.strip()
    if line.startswith('{') and '"path"' in line:
        frame = json.loads(line)
        print(f"  {frame.get('path')}  sha256={str(frame.get('sha256'))[:12]}  height={frame.get('height')}")
PY
echo
echo "Read the pixels before citing any of these. A frame that does not prove its row is not a capture."
