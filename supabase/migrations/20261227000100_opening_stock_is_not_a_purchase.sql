-- Opening stock is not a purchase.
--
-- The defect this closes, found while re-pointing the setup wizard at POST /catalog/import: both
-- importers book their quantity through inventory_service.receive_batch, whose default movement
-- type is 'purchase_in'. So a pharmacy's first catalogue import - and a legacy cutover through
-- pilot_import.apply_import - landed as purchases, and the movement report's purchase figure for
-- that period was the size of the pharmacy's entire opening stock. A confident wrong number in the
-- one report an owner opens to see whether his buying looks right, which is worse than a report
-- that shows nothing: nothing is a question, a wrong figure is an answer.
--
-- WHY ITS OWN VALUE AND NOT 'adjustment'. `adjustment` is already the stocktake variance - the
-- bucket the owner reads when the count does not match the shelf. An opening balance landing there
-- would read as a stocktake disaster on the pharmacy's first week. The vocabulary already carries
-- values that only one writer uses (transfer_in, transfer_out), so a value written by exactly the
-- two importers is the smaller debt than borrowing a label that means something else.
--
-- The supplier ledger is NOT affected by this and did not need a fix: it reads
-- supplier_ledger_entries filtered on entry_type IN ('purchase_invoice','supplier_payment'), and an
-- import writes no ledger entry at all. The damage was confined to the stock-movement report.
--
-- Idempotent: the constraint is dropped by name before it is recreated, so a re-run is a no-op
-- apart from the rewrite itself.
ALTER TABLE stock_movements DROP CONSTRAINT IF EXISTS chk_movement_type;
ALTER TABLE stock_movements
    ADD CONSTRAINT chk_movement_type CHECK (
        movement_type IN (
            'purchase_in', 'sale_out', 'return_in', 'return_out',
            'adjustment', 'quarantine', 'expiry_writeoff', 'transfer_in', 'transfer_out',
            'sale_cancelled', 'opening_in'
        )
    );

-- ============================================================================
-- THE PHARMACIES THAT ALREADY IMPORTED, AND WHY THIS FILE DOES NOT FIX THEM.
--
-- The rows are identifiable exactly: both importers sign their movements with their own
-- reference_type (`catalog_import`, `pilot_import`), both strings have been in the tree since the
-- initial commit, and no other writer uses either. So "UPDATE stock_movements SET movement_type =
-- 'opening_in' WHERE reference_type IN (...)" would be a precise statement, not a guess.
--
-- IT CANNOT BE WRITTEN, AND THAT IS THE PRODUCT WORKING AS DESIGNED. 20261212001700 puts
-- stock_movements under forbid_financial_update(), which freezes every column except bookkeeping
-- for every role including the owner, and 20261212001200 refuses DELETE for the same reason: "a
-- financial row says what happened, and what happened does not change. A correction is a NEW
-- reversing row". Attempting the UPDATE raises "financial rows are append-only: correct
-- stock_movements by a reversing entry, not by UPDATE", which is what this migration found when it
-- tried it on the QA cluster.
--
-- SO THE CORRECTION FOR AN OLD IMPORT IS A REVERSING ENTRY, and it belongs to the import's own
-- reversal path (reverse import N), not to a schema migration: a migration that rewrote ledger
-- history would be the one place in the product where history is rewritable. The accepted limit,
-- written down rather than silent: a pharmacy that imported before this migration keeps
-- `purchase_in` on those rows until someone reverses and re-imports that file. New imports are
-- right; old ones are mislabelled and known to be.
-- ============================================================================
