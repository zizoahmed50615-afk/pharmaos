#!/usr/bin/env bash
# Roll the PDPL subject-rights migration back WITHOUT losing the evidence it produced.
#
# WHY THIS EXISTS. The inverse file (packages/db/downs/20261220000400_pdpl_subject_rights_down.sql)
# is a correct inverse of the SHAPE and a destructive inverse of the DATA: it drops
# `subject_erasure_events`, leaves every erased person as a customer with a blank name (which makes
# the migration refuse to run again), and regenerates every `subject_token`, so the reference a
# patient was given stops resolving. All three were measured on a populated database on
# 2026-12-20 (see the header of the down file).
#
# THE SAFE PATH IS STILL NOT THIS SCRIPT. Restore a backup taken before the erasure and re-apply
# the erasure, or fix forward. This script is for the case where a rollback is forced and the
# person doing it is under pressure at 2am: it makes the order one command instead of four steps
# remembered from a document.
#
# WHAT IT DOES, IN THIS ORDER, because the order is what keeps the evidence:
#   1. archives `subject_erasure_events` into `pdpl_erasure_events_archive` (inside the database,
#      so it survives the down file, which does not know the table exists) - the archive keeps the
#      OLD `subject_token`, which is the only remaining way to answer a patient who quotes one;
#   2. exports the subject-rights tables to a file with pg_dump (belt and braces, and it is the
#      file to attach to an incident);
#   3. runs the down file;
#   4. names the blank customer shells with a placeholder, so the migration can run again;
#   5. re-applies the migration;
#   6. prints what changed, including how many erasure events are in the archive and where the
#      export went.
#
# Usage:
#   DATABASE_URL=postgresql://... packages/db/scripts/pdpl-rollback.sh --yes
#   ... --yes --placeholder 'محذوف الهوية' --export-dir /var/backups/pharmaos
#
# Exit codes: 0 done; 2 refused (no --yes); 3 nothing to roll back; 1 a step failed (the script
# stops there and says which one).
set -euo pipefail

export PGCLIENTENCODING=UTF8

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
DOWN_FILE="$REPO_ROOT/packages/db/downs/20261220000400_pdpl_subject_rights_down.sql"
MIGRATION="$REPO_ROOT/supabase/migrations/20261220000400_pdpl_subject_rights.sql"
PLACEHOLDER='محذوف الهوية'
EXPORT_DIR="${EXPORT_DIR:-$PWD}"
CONFIRMED=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --yes) CONFIRMED=1; shift ;;
    --placeholder) PLACEHOLDER="${2:?--placeholder needs a value}"; shift 2 ;;
    --export-dir) EXPORT_DIR="${2:?--export-dir needs a value}"; shift 2 ;;
    -h|--help) sed -n '2,40p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

: "${DATABASE_URL:?DATABASE_URL is required}"
PSQL=(psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -q)

if [[ "$CONFIRMED" != "1" ]]; then
  cat >&2 <<'MSG'
Refusing to run without --yes. Read what a rollback costs when someone has been erased:

  1. the erasure events are dropped, so nothing records who was erased, when, by whom, on what
     request, what was scrubbed or on what legal basis;
  2. the erased person returns as a customer with a blank name, and the migration then refuses to
     run until an operator names a person they were asked to forget;
  3. every subject_token is regenerated, so the reference a patient was given resolves to nothing.

This script archives the events and exports them first, which is the least bad version of that.
The safe path is a restore from before the erasure, or fixing forward.
MSG
  exit 2
fi

exists() { "${PSQL[@]}" -tAc "$1" | tr -d '[:space:]'; }

if [[ "$(exists "SELECT count(*) FROM information_schema.tables WHERE table_name='data_subjects'")" == "0" ]]; then
  echo "Nothing to roll back: this database has no data_subjects (the migration is not applied)."
  exit 3
fi

ERASED_BEFORE="$(exists "SELECT count(*) FROM data_subjects WHERE status='anonymised'")"
EVENTS_BEFORE="$(exists "SELECT count(*) FROM subject_erasure_events")"
echo "step 0  database state: erased subjects=$ERASED_BEFORE, erasure events=$EVENTS_BEFORE"

# --- 1. archive the evidence inside the database -------------------------------------------------
"${PSQL[@]}" <<'SQL'
CREATE TABLE IF NOT EXISTS pdpl_erasure_events_archive (
    id                    UUID PRIMARY KEY,
    request_id            UUID NOT NULL,
    subject_id            UUID NOT NULL,
    subject_token         TEXT NOT NULL,
    performed_at          TIMESTAMPTZ NOT NULL,
    performed_by          UUID,
    identifiers_scrubbed  JSONB NOT NULL,
    retained              JSONB NOT NULL,
    legal_basis           TEXT,
    legal_question        TEXT,
    retention_until       DATE,
    archived_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
COMMENT ON TABLE pdpl_erasure_events_archive IS
  'Erasure events copied out of subject_erasure_events before the PDPL rollback dropped that table. '
  'No foreign keys on purpose: the subjects they pointed at are dropped and re-created by the rollback. '
  'The subject_token here is the OLD token, the one a patient may quote.';
INSERT INTO pdpl_erasure_events_archive (
    id, request_id, subject_id, subject_token, performed_at, performed_by,
    identifiers_scrubbed, retained, legal_basis, legal_question, retention_until
)
SELECT e.id, e.request_id, e.subject_id, e.subject_token, e.performed_at, e.performed_by,
       e.identifiers_scrubbed, e.retained, e.legal_basis, e.legal_question, e.retention_until
FROM subject_erasure_events e
ON CONFLICT (id) DO NOTHING;
SQL
ARCHIVED="$(exists "SELECT count(*) FROM pdpl_erasure_events_archive")"
echo "step 1  archived erasure events inside the database: $ARCHIVED row(s) in pdpl_erasure_events_archive"

# --- 2. export to a file -------------------------------------------------------------------------
mkdir -p "$EXPORT_DIR"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
EXPORT_FILE="$EXPORT_DIR/pdpl-erasure-$STAMP.sql"
pg_dump "$DATABASE_URL" --data-only --no-owner --no-privileges \
  -t subject_erasure_events -t subject_erasure_requests -t subject_consents \
  -t privacy_notices -t subject_access_exports -t privacy_retention_runs \
  -t pdpl_erasure_events_archive > "$EXPORT_FILE"
if [[ ! -s "$EXPORT_FILE" ]]; then
  echo "step 2 FAILED: the export file is empty ($EXPORT_FILE). Nothing has been rolled back." >&2
  exit 1
fi
echo "step 2  exported to $EXPORT_FILE ($(wc -c < "$EXPORT_FILE") bytes)"

# --- 3. the rollback itself ----------------------------------------------------------------------
"${PSQL[@]}" -1 -f "$DOWN_FILE"
echo "step 3  down file applied: data_subjects is gone, customers.name is back"

# --- 4. name the blank shells so the migration can run again -------------------------------------
BLANKS="$(exists "SELECT count(*) FROM customers WHERE btrim(coalesce(name, '')) = ''")"
if [[ "$BLANKS" != "0" ]]; then
  "${PSQL[@]}" -c "UPDATE customers SET name = \$\$${PLACEHOLDER}\$\$ WHERE btrim(coalesce(name, '')) = ''"
fi
echo "step 4  named $BLANKS blank customer row(s) with the placeholder [$PLACEHOLDER]"

# --- 5. re-apply the migration -------------------------------------------------------------------
"${PSQL[@]}" -1 -f "$MIGRATION"
SUBJECTS="$(exists "SELECT count(*) FROM data_subjects")"
UNNAMED="$(exists "SELECT count(*) FROM data_subjects WHERE full_name = \$\$${PLACEHOLDER}\$\$")"
echo "step 5  migration re-applied: $SUBJECTS subject(s), $UNNAMED of them the placeholder"

# --- 6. what the operator has now -----------------------------------------------------------------
cat <<MSG
step 6  done. What changed, and what to tell support:
  - erasure events: $EVENTS_BEFORE before, $ARCHIVED archived in pdpl_erasure_events_archive.
    The archive keeps the OLD subject_token: it is the only way to answer a patient who quotes one.
  - identifiers: the placeholder rows carry NO identifier. The identity cannot come back through this.
  - export: $EXPORT_FILE - keep it with the incident, not on the till's disk.
  - the patients whose tokens were quoted must be told, by hand, that their reference has changed.
MSG
