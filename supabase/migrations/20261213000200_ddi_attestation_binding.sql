-- 20261213000200_ddi_attestation_binding.sql
-- A shipped reference row may only say "reviewed" when a named pharmacist signed
-- the exact content hash that ships.
--
-- What 20261212002300 left open, and this migration closes:
--
--   1. ref.attestation recorded the reviewer as free text (reviewer_name,
--      reviewer_role). Nothing tied the signer to users(id) or to roles.code, so
--      "pharmacist" was a word somebody typed into a VARCHAR.
--   2. ref.dataset only had to point at *some* attestation
--      (chk_ref_dataset_reviewed_needs_attestation checks attestation_id IS NOT
--      NULL). Nothing compared its content_hash with the attestation's
--      scope_hash, so a signature over one pair set could cover a different one.
--   3. ref.interaction — and every other row table — only had to point at *some*
--      attestation. Same gap one level down: a reviewed row could cite an
--      attestation taken over a completely different release.
--
-- The rule this migration enforces, in one sentence: a row that ships as
-- reviewed must resolve, through its attestation, to a REVIEWED dataset whose
-- content_hash equals the attestation's scope_hash, signed by an active user who
-- held the pharmacist (or super_admin) role at the moment of signing.
--
-- Deliberately NOT enforced: equality between the signer and any other row's
-- reviewer column (public.ddi_dataset_versions.pharmacist_reviewer_id, or any
-- future one). A signature is a fact about the attestation. A copy of the
-- signer's id on another row is a denormalisation, and requiring the two to
-- match makes the database refuse a valid signature whenever the copy is
-- written by a different path — which is exactly the bug the earlier design had.
--
-- No data is changed here. No existing row is re-written.

-- ─────────────────────────────────────────────────────────────────────────────
-- 1) The pharmacist role record
--
-- Roles arrive from packages/db/seeds/rbac_seed.sql, which a database built from
-- migrations alone never runs (CI applies migrations, then seeds; a scratch
-- harness may apply only migrations). The attestation rule below needs the role
-- to exist to mean anything.
--
-- Safety, in the order it matters:
--   * INSERT ... SELECT ... WHERE NOT EXISTS makes this idempotent: a second run
--     inserts nothing.
--   * It never UPDATEs an existing row, so a role someone renamed keeps its name.
--   * It looks for the code including soft-deleted rows (is_deleted = TRUE), so a
--     role somebody deliberately retired is NOT resurrected by a later migration
--     run. The consequence is intended and fails closed: with no active
--     pharmacist role, no attestation can be recorded at all.
-- ─────────────────────────────────────────────────────────────────────────────
INSERT INTO roles (code, name_ar, is_system)
SELECT 'pharmacist', 'صيدلاني', TRUE
WHERE NOT EXISTS (SELECT 1 FROM roles WHERE code = 'pharmacist');

COMMENT ON TABLE roles IS
    'System roles. 20261213000200 ensures code=pharmacist exists for the DDI '
    'attestation rule; a soft-deleted pharmacist role intentionally cannot attest.';

-- ─────────────────────────────────────────────────────────────────────────────
-- 2) The attestation names a user, and snapshots what they held when they signed
-- ─────────────────────────────────────────────────────────────────────────────
ALTER TABLE ref.attestation
    ADD COLUMN IF NOT EXISTS reviewer_user_id UUID REFERENCES users(id),
    ADD COLUMN IF NOT EXISTS reviewer_role_code VARCHAR(50);

COMMENT ON COLUMN ref.attestation.reviewer_user_id IS
    'The users row that signed. Required for every attestation written from '
    '20261213000200 on; reviewer_name/reviewer_role are snapshots taken from that '
    'row at signing time and are never refreshed.';
COMMENT ON COLUMN ref.attestation.reviewer_role_code IS
    'roles.code the signer held at signing time (pharmacist or super_admin). A '
    'later role change does not retroactively invalidate the signature.';
COMMENT ON COLUMN ref.attestation.reviewer_licence IS
    'Licence number the pharmacist held when signing. A snapshot, not a lookup: a '
    'licence that lapses later does not un-sign this row, and a signature recorded '
    'without one never becomes valid because one was added afterwards.';

-- One attestation per (dataset, version, scope) is already enforced by
-- uq_ref_attestation_scope. This index answers the row-level lookup.
CREATE INDEX IF NOT EXISTS idx_ref_attestation_scope
    ON ref.attestation (dataset_version, scope_hash);

CREATE OR REPLACE FUNCTION ref_attestation_validate()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_role_code VARCHAR(50);
    v_full_name VARCHAR(255);
BEGIN
    IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION
            'ref.attestation is append-only: attestation % cannot be edited. '
            'Withdraw it by attesting a new dataset version.', OLD.id
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.reviewer_user_id IS NULL THEN
        RAISE EXCEPTION
            'ref.attestation for dataset_version=% has no reviewer_user_id: a '
            'signature must name a user row, not a typed string', NEW.dataset_version
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT r.code, u.full_name
      INTO v_role_code, v_full_name
      FROM users u
      JOIN roles r ON r.id = u.role_id
     WHERE u.id = NEW.reviewer_user_id
       AND NOT u.is_deleted
       AND NOT r.is_deleted;

    IF v_role_code IS NULL THEN
        RAISE EXCEPTION
            'ref.attestation reviewer % is not an active user with an active role',
            NEW.reviewer_user_id
            USING ERRCODE = 'check_violation';
    END IF;

    IF v_role_code NOT IN ('pharmacist', 'super_admin') THEN
        RAISE EXCEPTION
            'ref.attestation reviewer % holds role %, which may not attest a '
            'clinical dataset (pharmacist or super_admin required)',
            NEW.reviewer_user_id, v_role_code
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.reviewer_licence IS NULL OR length(btrim(NEW.reviewer_licence)) = 0 THEN
        RAISE EXCEPTION
            'ref.attestation for dataset_version=% has no reviewer_licence: the '
            'licence number held at signing is part of the signature', NEW.dataset_version
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.signed_at > NOW() + INTERVAL '5 minutes' THEN
        RAISE EXCEPTION
            'ref.attestation for dataset_version=% is signed in the future (%)',
            NEW.dataset_version, NEW.signed_at
            USING ERRCODE = 'check_violation';
    END IF;

    -- Snapshots: what the person held at this moment, from the user record, not
    -- from whatever the caller typed into the free-text columns.
    NEW.reviewer_role_code := v_role_code;
    NEW.reviewer_role := v_role_code;
    NEW.reviewer_name := v_full_name;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_ref_attestation_validate ON ref.attestation;
CREATE TRIGGER trg_ref_attestation_validate
    BEFORE INSERT OR UPDATE ON ref.attestation
    FOR EACH ROW EXECUTE FUNCTION ref_attestation_validate();

-- ─────────────────────────────────────────────────────────────────────────────
-- 3) A REVIEWED dataset must be covered by its own attestation
-- ─────────────────────────────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION ref_dataset_require_covering_attestation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.release_status <> 'REVIEWED' THEN
        RETURN NEW;
    END IF;

    IF NEW.attestation_id IS NULL THEN
        RAISE EXCEPTION
            'ref.dataset % % cannot be REVIEWED without attestation_id',
            NEW.dataset_id, NEW.version
            USING ERRCODE = 'check_violation';
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM ref.attestation a
         WHERE a.id = NEW.attestation_id
           AND a.dataset_id = NEW.dataset_id
           AND a.dataset_version = NEW.version
           AND a.scope_hash = NEW.content_hash
           AND a.reviewer_user_id IS NOT NULL
    ) THEN
        RAISE EXCEPTION
            'ref.dataset % % is REVIEWED but attestation % does not cover '
            'content_hash %: the attestation must be for this dataset_id, this '
            'version, and this exact hash',
            NEW.dataset_id, NEW.version, NEW.attestation_id, NEW.content_hash
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_ref_dataset_covering_attestation ON ref.dataset;
CREATE TRIGGER trg_ref_dataset_covering_attestation
    BEFORE INSERT OR UPDATE ON ref.dataset
    FOR EACH ROW EXECUTE FUNCTION ref_dataset_require_covering_attestation();

-- ─────────────────────────────────────────────────────────────────────────────
-- 4) A row that ships as reviewed must resolve to a covered, signed release
--
-- One function, because every row table carries the same four provenance
-- columns (source_id, dataset_version, review_status, attestation_id). Adding a
-- row table without this trigger is the failure mode the test file guards.
-- ─────────────────────────────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION ref_row_requires_covering_attestation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.review_status <> 'reviewed' THEN
        RETURN NEW;
    END IF;

    IF NEW.attestation_id IS NULL THEN
        RAISE EXCEPTION
            '% row (dataset_version=%) is reviewed but cites no attestation_id',
            TG_TABLE_SCHEMA || '.' || TG_TABLE_NAME, NEW.dataset_version
            USING ERRCODE = 'check_violation';
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM ref.attestation a
          JOIN ref.dataset d
            ON d.attestation_id = a.id
           AND d.dataset_id = a.dataset_id
           AND d.version = a.dataset_version
         WHERE a.id = NEW.attestation_id
           AND a.dataset_version = NEW.dataset_version
           AND a.scope_hash = d.content_hash
           AND a.reviewer_user_id IS NOT NULL
           AND d.release_status = 'REVIEWED'
    ) THEN
        RAISE EXCEPTION
            '% row (dataset_version=%) cites attestation %, which does not cover '
            'a REVIEWED release of that version signed by a named pharmacist',
            TG_TABLE_SCHEMA || '.' || TG_TABLE_NAME, NEW.dataset_version, NEW.attestation_id
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$;

DO $$
DECLARE
    v_table TEXT;
BEGIN
    FOREACH v_table IN ARRAY ARRAY[
        'source', 'ingredient', 'alias', 'product', 'product_ingredient', 'interaction'
    ]
    LOOP
        EXECUTE format(
            'DROP TRIGGER IF EXISTS trg_%1$s_covering_attestation ON ref.%1$s', v_table
        );
        EXECUTE format(
            'CREATE TRIGGER trg_%1$s_covering_attestation '
            'BEFORE INSERT OR UPDATE ON ref.%1$s '
            'FOR EACH ROW EXECUTE FUNCTION ref_row_requires_covering_attestation()',
            v_table
        );
    END LOOP;
END $$;
