-- 20261216000400_opening_balance_ledger_entry.sql
--
-- An opening balance is a LEDGER ENTRY dated the switch day, not a column on the
-- customer.
--
-- A column would make the running balance one computation on day one and a
-- different one on day 101: the first payment could never net against it, and
-- years of carried debt would sit in a field nobody can reconcile. As a signed
-- entry, the balance stays SUM(amount) for ever, the first collection reduces it
-- like any other, and the debt a pharmacy has carried since before the switch
-- becomes an ordinary row in an ordinary ledger.
--
-- entry_type gains 'opening_balance'. The amount is signed like every other row:
-- positive is debt the customer owes.

ALTER TABLE customer_ledger_entries
    DROP CONSTRAINT IF EXISTS chk_ledger_entry_type;

ALTER TABLE customer_ledger_entries
    ADD CONSTRAINT chk_ledger_entry_type CHECK (
        entry_type IN ('credit_sale', 'collection', 'return_relief', 'opening_balance')
    );

-- The sign constraint was written for the three original types; an opening
-- balance is signed like a credit sale (positive = the customer owes it), and a
-- negative opening balance is a customer in credit, which is real and must be
-- storable. Both directions are allowed, and the type still cannot be anything
-- outside the four.
ALTER TABLE customer_ledger_entries
    DROP CONSTRAINT IF EXISTS chk_ledger_entry_sign;

ALTER TABLE customer_ledger_entries
    ADD CONSTRAINT chk_ledger_entry_sign CHECK (
        (entry_type = 'credit_sale' AND amount > 0)
        OR (entry_type IN ('collection', 'return_relief') AND amount < 0)
        OR (entry_type = 'opening_balance' AND amount <> 0)
    );

-- And the source constraint requires an invoice or a return for every type it
-- knew. An opening balance has neither: it predates the system. It is
-- identified by its note and its switch date instead, and it carries no
-- cash_session_id because no drawer was involved.
ALTER TABLE customer_ledger_entries
    DROP CONSTRAINT IF EXISTS chk_ledger_entry_source;

ALTER TABLE customer_ledger_entries
    ADD CONSTRAINT chk_ledger_entry_source CHECK (
        (entry_type = 'credit_sale' AND invoice_id IS NOT NULL)
        OR (
            entry_type = 'return_relief'
            AND invoice_id IS NOT NULL
            AND return_id IS NOT NULL
        )
        OR (entry_type = 'collection' AND method IN ('cash', 'card'))
        OR (entry_type = 'opening_balance' AND invoice_id IS NULL AND return_id IS NULL)
    );
