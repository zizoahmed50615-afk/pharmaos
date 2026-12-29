-- THE UPDATE GUARD'S CURRENT BODY, FOR THE DATABASES THAT APPLIED THE ONE BEFORE IT.
--
-- 20261212001700_financial_update_guard.sql was edited in place at 98388f12 ("the update guard freezes the
-- row, not the workflows that keep it honest"): its `mutable` array was split into `bookkeeping` and
-- `mutable`, and the per-table branches changed. The runner keys its ledger on the file stem, so a database
-- that applied the stem before that edit never re-ran it - and what it kept is a guard that FREEZES columns
-- the product's own workflows write. A frozen column is not a cosmetic difference: it refuses a sale's
-- bookkeeping update on every install that predates the fix, while a fresh install is green.
--
-- So the current body ships as a NEW file. CREATE OR REPLACE is idempotent and the triggers already exist,
-- so replacing the function is all an upgrade needs; a fresh install ends with the same function.
--
-- Triage of the other in-place edits, for the record: 20260711003100_shelf_location_norm.sql's CHECK was
-- widened in place at 8313314c AND shipped as its own migration (20261208000400_shelf_code_two_letters.sql),
-- so an upgrade already has it - no gap. 20261128000600_ddi_catalog_scientific_and_pattern_match.sql's
-- 'reviewed' -> 'pending_review' is a DATA value in an INSERT, not a catalog object: an upgraded database
-- keeps the rows it inserted and the schema is identical. 20261128000100_ddi_operational.sql's
-- ON CONFLICT DO NOTHING changes the re-run, not the result.

CREATE OR REPLACE FUNCTION forbid_financial_update()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    bookkeeping TEXT[] := ARRAY['updated_at', 'updated_by', 'sync_version'];
    mutable TEXT[];
BEGIN
    mutable := CASE TG_TABLE_NAME
        WHEN 'invoices' THEN bookkeeping || ARRAY['customer_id', 'status', 'created_at']
        WHEN 'invoice_items' THEN bookkeeping || ARRAY['unit_cost']
        WHEN 'purchase_items' THEN bookkeeping || ARRAY['qty_received']
        ELSE bookkeeping
    END;

    IF (to_jsonb(NEW) - mutable) = (to_jsonb(OLD) - mutable) THEN
        -- The allowed columns may move. The cancelled -> completed transition is
        -- already refused by the CHECK constraint added in 20261212000400 ("is
        -- cancelled and cannot return to completed"), which fires for every role
        -- including the owner. Repeating it here would only change which message a
        -- caller sees, so this trigger does not duplicate it.
        RETURN NEW;
    END IF;

    -- Same wording as the DELETE guard (20261212001200): one family, one sentence,
    -- so a caller reading either message knows the correction is a reversing entry.
    RAISE EXCEPTION
        'financial rows are append-only: correct % by a reversing entry, not by UPDATE',
        TG_TABLE_NAME;
END;
$$;
