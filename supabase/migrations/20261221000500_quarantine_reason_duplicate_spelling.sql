-- 20261221000500_quarantine_reason_duplicate_spelling.sql
-- The quarantine reason the import writes is a reason the constraint allows.
--
-- WHAT WAS WRONG. 20261217000600_duplicate_spelling_candidates.sql added
-- 'possible_duplicate_spelling' to chk_catalog_quarantine_reason for exactly the case its name
-- describes: a workbook row that looks like a spelling variant of a medicine already on the
-- shelf is held for a person to look at rather than imported. pilot_import.py writes that reason
-- (line 792). 20261219000500_quarantine_reasons_for_unsellable_rows.sql then DROPped the
-- constraint and re-ADDed it with the newer reasons - no_price, barcode_refused, no_arabic_name -
-- and without the one the import uses. On a device an import containing such a row dies with
-- CheckViolationError and the pharmacist gets nothing at all, not even the rows that were fine.
--
-- WHICH SIDE WAS WRONG: the constraint. The code writes a reason the feature exists to produce,
-- and the migration that dropped it was adding other reasons - it replaced the list instead of
-- extending it. The list below is the union of both.
--
-- The CHECK is a closed set on purpose: a quarantine row whose reason nobody can name is a row
-- nobody can act on. So the fix names the missing reason rather than widening the check.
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
            'no_arabic_name',
            'possible_duplicate_spelling'
        )
    );
