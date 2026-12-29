DROP FUNCTION IF EXISTS ref.assert_publishable(TEXT, TEXT);
DROP TABLE IF EXISTS ref.match_decision;
DROP INDEX IF EXISTS uq_ref_product_source_row;
ALTER TABLE ref.product
    DROP CONSTRAINT IF EXISTS chk_ref_product_identity_method,
    DROP COLUMN IF EXISTS identity_method,
    DROP COLUMN IF EXISTS source_row_hash,
    DROP COLUMN IF EXISTS source_row_no;
DROP TABLE IF EXISTS ref.ingest_run;
ALTER TABLE ref.source DROP CONSTRAINT IF EXISTS chk_ref_source_rights;
ALTER TABLE ref.source
    ADD CONSTRAINT chk_ref_source_rights CHECK (
        rights_basis IN (
            'official_document', 'open_licence', 'written_permission',
            'first_party_scan', 'unknown'
        )
    );
ALTER TABLE ref.source
    DROP CONSTRAINT IF EXISTS chk_ref_source_row_count,
    DROP COLUMN IF EXISTS last_ingest_run_id,
    DROP COLUMN IF EXISTS parser_version,
    DROP COLUMN IF EXISTS row_count;
