-- 20261216000400_opening_balance_ledger_entry_down.sql
-- Put the three ledger constraints back to the shapes they had before opening
-- balances existed (20261208000500_customer_credit_ledger).
--
-- No row is deleted. That has a consequence worth stating: if the database holds an
-- 'opening_balance' entry, re-adding the original CHECK will fail, and it will fail
-- loudly. That is the intended behaviour - a schema that cannot describe a row is a
-- decision for the operator, not something this file may settle by deleting the
-- customer's carried debt.
ALTER TABLE customer_ledger_entries
    DROP CONSTRAINT IF EXISTS chk_ledger_entry_type;
ALTER TABLE customer_ledger_entries
    ADD CONSTRAINT chk_ledger_entry_type CHECK (
        entry_type IN ('credit_sale', 'collection', 'return_relief')
    );

ALTER TABLE customer_ledger_entries
    DROP CONSTRAINT IF EXISTS chk_ledger_entry_sign;
ALTER TABLE customer_ledger_entries
    ADD CONSTRAINT chk_ledger_entry_sign CHECK (
        (entry_type = 'credit_sale' AND amount > 0)
        OR (entry_type IN ('collection', 'return_relief') AND amount < 0)
    );

ALTER TABLE customer_ledger_entries
    DROP CONSTRAINT IF EXISTS chk_ledger_entry_source;
ALTER TABLE customer_ledger_entries
    ADD CONSTRAINT chk_ledger_entry_source CHECK (
        (entry_type = 'credit_sale' AND invoice_id IS NOT NULL)
        OR (entry_type = 'return_relief' AND invoice_id IS NOT NULL AND return_id IS NOT NULL)
        OR (entry_type = 'collection' AND method IN ('cash', 'card'))
    );
