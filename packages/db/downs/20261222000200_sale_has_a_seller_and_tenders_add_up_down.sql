-- 20261222000200_sale_has_a_seller_and_tenders_add_up_down.sql
--
-- WHAT IS LOST BY REVERTING THIS. Two invariants stop being enforced, and both of
-- them protect money that a person can see:
--
--   1. invoices.created_by can be NULL again. A sale can be written with no seller,
--      and every per-person read added in 20261222000100 (the cashier's own sales,
--      the staff performance report, the audit trail, the receipt) then has a row it
--      cannot attribute to anybody. Nothing fails: the sale exists, the money is in
--      the drawer, and the report is short by that sale with no error anywhere.
--
--   2. invoice.total is no longer checked against the sum of its tender rows. A
--      direct INSERT - a data fix, an import, a repair script - can leave an invoice
--      whose money the ledger does not explain, and the day's report will disagree
--      with the drawer by exactly that invoice. The write path (create_sale) still
--      keeps them in step; what goes is the database's refusal to accept anything
--      that does not.
--
-- WHAT IS NOT LOST, and deliberately. The sellers the up backfilled from
-- cash_sessions.cashier_id are left in place. They are correct values recovered from
-- the drawer the sale landed in, and this file cannot tell a backfilled value from
-- one the application wrote - nulling them out to "undo" the migration would destroy
-- real attribution on every device that has traded. A down reverts the enforcement,
-- not the data.
--
-- ORDER MATTERS. The triggers go before the function they execute: a trigger left
-- pointing at a dropped function fails at the next insert, not at drop time, so the
-- mistake would surface as a sale that cannot be recorded.
--
-- The up adds the NOT NULL constraint only when every row has a seller, so it may
-- not exist here. DROP NOT NULL is safe either way.

DROP TRIGGER IF EXISTS trg_payments_invoice_balance ON payments;
DROP TRIGGER IF EXISTS trg_invoices_tenders_balance ON invoices;
DROP FUNCTION IF EXISTS assert_invoice_tenders_balance();

ALTER TABLE invoices ALTER COLUMN created_by DROP NOT NULL;
