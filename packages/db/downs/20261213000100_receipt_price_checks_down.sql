-- 20261213000100_receipt_price_checks_down.sql
-- Reverses 20261213000100_receipt_price_checks.sql.
--
-- This one DOES drop data: every recorded receipt price check (cost, margin, gap
-- and the corroboration block) is deleted with the table. Nothing else depends on
-- those rows: no price was ever changed by them, and the batches, the stock
-- movements and the sale-line cost snapshots are untouched.

DROP VIEW IF EXISTS pack_price_witness;

DROP TRIGGER IF EXISTS trg_receipt_price_checks_immutable ON receipt_price_checks;
DROP FUNCTION IF EXISTS receipt_price_check_guard();
DROP TRIGGER IF EXISTS trg_receipt_price_checks_touch ON receipt_price_checks;

DROP TABLE IF EXISTS receipt_price_checks;
