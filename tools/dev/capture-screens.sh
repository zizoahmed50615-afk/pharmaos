#!/usr/bin/env bash
# Capture real screenshots (and the rendered text) from a running device.
#
# What it does, in one process: activate the licence, start the API, log in, start
# the web build, start headless Chrome, drive it through the pages, write PNG+TXT
# per page. It all has to happen in one call because the child processes are tied
# to the shell that started them.
#
# Usage:
#   PHARMAOS_REHEARSAL_DIR=~/pharmaos-device \
#   PHARMAOS_LICENSE_FILE=~/licenses/rehearsal.license \
#   bash tools/dev/capture-screens.sh /tmp/shots [url name]...
#
# Defaults capture the three screens a release note needs: the shell, the till,
# and roles.
#
# Why the session comes from the login BODY and not from a cookie jar:
# the session cookies are httpOnly, so `curl -c jar` writes them behind a
# "#HttpOnly_" line prefix. A jar parser that skips comment lines silently keeps
# nothing but the CSRF cookie, every page redirects to /login, and you get a set
# of identical login screenshots that look like a broken app. That happened here
# on 2026-12-12: four "screenshots" of the dashboard, till, roles and login were
# one 19KB file copied four times.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT="${1:-/tmp/pharmaos-shots}"; shift || true
: "${PHARMAOS_REHEARSAL_DIR:?set PHARMAOS_REHEARSAL_DIR to the directory holding .pharmaos-devkeys}"
: "${PHARMAOS_LICENSE_FILE:?set PHARMAOS_LICENSE_FILE to a licence file issued for this device}"
API_PORT="${API_PORT:-8000}"
WEB_PORT="${WEB_PORT:-3000}"
ADMIN_USER="${PHARMAOS_ADMIN_USER:-admin}"
# The interpreter that has the API's dependencies (uvicorn, sqlalchemy). Pass the
# device venv explicitly; a bare `python` is a different interpreter on most machines.
PYTHON="${PHARMAOS_PYTHON:-python3}"
ADMIN_PASS="${PHARMAOS_ADMIN_PASSWORD:?set PHARMAOS_ADMIN_PASSWORD}"

mkdir -p "$OUT"

# Free the ports first: a stale server serves a stale build and the capture
# silently documents code that is no longer in the tree.
for p in "$API_PORT" "$WEB_PORT" 9222; do
  PIDS=$(ss -ltnp 2>/dev/null | grep ":$p " | grep -o 'pid=[0-9]*' | cut -d= -f2 | sort -u || true)
  [ -n "${PIDS:-}" ] && kill $PIDS 2>/dev/null || true
done
sleep 2

cd "$PHARMAOS_REHEARSAL_DIR"
export PHARMAOS_DATA_DIR="$PHARMAOS_REHEARSAL_DIR/data" PHARMAOS_ENV=development
export PYTHONPATH="$REPO_ROOT/apps/api/src"
nohup "$PYTHON" -m uvicorn pharmaos_api.main:app --host 127.0.0.1 --port "$API_PORT" > /tmp/pharmaos-api.log 2>&1 &
for _ in $(seq 1 30); do curl -sf "http://127.0.0.1:$API_PORT/api/v1/health" >/dev/null && break; sleep 1; done

echo "activate: $(curl -s -X POST "http://127.0.0.1:$API_PORT/api/v1/license/activate" \
  -H 'Content-Type: application/octet-stream' --data-binary @"$PHARMAOS_LICENSE_FILE" | head -c 90)"
echo "status:   $(curl -s "http://127.0.0.1:$API_PORT/api/v1/license/status" | head -c 120)"

curl -s -o /tmp/pharmaos-login.json -w 'login: %{http_code}\n' -X POST \
  "http://127.0.0.1:$API_PORT/api/v1/auth/login" -H 'Content-Type: application/json' \
  -d "{\"username\":\"$ADMIN_USER\",\"password\":\"$ADMIN_PASS\"}"
COOKIE=$(python - <<'PYJSON'
import json
d = json.load(open('/tmp/pharmaos-login.json'))['data']
print(f"pharmaos_access={d['access_token']}; pharmaos_refresh={d['refresh_token']}")
PYJSON
)

cd "$REPO_ROOT/apps/web"
PHARMAOS_API_INTERNAL_URL="http://127.0.0.1:$API_PORT" nohup npx next start -p "$WEB_PORT" > /tmp/pharmaos-web.log 2>&1 &
for _ in $(seq 1 40); do curl -sf "http://127.0.0.1:$WEB_PORT/" >/dev/null && break; sleep 1; done

rm -rf /tmp/pharmaos-chrome-profile
nohup google-chrome --headless=new --no-sandbox --disable-gpu --remote-debugging-port=9222 \
  --user-data-dir=/tmp/pharmaos-chrome-profile --window-size=1280,800 about:blank > /tmp/pharmaos-chrome.log 2>&1 &
for _ in $(seq 1 20); do curl -sf http://127.0.0.1:9222/json/version >/dev/null && break; sleep 1; done

if [ "$#" -gt 0 ]; then
  PAIRS=("$@")
else
  PAIRS=("http://127.0.0.1:$WEB_PORT/" dashboard "http://127.0.0.1:$WEB_PORT/pos" pos "http://127.0.0.1:$WEB_PORT/roles" roles)
fi
node "$REPO_ROOT/tools/dev/cdp-shot.mjs" "$COOKIE" "$OUT" "${PAIRS[@]}"
ls -la "$OUT"
