#!/usr/bin/env bash
# Stand up the PostgreSQL this repository's tests expect, from a portable build, in about a minute.
#
# WHY THIS EXISTS. For a whole night, patches landed with "its tests ride to the runner" written in
# the commit message, because this box has the psql client and no server, and apt has no candidate.
# That was true and it was not the whole truth: nobody had tried the portable build the lanes use.
# Four commands later a 16.2 cluster was running and the tests that had been "riding to the runner"
# passed and failed locally within seconds - including a second defect in a test that had never been
# executed, which a runner round trip would have found at 2am instead of here.
#
# THE RULE THIS SERVES: no patch lands with its own tests unexecuted. If this script fails, the
# reason goes in the commit message in one line, and "I could not start a database" is not one.
#
# Usage:  tools/preflight/qa-cluster.sh start     # download if needed, initdb, start, create the db
#         tools/preflight/qa-cluster.sh migrate   # apply this tree's migrations through the repo path
#         tools/preflight/qa-cluster.sh env       # print the exports a pytest run needs
#         tools/preflight/qa-cluster.sh stop
#
# Version pinned deliberately, and to the PRODUCT'S OWN major: the product targets PostgreSQL 17, so a
# sandbox on 16.2 measures a database the pharmacy never gets and every verdict carries a question mark.
# 16.2 was chosen on 2026-12-24 because "the portable build offers" it - that was a guess from two 404s
# at 17.2 and 17.6. The Maven listing has every minor: 17.0.0 through 17.12.0, and 17.12.0 is what this
# now fetches. KNOWN GAP, named rather than hidden: the portable build ships the SERVER binaries only,
# so pg_dump and the other client tools still come from the host (14 here), and gate_environment says so
# in its own words - the backup tests cannot run against a 17 server until a 17 client exists here.
# A failure that only happens on 16.2 is a QUESTION about a 17 behaviour, not an
# answer, and it gets reported as one rather than skipped.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PG_VERSION="${PG_VERSION:-17.12.0}"
PG_HOME="${PG_HOME:-/tmp/pgsql}"
PG_DATA="${PG_DATA:-/tmp/pgdata}"
PG_PORT="${PG_PORT:-55432}"
PG_DB="${PG_DB:-pharmaos_qa_x}"
QA_DATA_DIR="${QA_DATA_DIR:-/tmp/qa-data}"
# The interpreter that can import the API (SQLAlchemy, asyncpg). Override when the app lives in a venv.
PY="${PYTHON:-python3}"
JAR="https://repo1.maven.org/maven2/io/zonky/test/postgres/embedded-postgres-binaries-linux-amd64/${PG_VERSION}/embedded-postgres-binaries-linux-amd64-${PG_VERSION}.jar"

export PATH="$PG_HOME/bin:$PATH"
export LD_LIBRARY_PATH="$PG_HOME/lib"

install_binaries() {
  if [ -x "$PG_HOME/bin/initdb" ]; then return 0; fi
  echo "qa-cluster: fetching PostgreSQL $PG_VERSION portable build"
  local tmp; tmp="$(mktemp -d)"
  # curl + python only: no unzip, no java, no apt.
  curl -sS --max-time 300 -o "$tmp/pg.jar" "$JAR" || return 1
  python3 -c "import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" "$tmp/pg.jar" "$tmp/x" || return 1
  mkdir -p "$PG_HOME"
  tar -xJf "$tmp/x/postgres-linux-x86_64.txz" -C "$PG_HOME" || return 1
  rm -rf "$tmp"
}

case "${1:-start}" in
  start)
    install_binaries || { echo "qa-cluster: could not fetch the portable build"; exit 1; }
    if [ ! -d "$PG_DATA" ]; then
      # THE CLUSTER'S OWN TEMPLATES DECIDE WHAT EVERY SCRATCH DATABASE IS. initdb with no locale
      # follows the shell's, and a sandbox whose shell is not UTF-8 gets SQL_ASCII templates - so
      # `create database ... template template0 encoding UTF8` still succeeds for the one database
      # this script names, while every database a TEST creates from template1 comes out SQL_ASCII and
      # dies on the first Arabic insert with "conversion between UTF8 and SQL_ASCII is not supported".
      # Measured 25 Dec 2026: the licensing suite could not start on a cluster this script had built.
      initdb -D "$PG_DATA" -U postgres --auth=trust --encoding=UTF8 --locale=C.UTF-8 >/dev/null || exit 1
    fi
    pg_ctl -D "$PG_DATA" -o "-p $PG_PORT -k /tmp" -l /tmp/pg.log start >/dev/null 2>&1
    for _ in $(seq 1 20); do psql -h /tmp -p "$PG_PORT" -U postgres -c 'select 1' >/dev/null 2>&1 && break; sleep 0.5; done
    # The suite's own guard refuses a database whose name lacks _qa_ and a port that is not the one
    # it was told about. ICU + C.UTF-8 is what the api gate asserts, so it is what this creates.
    psql -h /tmp -p "$PG_PORT" -U postgres -c "drop database if exists $PG_DB" >/dev/null 2>&1
    psql -h /tmp -p "$PG_PORT" -U postgres -c \
      "create database $PG_DB template template0 encoding 'UTF8' lc_collate 'C.UTF-8' lc_ctype 'C.UTF-8' locale_provider icu icu_locale 'ar-EG'" >/dev/null || exit 1
    mkdir -p "$QA_DATA_DIR"
    echo "qa-cluster: $PG_DB on localhost:$PG_PORT ($(psql -h /tmp -p "$PG_PORT" -U postgres -tAc 'select version()' | cut -d, -f1))"
    ;;
  migrate)
    # THE REPO'S OWN PATH, not psql: it provisions the app role and records the migration ledger the
    # conftest waits for. A cluster that is not the cluster pytest expects produces the same silence
    # as no cluster at all.
    ( cd "$ROOT/apps/api" && PYTHONPATH=src PHARMAOS_DATA_DIR="$QA_DATA_DIR" PHARMAOS_ENV=test \
        "$PY" scripts/gate-api-migrate.py "postgresql://postgres@localhost:$PG_PORT/$PG_DB" "$ROOT" )
    ;;
  env)
    echo "export TEST_DATABASE_URL=postgresql://postgres@localhost:$PG_PORT/$PG_DB"
    echo "export PHARMAOS_QA_PORT=$PG_PORT"
    echo "export PHARMAOS_DATA_DIR=$QA_DATA_DIR"
    echo "export PHARMAOS_ENV=test"
    echo "export PYTHONPATH=$ROOT/apps/api/src"
    echo "export PATH=$PG_HOME/bin:\$PATH LD_LIBRARY_PATH=$PG_HOME/lib"
    ;;
  stop)
    pg_ctl -D "$PG_DATA" stop >/dev/null 2>&1 && echo "qa-cluster: stopped" || echo "qa-cluster: was not running"
    ;;
  *) echo "usage: $0 {start|migrate|env|stop}"; exit 2 ;;
esac
