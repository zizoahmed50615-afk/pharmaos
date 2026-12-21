-- Down for 20261221000500_quarantine_reason_duplicate_spelling.sql.
-- Back to the list 20261219000500 left, which refuses 'possible_duplicate_spelling'.
-- WHAT THIS RESTORES: an import containing a row that looks like a duplicate spelling of a
-- medicine already on the shelf fails at the quarantine insert and the whole import is lost.
ALTER TABLE catalog_quarantine
    DROP CONSTRAINT IF EXISTS chk_catalog_quarantine_reason;

ALTER TABLE catalog_quarantine
    ADD CONSTRAINT chk_catalog_quarantine_reason CHECK (
        reason_code IN (
            'no_licence_holder',
            'licence_holder_unregistered',
            'source_error',
            'manual',
            'no_price',
            'barcode_refused',
            'no_arabic_name'
        )
    );
