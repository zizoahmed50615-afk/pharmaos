-- Reverse of 20261219000501_quarantine_reasons_for_unsellable_rows: restores the constraint as
-- 20261217000600_duplicate_spelling_candidates left it.
ALTER TABLE catalog_quarantine DROP CONSTRAINT IF EXISTS chk_catalog_quarantine_reason;
ALTER TABLE catalog_quarantine
    ADD CONSTRAINT chk_catalog_quarantine_reason CHECK (
        reason_code IN ('no_licence_holder', 'duplicate_spelling_candidate', 'has_source_error')
    );
