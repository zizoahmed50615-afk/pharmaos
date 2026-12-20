-- Prove that the dataset about to ship is covered by a pharmacist attestation.
--
-- Run against the pharmacy database before a release is recorded or installed:
--
--   psql "$DATABASE_URL" \
--       -v dataset_version=0.5.0-approved \
--       -v content_sha256="$(sha256sum installer/dist/ddi/ddi/approved-interactions.jsonl | cut -d' ' -f1)" \
--       -f tools/ddi_attestation_coverage.sql
--
-- The hash is the staged pair file's, i.e. the value prepare_ddi_runtime.py
-- records as approved_pairs_sha256. Staging rewrites that file to the
-- publishable rows, so the source artifact's hash is a different number.
--
-- Always returns exactly one row. verdict = 'COVERED' is the only pass;
-- 'REFUSED' means no attestation covers these exact bytes, and the dataset must
-- not ship as reviewed. The evidence columns are null when refused.

\pset footer off

WITH asked AS (
    SELECT :'dataset_version'::text AS dataset_version,
           :'content_sha256'::text  AS content_sha256
),
covered AS (
    SELECT a.id                AS attestation_id,
           a.dataset_id,
           a.dataset_version,
           a.scope_hash,
           u.username          AS reviewer_username,
           u.full_name         AS reviewer_name,
           a.reviewer_licence,
           a.reviewer_role_code,
           a.signed_at,
           d.version           AS dataset_record_version,
           d.release_status,
           d.content_hash
      FROM asked q
      JOIN ref.attestation a
        ON a.dataset_version = q.dataset_version
       AND a.scope_hash = q.content_sha256
      JOIN users u
        ON u.id = a.reviewer_user_id
       AND NOT u.is_deleted
      JOIN ref.dataset d
        ON d.attestation_id = a.id
       AND d.dataset_id = a.dataset_id
       AND d.version = a.dataset_version
       AND d.content_hash = q.content_sha256
     WHERE d.release_status = 'REVIEWED'
)
SELECT CASE WHEN c.attestation_id IS NULL THEN 'REFUSED' ELSE 'COVERED' END AS verdict,
       q.dataset_version AS asked_dataset_version,
       q.content_sha256  AS asked_content_sha256,
       c.attestation_id,
       c.dataset_id,
       c.reviewer_username,
       c.reviewer_name,
       c.reviewer_licence,
       c.reviewer_role_code,
       c.signed_at,
       c.release_status,
       c.content_hash    AS covered_content_hash
  FROM asked q
  LEFT JOIN covered c ON TRUE;
