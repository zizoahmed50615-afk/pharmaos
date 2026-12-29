-- 20261222000300 — e-wallet and bank transfer are ways to pay
--
-- The spec names cash, card, credit, E-WALLET and BANK TRANSFER, and any further
-- method a deployment configures. Only the first three plus store credit existed:
-- in Egypt an e-wallet is not an edge case (InstaPay and the telco wallets are
-- what a counter actually takes), so a pharmacy using this product could not
-- record how a large share of its money arrived.
--
-- The two new codes are `wallet` (an EXTERNAL e-wallet: InstaPay, a telco wallet,
-- a bank's app) and `bank_transfer` (a transfer into the pharmacy's account).
-- Neither is `store_credit`, which is the pharmacy's own balance owed to the
-- customer - the difference matters, because one is money received and the other
-- is a liability being spent.
--
-- WHERE A METHOD IS DECLARED, and why each one had to change:
--   payments.method                  the money ledger's own row
--   returns.refund_method            a refund leaves the way money came in
--   customer_ledger_entries.method   a collection of debt can arrive by InstaPay
--   invoices.payment_method          the one-word summary ("mixed" for several)
--
-- ON "CONFIGURABLE BY THE DEPLOYMENT": these four are closed CHECK lists, so a
-- fifth method is a migration, not a settings row. Making the set data would mean
-- a reference table plus a foreign key on four tables plus every report that
-- switches on the code - a real change with a real cost, not a small one. The
-- honest position is the closed list plus this note, so nobody discovers the
-- limit by trying to add a method on a customer's device.
--
-- Existing rows are all inside the old sets (measured: cash, card, credit, mixed),
-- so each constraint can be replaced without a backfill.

ALTER TABLE payments DROP CONSTRAINT chk_payment_method;
ALTER TABLE payments ADD CONSTRAINT chk_payment_method
    CHECK (method IN ('cash', 'card', 'wallet', 'bank_transfer', 'store_credit', 'credit',
                      'exchange'));

ALTER TABLE returns DROP CONSTRAINT chk_return_refund_method;
ALTER TABLE returns ADD CONSTRAINT chk_return_refund_method
    CHECK (refund_method IN ('cash', 'card', 'wallet', 'bank_transfer', 'store_credit'));

-- A collection is money the pharmacy received, so every received-money method is
-- allowed; store_credit and credit are not, because neither is money arriving.
ALTER TABLE customer_ledger_entries DROP CONSTRAINT chk_ledger_entry_source;
ALTER TABLE customer_ledger_entries ADD CONSTRAINT chk_ledger_entry_source
    CHECK (
        (entry_type = 'credit_sale' AND invoice_id IS NOT NULL)
        OR (entry_type = 'return_relief' AND invoice_id IS NOT NULL AND return_id IS NOT NULL)
        OR (entry_type = 'collection'
            AND method IN ('cash', 'card', 'wallet', 'bank_transfer'))
        OR (entry_type = 'opening_balance' AND invoice_id IS NULL AND return_id IS NULL)
    );

-- The invoice's own summary was unconstrained free text: any string a caller sent
-- became the word a report groups by. It is now the same closed set as the ledger
-- plus the two summary values that are not a single tender.
ALTER TABLE invoices ADD CONSTRAINT chk_invoice_payment_method
    CHECK (payment_method IN ('cash', 'card', 'wallet', 'bank_transfer', 'store_credit',
                              'credit', 'mixed', 'exchange'));
