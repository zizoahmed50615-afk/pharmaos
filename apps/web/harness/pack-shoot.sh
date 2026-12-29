#!/usr/bin/env bash
# One batch of the evidence pack: start the stack from a given tree, capture one or more states,
# and append each frame's role to a roles file as it lands.
#
# A pack is shot from ONE tree, so the tree is a parameter and the sha is verified before anything
# starts: capturing from the wrong checkout is the failure this whole manifest exists to prevent.
#
# Usage:
#   harness/pack-shoot.sh --tree /tmp/pack --tag pack --out /downloads \
#     --roles /tmp/roles.json --role admin --states expiry,report --widths 390x844:phone --themes light
#
# --states are the inventory tabs, each captured with a probe that leaves the page on that tab
# (the harness screenshots whatever the probe ends on, so the probe and the frame are named
# together). Tokens: admin from the configured password, viewer from /tmp/vtok.txt if present.
set -uo pipefail
source /tmp/real-env.sh
TREE=""; TAG="pack"; OUT="/downloads"; ROLES="/tmp/roles.json"; ROLE="admin"
STATES="stock,expiry,report"; WIDTHS="390x844:phone"; THEMES="light"; EXPECT=""; API_SRC=""; API_LAUNCH=""
while [ $# -gt 0 ]; do
  case "$1" in
    --tree) TREE="$2"; shift 2;;
    --tag) TAG="$2"; shift 2;;
    --out) OUT="$2"; shift 2;;
    --roles) ROLES="$2"; shift 2;;
    --role) ROLE="$2"; shift 2;;
    --states) STATES="$2"; shift 2;;
    --widths) WIDTHS="$2"; shift 2;;
    --themes) THEMES="$2"; shift 2;;
    --expect-sha) EXPECT="$2"; shift 2;;
    --api-src) API_SRC="$2"; shift 2;;
    --api-launch) API_LAUNCH="$2"; shift 2;;
    *) echo "unknown arg $1"; exit 2;;
  esac
done
[ -n "$TREE" ] || { echo "pack-shoot: --tree is required"; exit 2; }
cd "$TREE" || { echo "pack-shoot: no tree at $TREE"; exit 2; }
SHA=$(git rev-parse --short HEAD)
if [ -n "$EXPECT" ] && [ "$SHA" != "$EXPECT" ]; then
  echo "pack-shoot: tree is $SHA, expected $EXPECT - refusing to capture from the wrong tree"
  exit 3
fi
echo "pack-shoot: tree $SHA ($(git rev-parse --abbrev-ref HEAD))"

# The API source the stack runs. Defaults to the tree's own; the sandbox passes a copy of it that
# trusts the rehearsal kid, because the dev licence on this machine is signed by a key the tree
# deliberately does not trust. That substitution is a fact the manifest states, not a secret.
API_SRC="${API_SRC:-$TREE/apps/api/src}"
export PYTHONPATH="$API_SRC"
echo "pack-shoot: api source $API_SRC"
export DATABASE_URL="postgresql://postgres:pharmaos@127.0.0.1:5433/pharmaos"
for port in 3100 8000; do for pid in $(ss -ltnp 2>/dev/null | grep ":$port " | grep -o "pid=[0-9]*" | cut -d= -f2 | sort -u); do kill -9 "$pid" 2>/dev/null; done; done; sleep 1
psql -h 127.0.0.1 -p 5433 -U postgres -d pharmaos -tAc 'select 1' >/dev/null 2>&1 || { echo "pack-shoot: postgres is not up"; exit 1; }
if [ -n "$API_LAUNCH" ]; then
  ( cd /tmp/rehearsal && $VENV/bin/python "$API_LAUNCH" >/tmp/pack-api.log 2>&1 & )
else
  ( cd /tmp/rehearsal && $VENV/bin/python -m uvicorn pharmaos_api.main:app --host 127.0.0.1 --port 8000 >/tmp/pack-api.log 2>&1 & )
fi
for i in $(seq 1 25); do curl -sf http://127.0.0.1:8000/api/v1/health >/dev/null 2>&1 && break; sleep 1; done
curl -sf http://127.0.0.1:8000/api/v1/health >/dev/null || { echo "pack-shoot: API failed under PHARMAOS_ENV=$PHARMAOS_ENV"; tail -6 /tmp/pack-api.log; exit 1; }
echo "api: ok (PHARMAOS_ENV=$PHARMAOS_ENV)"

if [ "$ROLE" = "viewer" ]; then
  TOKEN=$(cat /tmp/vtok.txt 2>/dev/null)
else
  TOKEN=$(curl -s -X POST http://127.0.0.1:8000/api/v1/auth/login -H 'Content-Type: application/json' \
    -d "{\"username\":\"admin\",\"password\":\"$PHARMAOS_ADMIN_PASSWORD\"}" | python3 -c "import json,sys;print(json.load(sys.stdin)['data']['access_token'])" 2>/dev/null)
fi
[ -n "$TOKEN" ] || { echo "pack-shoot: no token for role $ROLE"; exit 1; }
export REAL_ACCESS_TOKEN="$TOKEN"

cd "$TREE/apps/web" || exit 2
PHARMAOS_API_INTERNAL_URL=http://127.0.0.1:8000 ./node_modules/.bin/next start -p 3100 >/tmp/pack-web.log 2>&1 &
WEBPID=$!
for i in $(seq 1 30); do curl -sf http://127.0.0.1:3100/ >/dev/null 2>&1 && break; sleep 1; done
curl -sf http://127.0.0.1:3100/ >/dev/null || { echo "pack-shoot: web failed"; tail -6 /tmp/pack-web.log; exit 1; }

export REAL_COMMIT="$SHA" REAL_PORT=3100 REAL_SERVER_PID=$WEBPID REAL_LANG=ar-EG CHROME=/usr/bin/google-chrome
export LANG=ar_EG.UTF-8 LC_ALL=ar_EG.UTF-8
IFS=',' read -ra STATE_ARR <<< "$STATES"
for st in "${STATE_ARR[@]}"; do
  # The fold reads the tab from the URL (?tab=expiry), so the state is ADDRESSABLE and the capture
  # navigates to it rather than clicking a control and hoping the click landed. A probe click that
  # misses leaves a frame of the previous tab, which reads as a clean capture of the wrong screen.
  case "$st" in
    stock)  ROUTE="/inventory";;
    expiry) ROUTE="/inventory?tab=expiry";;
    report) ROUTE="/inventory?tab=report";;
    *) echo "pack-shoot: unknown state $st"; continue;;
  esac
  timeout 90 xvfb-run -a --server-args="-screen 0 1600x1200x24" node harness/real-route.mjs "$ROUTE" \
    --widths "$WIDTHS" --themes "$THEMES" --settle 2500 --out "$OUT" --tag "${TAG}-${ROLE}-${st}" > "/tmp/pack-shot-${ROLE}-${st}.log" 2>&1
  grep -o '"file":"[^"]*"' "/tmp/pack-shot-${ROLE}-${st}.log" | sed 's/.*\///; s/"$//' | while read -r f; do
    python3 - "$ROLES" "$f" "$ROLE" <<'PY2'
import json, os, sys
path, frame, role = sys.argv[1], sys.argv[2], sys.argv[3]
data = json.load(open(path)) if os.path.exists(path) else {}
data[frame] = role
json.dump(data, open(path, 'w'), ensure_ascii=False, indent=1, sort_keys=True)
PY2
  done
  echo "state $st: $(grep -c '"file"' "/tmp/pack-shot-${ROLE}-${st}.log") frame(s)"
done
echo "pack-shoot: done"
