#!/usr/bin/env bash
# Rebuild a QA/test database from the migrations - and verify every step.
#
# WHY THIS EXISTS
# On 2026-12-12 a rebuild piped `dropdb` through `tail -1`. A leftover test process
# still held the database, the drop was refused, the error was swallowed, and the
# script went on to print "OK: all migrations applied" - against the database it had
# never touched. A failing test was then measured on a database believed fresh, and
# an hour went into chasing a code defect that did not exist.
#
# dropdb's exit status is not trusted here either: after dropping, this script asks
# pg_database whether the database is gone, and after migrating it asks
# _pharmaos_migrations how many migrations landed. A step that cannot tell whether it
# did anything is a step that reports success for nothing.
#
# Usage:  bash packages/db/scripts/rebuild-qa-db.sh [database] [port]
# Defaults: pharmaos_qa_full on 55444, matching the local QA harness.
# Requires: psql/createdb/dropdb on PATH and PGPASSWORD for the postgres superuser.
set -uo pipefail

DB=${1:-pharmaos_qa_full}
PORT=${2:-55444}
HOST=${PGHOST:-127.0.0.1}
USER=${PGUSER:-postgres}
REPO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)

die() { echo "FAIL: $*" >&2; exit 1; }

# The suite does not use the database this script defaults to: it uses the one in
# TEST_DATABASE_URL. On 2026-12-12 a rebuild refreshed pharmaos_qa_full while every
# test ran against pharmaos_qa_utf8, so a stale database produced two "product
# defects" that were nothing but an unrefreshed schema. Refuse to rebuild one
# database while the environment points at another.
if [ -n "${TEST_DATABASE_URL:-}" ]; then
  env_db=$(printf "%s" "$TEST_DATABASE_URL" | sed -e "s|.*/||" -e "s|[?].*||")
  if [ -n "$env_db" ] && [ "$env_db" != "$DB" ]; then
    die "TEST_DATABASE_URL names $env_db but this rebuild targets $DB - the suite would keep using $env_db. Re-run as: $0 $env_db"
  fi
fi
psql_admin() { psql -h "$HOST" -p "$PORT" -U "$USER" -d postgres -Atc "$1"; }

[ -f "$REPO_ROOT/packages/db/scripts/apply-migrations.sh" ] \
  || die "apply-migrations.sh not found under $REPO_ROOT"

# 1) No other session may hold the database, or the drop below is refused.
psql_admin "SELECT pg_terminate_backend(pid) FROM pg_stat_activity \
  WHERE datname='$DB' AND pid<>pg_backend_pid()" > /dev/null \
  || die "cannot terminate other sessions on $DB"

# 2) Drop, then prove it is gone.
dropdb -h "$HOST" -p "$PORT" -U "$USER" --if-exists "$DB" || die "dropdb $DB failed"
remaining=$(psql_admin "SELECT count(*) FROM pg_database WHERE datname='$DB'") \
  || die "cannot read pg_database"
[ "$remaining" = "0" ] || die "$DB still exists after dropdb - a session is holding it"

# 3) Create with the cluster's locale contract (C.UTF-8, template0).
createdb -h "$HOST" -p "$PORT" -U "$USER" -E UTF8 -T template0 \
  --lc-collate=C.UTF-8 --lc-ctype=C.UTF-8 "$DB" || die "createdb $DB failed"

# 4) Migrate, then prove the migrations landed rather than trusting the exit status.
DATABASE_URL="postgresql://$USER:${PGPASSWORD:-}@$HOST:$PORT/$DB" \
  bash "$REPO_ROOT/packages/db/scripts/apply-migrations.sh" \
  || die "apply-migrations failed"
applied=$(psql -h "$HOST" -p "$PORT" -U "$USER" -d "$DB" -Atc \
  "SELECT count(*) FROM _pharmaos_migrations") || die "cannot read _pharmaos_migrations"
[ "$applied" -ge 90 ] \
  || die "only $applied migrations recorded - the database is not complete"

echo "OK: $DB rebuilt from migrations ($applied applied)"
