-- 20261213000200_ddi_attestation_binding_down.sql
-- Revert the attestation binding. Signatures already recorded are NOT deleted and
-- no dataset is re-promoted: dropping the control does not make an unsigned
-- release signed, and it does not make a signed one unsigned.
--
-- The roles row for code='pharmacist' is deliberately left in place. It belongs to
-- packages/db/seeds/rbac_seed.sql, which re-inserts it on every migration run, and
-- deleting a role that users.role_id may point at would either fail on the foreign
-- key or orphan those users. Removing the guard is the reversible part; removing a
-- role other rows depend on is not.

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
    END LOOP;
END $$;

DROP FUNCTION IF EXISTS ref_row_requires_covering_attestation();

DROP TRIGGER IF EXISTS trg_ref_dataset_covering_attestation ON ref.dataset;
DROP FUNCTION IF EXISTS ref_dataset_require_covering_attestation();

DROP TRIGGER IF EXISTS trg_ref_attestation_validate ON ref.attestation;
DROP FUNCTION IF EXISTS ref_attestation_validate();

DROP INDEX IF EXISTS ref.idx_ref_attestation_scope;

ALTER TABLE ref.attestation
    DROP COLUMN IF EXISTS reviewer_role_code,
    DROP COLUMN IF EXISTS reviewer_user_id;

COMMENT ON TABLE roles IS NULL;
COMMENT ON COLUMN ref.attestation.reviewer_licence IS NULL;
