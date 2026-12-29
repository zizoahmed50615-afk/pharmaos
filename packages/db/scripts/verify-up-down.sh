#!/usr/bin/env bash
# Migration reversibility check (CI gate — CLAUDE.md: "Database migrations تعمل وتُعكس up/down").
#
# Procedure, against a DISPOSABLE database:
#   1. UP    : apply every migration in order.
#   2. DOWN  : apply every paired down-migration in strict REVERSE order.
#   3. CLEAN : assert no application objects remain (schema returns to baseline).
#   4. RE-UP : apply every migration again (proves downs leave a re-appliable state).
#
# Every up migration MUST have a paired down file:
#   supabase/migrations/<version>.sql  <->  packages/db/downs/<version>_down.sql
#
# Usage: DATABASE_URL=postgresql://... packages/db/scripts/verify-up-down.sh
set -euo pipefail

# Same UTF-8 pin as apply-migrations.sh — Windows psql can otherwise
# double-encode Arabic literals when redirected (P3-M8 finding).
export PGCLIENTENCODING=UTF8

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
MIGRATIONS_DIR="$REPO_ROOT/supabase/migrations"
DOWNS_DIR="$REPO_ROOT/packages/db/downs"
: "${DATABASE_URL:?DATABASE_URL is required}"

PSQL=(psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -q)

# Glob expansion is lexicographically sorted — matches Supabase CLI apply order.
shopt -s nullglob
ups=("$MIGRATIONS_DIR"/*.sql)
[[ ${#ups[@]} -gt 0 ]] || { echo "FAIL: no migrations found in $MIGRATIONS_DIR"; exit 1; }

echo "== pairing check =="
for up in "${ups[@]}"; do
  version="$(basename "$up" .sql)"
  down="$DOWNS_DIR/${version}_down.sql"
  [[ -f "$down" ]] || { echo "FAIL: missing down migration for $version"; exit 1; }
  echo "pair ok: $version"
done

echo "== UP =="
for up in "${ups[@]}"; do
  echo "up     : $(basename "$up")"
  "${PSQL[@]}" -1 -f "$up"
done

echo "== DOWN (reverse) =="
for ((i = ${#ups[@]} - 1; i >= 0; i--)); do
  version="$(basename "${ups[$i]}" .sql)"
  echo "down   : $version"
  "${PSQL[@]}" -1 -f "$DOWNS_DIR/${version}_down.sql"
done

echo "== CLEAN check =="
# Inserted verbatim from verify-up-down-clean-check.sh, supplied by the data-layer
# architect on 12 Dec 2026 and verified by it against a real PostgreSQL. Not edited
# here: the whole point is that the SQL is the architect's, not a paraphrase.
# Supplied by the data-layer architect, 12 Dec 2026.
# Reason: the old check counted tables in schema 'public' only, so any object
# left behind in a non-public schema (ref is the first one in this project)
# was invisible to it and the gate passed silently.

leftover="$("${PSQL[@]}" -tAc "
  SELECT COUNT(*) FROM pg_tables
  WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
    AND tablename <> '_pharmaos_migrations';")"
[[ "$leftover" == "0" ]] || { echo "FAIL: $leftover table(s) left after full down"; exit 1; }

extra_schemas="$("${PSQL[@]}" -tAc "
  SELECT COUNT(*) FROM pg_namespace
  WHERE nspname NOT IN ('public', 'pg_catalog', 'information_schema', 'pg_toast')
    AND nspname !~ '^pg_(temp|toast_temp)';")"
[[ "$extra_schemas" == "0" ]] || { echo "FAIL: $extra_schemas schema(s) left after full down"; exit 1; }

# Verified by the architect against a real PostgreSQL: a clean database gives
# 0 and 0; a leftover ref schema gives 1 table and 1 schema; a leftover public
# table still gives 1. So this closes the schema hole without changing what the
# old check already caught.

echo "== RE-UP =="
for up in "${ups[@]}"; do
  "${PSQL[@]}" -1 -f "$up"
done

# Record applied versions so a subsequent apply-migrations.sh run composes
# cleanly (skips re-application, applies seeds only).
"${PSQL[@]}" -c "CREATE TABLE IF NOT EXISTS _pharmaos_migrations (
  version     TEXT PRIMARY KEY,
  applied_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);"
for up in "${ups[@]}"; do
  version="$(basename "$up" .sql)"
  "${PSQL[@]}" -c "INSERT INTO _pharmaos_migrations(version) VALUES ('$version')
                   ON CONFLICT (version) DO NOTHING;"
done

echo "OK: up/down/re-up verified for ${#ups[@]} migration(s)."
