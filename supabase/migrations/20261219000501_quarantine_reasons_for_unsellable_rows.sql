-- 20261219000501_quarantine_reasons_for_unsellable_rows.sql
--
-- The review queue had ONE reason code, no_licence_holder, because it was built for
-- one importer and one problem. The CSV catalogue path could not hold a row at all,
-- so a row that cannot be sold entered the catalogue wearing a default: a price of
-- 0.00, a placeholder Arabic name, or a barcode the importer refused.
--
-- A held row whose reason cannot be named is a row the pharmacist cannot fix, so the
-- three new reasons are separate codes rather than one "source_error": no price, a
-- refused barcode, and no Arabic name are three different fixes.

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
