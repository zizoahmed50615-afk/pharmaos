#!/usr/bin/env bash
# Bring up a rehearsal environment: a local cluster, the schema, and the API in one process.
#
# WHY THIS EXISTS
# On 2026-12-19 a lane lost its rehearsal environment four times in one day and shot nothing.
# The loss was described as "the vendor key was in the process environment and that is gone".
# It never was. The keys we hold are committed, in apps/api/devtools/dev_keys.py, and the API
# has an entrypoint that merges them into the process before the app imports. What was missing
# was a written-down way to start the thing: the only initdb in this repo was tools/test-local.ps1,
# which is Windows PowerShell, and the Linux cluster everyone was actually using was made by hand.
#
# So the environment was never lost. It was never written down. This is the writing down.
#
# WHAT IT DOES, in order, each step checked before the next:
#   1. initdb a cluster in $REHEARSAL_DATA_DIR (trust auth, UTF8, C.UTF-8) if it is not there
#   2. start it on $REHEARSAL_PG_PORT if it is not already running
#   3. create $REHEARSAL_DB if it does not exist
#   4. apply every pending migration, then the code-defined seeds
#   5. exec apps/api/scripts/dev_server.py with both locks set, so the process trusts the keys we hold
#
# THE TRAP THIS SCRIPT EXISTS TO REMOVE: the API's development fallback URL is hard-coded to
# localhost:5432 (apps/api/src/pharmaos_api/config.py), while every cluster in this repo listens
# on 55444. A process that inherits no DATABASE_URL therefore connects to nothing, or to a
# stranger's server on 5432. This script always exports DATABASE_URL pointing at the port it
# actually started.
#
# Usage:
#   tools/rehearsal-up.sh                  # cluster + schema + API on :8000, ready to use
#   tools/rehearsal-up.sh --db-only        # cluster + schema, no API (for pytest / psql work)
#   tools/rehearsal-up.sh --stop           # stop the cluster this script started
#
# Environment (all optional):
#   REHEARSAL_DATA_DIR   cluster directory        default /tmp/pharmaos-rehearsal/pgdata
#   REHEARSAL_PG_PORT    cluster port             default 55444
#   REHEARSAL_DB         database name            default pharmaos
#   REHEARSAL_API_PORT   API port                 default 8000
#   REHEARSAL_API_DATA_DIR  API data dir (keystore, licence state) default /tmp/pharmaos-rehearsal/data
#   PG_BIN               postgres bin directory   default: pg_config --bindir, else the newest
#                                                 /usr/lib/postgresql/*/bin
#   PYTHON               interpreter for the API  default python3 (must have apps/api deps)
#
# Nothing here regenerates a vendor key or writes a secret. The keys we hold are public halves
# committed to the repo; the private halves are outside it and are not needed to run.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA_DIR="${REHEARSAL_DATA_DIR:-/tmp/pharmaos-rehearsal/pgdata}"
PG_PORT="${REHEARSAL_PG_PORT:-55444}"
DB="${REHEARSAL_DB:-pharmaos}"
API_PORT="${REHEARSAL_API_PORT:-8000}"
API_DATA_DIR="${REHEARSAL_API_DATA_DIR:-/tmp/pharmaos-rehearsal/data}"
LOG_DIR="${REHEARSAL_LOG_DIR:-$(dirname "$DATA_DIR")/logs}"
PYTHON="${PYTHON:-python3}"

say() { printf '%s\n' "$*"; }
die() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }

find_pg_bin() {
  if [ -n "${PG_BIN:-}" ]; then
    [ -x "$PG_BIN/initdb" ] || die "PG_BIN=$PG_BIN has no initdb"
    printf '%s\n' "$PG_BIN"; return
  fi
  if command -v pg_config >/dev/null 2>&1; then
    local b; b="$(pg_config --bindir 2>/dev/null || true)"
    if [ -n "$b" ] && [ -x "$b/initdb" ]; then printf '%s\n' "$b"; return; fi
  fi
  # The server binaries are usually not on PATH even when the client tools are. A box with only
  # postgresql-client installed has psql and createdb and no initdb at all.
  local candidate
  for candidate in $(ls -d /usr/lib/postgresql/*/bin 2>/dev/null | sort -Vr); do
    if [ -x "$candidate/initdb" ]; then printf '%s\n' "$candidate"; return; fi
  done
  die "no PostgreSQL server binaries (initdb, pg_ctl) found - the client tools alone are not enough.
  Install the server package (apt install postgresql-17), or unpack a server tarball and point
  PG_BIN at its bin directory: PG_BIN=/path/to/pgsql/bin tools/rehearsal-up.sh"
}

PGBIN="$(find_pg_bin)"
INITDB="$PGBIN/initdb"
PG_CTL="$PGBIN/pg_ctl"
[ -x "$PG_CTL" ] || die "$PGBIN has initdb but no pg_ctl - an incomplete server install"
command -v psql >/dev/null 2>&1 || die "psql is not on PATH"

DATABASE_URL="postgresql://postgres@127.0.0.1:$PG_PORT/$DB"

cluster_running() { "$PG_CTL" -D "$DATA_DIR" status >/dev/null 2>&1; }

stop_cluster() {
  if cluster_running; then
    "$PG_CTL" -D "$DATA_DIR" -m fast -w -t 60 stop >/dev/null
    say "cluster stopped: $DATA_DIR"
  else
    say "cluster not running: $DATA_DIR"
  fi
}

case "${1:-}" in
  --stop) stop_cluster; exit 0 ;;
  --db-only) DB_ONLY=1 ;;
  "") DB_ONLY=0 ;;
  *) die "unknown argument: ${1}. Use --db-only or --stop." ;;
esac

mkdir -p "$LOG_DIR" "$(dirname "$DATA_DIR")"

# 1. The cluster. initdb once; every later run reuses it, which is the whole point - a rehearsal
#    device keeps its licence state and its data across restarts, and a fresh cluster per run
#    would throw away exactly the thing that took twenty minutes to build.
if [ ! -s "$DATA_DIR/PG_VERSION" ]; then
  say "initdb    : $DATA_DIR"
  "$INITDB" -D "$DATA_DIR" -U postgres -A trust --encoding=UTF8 --locale=C.UTF-8 \
    >"$LOG_DIR/initdb.log" 2>&1 \
    || die "initdb failed; its own words are in $LOG_DIR/initdb.log"
else
  say "cluster   : $DATA_DIR (already initialised)"
fi

# 2. Start. -k /tmp keeps the unix socket out of the data directory so a non-root user can always
#    connect locally; listen_addresses is pinned to loopback because this is a rehearsal box.
if cluster_running; then
  say "cluster   : already running on port $PG_PORT"
else
  say "start     : port $PG_PORT (log $LOG_DIR/postgres.log)"
  "$PG_CTL" -D "$DATA_DIR" -o "-p $PG_PORT -k /tmp -c listen_addresses=127.0.0.1" \
    -l "$LOG_DIR/postgres.log" -w -t 60 start >/dev/null \
    || die "pg_ctl start failed; see $LOG_DIR/postgres.log"
fi

psql_admin() { psql -h 127.0.0.1 -p "$PG_PORT" -U postgres -d postgres -Atc "$1"; }
psql_admin "SELECT 1" >/dev/null || die "cannot connect to the cluster on port $PG_PORT as postgres"

# 3. The database, with the cluster's locale contract (C.UTF-8, template0) so a rehearsal database
#    behaves like the one the migrations were tested against.
if [ "$(psql_admin "SELECT count(*) FROM pg_database WHERE datname='$DB'")" = "0" ]; then
  say "createdb  : $DB"
  createdb -h 127.0.0.1 -p "$PG_PORT" -U postgres -E UTF8 -T template0 \
    --lc-collate=C.UTF-8 --lc-ctype=C.UTF-8 "$DB" || die "createdb $DB failed"
else
  say "database  : $DB (already exists)"
fi

# 4. Schema. The runner tracks versions in _pharmaos_migrations and runs the code-defined seeds on
#    every pass, so this is safe to repeat and is the only step that must not be skipped silently.
#    It is invoked through bash because the file is committed mode 100644, not executable.
say "migrate   : $DATABASE_URL"
DATABASE_URL="$DATABASE_URL" bash "$REPO_ROOT/packages/db/scripts/apply-migrations.sh" \
  >"$LOG_DIR/migrate.log" 2>&1 \
  || die "migrations failed; see $LOG_DIR/migrate.log (last lines: $(tail -3 "$LOG_DIR/migrate.log" | tr '\n' ' '))"
applied="$(psql -h 127.0.0.1 -p "$PG_PORT" -U postgres -d "$DB" -Atc 'SELECT count(*) FROM _pharmaos_migrations')"
say "migrate   : $applied versions recorded in _pharmaos_migrations"

if [ "$DB_ONLY" = "1" ]; then
  say "ready     : DATABASE_URL=$DATABASE_URL"
  say "            TEST_DATABASE_URL=$DATABASE_URL"
  exit 0
fi

# 5. The API, in a process that trusts the keys we hold.
#
#    PHARMAOS_ENV=development is load-bearing twice over: config.py reads the environment name from
#    the process environment only and defaults to production, and a production process refuses to
#    trust a key we hold. PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY=1 is the second lock, so a development
#    process cannot inherit the key from a shell it never read.
#
#    dev_server.py merges the dev-only keys into the module's map BEFORE importing the app, which is
#    why the trust is a property of this process and not of a flag. scripts/dev_rehearsal.py is NOT
#    a server: it builds a ring, prints the kids and exits, and has been mistaken for one.
[ -f "$REPO_ROOT/apps/api/scripts/dev_server.py" ] \
  || die "$REPO_ROOT/apps/api/scripts/dev_server.py is missing - this tree predates the development entrypoint. Use --db-only here, or run from a tree that has it."
mkdir -p "$API_DATA_DIR"
say "api       : http://127.0.0.1:$API_PORT (data dir $API_DATA_DIR)"
cd "$REPO_ROOT/apps/api"
export PHARMAOS_ENV=development
export PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY=1
export PHARMAOS_DATA_DIR="$API_DATA_DIR"
export DATABASE_URL
exec "$PYTHON" scripts/dev_server.py --port "$API_PORT"
