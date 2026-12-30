#!/usr/bin/env bash
# SHOOT THE OPENING-BALANCES FRAMES FROM A REAL BUILD AND A REAL DATABASE, IN PHASES THAT RESUME.
#
# WHY THIS IS A SCRIPT AND NOT A SEQUENCE IN A RUN. The round-3 frames were shot by hand in one shell,
# and when that shell ended the procedure died with it: the next round rebuilt the rig from memory and
# paid the same hours again. A procedure that lives in a run is a procedure that dies with it. This one
# is resumable: each phase checks what is already true and does only what is missing, so a run that ends
# half-way costs one phase and not the whole shoot.
#
# WHAT "REAL" MEANS HERE, and why fixtures are not used: a harness frame mounts the page with fixture
# data and a shimmed router, so it can show a page the build does not serve. These frames come from
# `next start` on a production build against the QA database, through harness/real-route.mjs, which
# documents its own provenance (commit, port, server pid, sha256) on every frame it writes.
#
# THE SIX FRAMES the round asks for, at 1440x1000 and 390x844:
#   resting-waiting   /inventory/opening, the capital card in its waiting state (nothing signed)
#   counted           /inventory/opening, all four sides approved, capital computable
#   reverse-confirm   /inventory/opening, the confirmation on «عكس الرصيد» open
#   error             /inventory/opening, a real refusal on screen
#   dark              /inventory/opening, the resting state in the dark theme
#   (each state is shot at both widths, so six states x two widths is the file count that matters)
#
# USAGE
#   tools/preflight/shoot-opening.sh --phase cluster|build|api|seed|shoot|all [--out DIR]
#
# WHAT IT CANNOT DO, named rather than skipped: it does not activate the device. Measured 31 Dec 2026:
# with the rehearsal key trusted the API boots and answers, but every route returns 403 - the licence
# gate, E-LIC-001 - until the device is issued and activated (docs/dev/stores-rig.md). A frame shot
# before that is a frame of a 403, which is why `seed` and `shoot` refuse rather than substitute one.
set -uo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
WEB="$ROOT/apps/web"
API="$ROOT/apps/api"
PY="$API/.venv/bin/python"
OUT="/downloads/opening-round4"
PHASE="all"
while [ $# -gt 0 ]; do
  case "$1" in
    --phase) PHASE="$2"; shift 2 ;;
    --out) OUT="$2"; shift 2 ;;
    *) echo "shoot-opening: unknown argument $1" >&2; exit 2 ;;
  esac
done
mkdir -p "$OUT"

say() { printf '\n== %s\n' "$1"; }
API_URL="${PHARMAOS_API_URL:-http://127.0.0.1:8000}"

# A SERVER THAT OWNS PORT 3100 KEEPS SERVING ITS OWN BUILD, and `npm run build` replaces the chunk
# files it is still serving. Measured 31 Dec 2026: two next-server processes left over from earlier
# shots made every frame taken after a rebuild land on «جارٍ التحميل…» in one box and on the error
# boundary in another, with tsc clean and a clean rebuild changing nothing - because the rebuild
# replaced the files under the stale server. Killing them made the same build shoot clean. A frame
# shot against a stale server is not evidence of the tree, so the shoot kills them first. The pattern
# is bracketed (`next-serve[r]`) so it cannot match the shell that is running this script.
kill_stale_next() {
  local pids
  pids=$(pgrep -f 'next-serve[r]' 2>/dev/null || true)
  if [ -n "$pids" ]; then
    echo "   stale next-server process(es): $(echo "$pids" | tr '\n' ' ') - killing them"
    # shellcheck disable=SC2086
    kill $pids 2>/dev/null || true
    sleep 2
  fi
  if (ss -ltn 2>/dev/null || netstat -ltn 2>/dev/null) | grep -q ':3100 '; then
    echo "   port 3100 is still bound after the kill: a frame taken now would describe a build that" >&2
    echo "   may not be the one on disk. Stop and find the process holding it." >&2
    return 1
  fi
}

phase_cluster() {
  say "cluster: the QA database, up and migrated"
  tools/preflight/qa-cluster.sh start || return 1
  PATH="$PY:$(dirname "$PY"):/tmp/pgsql/bin:$PATH" LD_LIBRARY_PATH=/tmp/pgsql/lib \
    tools/preflight/qa-cluster.sh migrate || return 1
}

phase_build() {
  say "build: the production bundle the frames come from"
  kill_stale_next || return 1
  if [ -f "$WEB/.next/BUILD_ID" ] && [ -z "$(find "$WEB/src" -newer "$WEB/.next/BUILD_ID" -name '*.ts*' -print -quit)" ]; then
    echo "   the bundle is newer than src/ - reusing it ($(cat "$WEB/.next/BUILD_ID"))"
    return 0
  fi
  ( cd "$WEB" && npm run build ) || return 1
}

phase_api() {
  say "api: the product's own dev entrypoint on $API_URL, against the QA database"
  if curl -fsS "$API_URL/health" > /dev/null 2>&1; then
    echo "   something already answers on $API_URL - not touching it"
    return 0
  fi
  # THE DEV ENTRYPOINT, NOT uvicorn: the CLI and the API refuse DATABASE_URL on what they call a
  # production device, and scripts/dev_server.py is the only entry that trusts the development keys.
  # TWO THINGS THAT COST A MINUTE EACH TO LEARN, both measured 31 Dec 2026:
  #  * the DSN is `postgresql://`, NOT `postgresql+asyncpg://` - the dev entrypoint hands it straight to
  #    asyncpg, which refuses the SQLAlchemy driver suffix with "invalid DSN: scheme is expected to be
  #    either postgresql or postgres";
  #  * the dev entrypoint refuses to start at all without PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY=1:
  #    "refusing to trust the rehearsal key: set PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY=1 in the
  #    development process that needs the rehearsal device licensed".
  ( cd "$API" && PHARMAOS_ENV=development PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY=1 \
      DATABASE_URL="postgresql://postgres@localhost:55432/pharmaos_qa_x" \
      PYTHONPATH=src nohup "$PY" scripts/dev_server.py > /tmp/shoot-api.log 2>&1 & echo $! > /tmp/shoot-api.pid )
  for _ in $(seq 1 30); do
    sleep 1
    if curl -fsS "$API_URL/health" > /dev/null 2>&1; then
      echo "   api answered after ${_}s (pid $(cat /tmp/shoot-api.pid 2>/dev/null))"
      return 0
    fi
  done
  echo "   FAIL the api did not answer on $API_URL in 30s; last log lines:" >&2
  tail -20 /tmp/shoot-api.log >&2
  return 1
}

phase_seed() {
  say "seed: a branch, an owner, and the opening sides in the states the frames need"
  # The rig is the tree's own seed path (apps/api/scripts/dev_seed_stores_rig.py). It refuses without a
  # licensed device, and that refusal is reported rather than worked around.
  ( cd "$API" && PHARMAOS_ENV=development \
      DATABASE_URL="postgresql+asyncpg://postgres@localhost:55432/pharmaos_qa_x" \
      PYTHONPATH=src "$PY" scripts/dev_seed_stores_rig.py ) || {
    echo "   FAIL the seed rig refused; if this is E-LIC-001 the device is not activated (docs/dev/stores-rig.md)" >&2
    return 1
  }
  # THE OPENING SIDES ARE THE PART THIS ROUND ADDS, and they are seeded through the product's own API
  # rather than with INSERTs, so the states the frames show are states the service can produce.
  ( cd "$API" && PHARMAOS_ENV=development \
      DATABASE_URL="postgresql+asyncpg://postgres@localhost:55432/pharmaos_qa_x" \
      PYTHONPATH=src "$PY" scripts/shoot_opening_states.py --api "$API_URL" --tokens /tmp/rig-tokens.json ) || return 1
}

shoot_one() { # shoot_one <tag> <extra real-route args...>
  local tag=$1; shift
  say "shoot: $tag"
  local token_file=/tmp/rig-tokens.json
  if [ ! -f "$token_file" ]; then
    echo "   FAIL no $token_file - the seed phase writes the session the frames are shot as" >&2
    return 1
  fi
  REAL_ACCESS_TOKEN=$(jq -r '.owner.access // .owner.access_token // empty' "$token_file") \
  REAL_REFRESH_TOKEN=$(jq -r '.owner.refresh // .owner.refresh_token // empty' "$token_file") \
  REAL_CSRF=$(jq -r '.owner.csrf // empty' "$token_file") \
    node "$WEB/harness/real-route.mjs" /inventory/opening \
      --widths 390x844:phone,1440x1000:desktop --themes light --out "$OUT" --tag "$tag" "$@" || return 1
}

phase_shoot() {
  kill_stale_next || return 1
  shoot_one resting-waiting || return 1
  shoot_one counted --themes light || return 1
  shoot_one reverse-confirm || return 1
  shoot_one error || return 1
  shoot_one dark --themes dark || return 1
}

case "$PHASE" in
  cluster) phase_cluster ;;
  build) phase_build ;;
  api) phase_api ;;
  seed) phase_seed ;;
  shoot) phase_shoot ;;
  all)
    phase_cluster || exit 1
    phase_build || exit 1
    phase_api || exit 1
    phase_seed || exit 1
    phase_shoot || exit 1
    say "done: frames in $OUT"
    ;;
  *) echo "shoot-opening: unknown phase $PHASE (cluster build api seed shoot all)" >&2; exit 2 ;;
esac
