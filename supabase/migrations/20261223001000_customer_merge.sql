-- 20261223001000_customer_merge.sql
-- TWO ACCOUNTS FOR ONE PERSON, CONSOLIDATED WITHOUT LOSING A PIASTRE.
--
-- A duplicate customer is not a cosmetic problem: the loyalty balance, the credit position and
-- the medicine history all hang off one account, so a person with two accounts has half of
-- each. Until now the product DETECTED a duplicate and refused it (customer.duplicate_overridden
-- exists for the "this is a different person" case) and nothing could ever put the two halves
-- back together.
--
-- THE SOURCE RECORD IS KEPT, NOT DELETED. `merged_into_id` points at the survivor, so a search
-- that finds the old account can say where it went, every invoice still resolves, and the
-- history of the consolidation itself survives. Deleting the source would break the invoices'
-- foreign key and erase the fact that a merge happened.
--
-- MONEY MOVES BY TRANSFER ENTRIES, NEVER BY REWRITING THE LEDGER. customer_ledger_entries and
-- customer_store_credit_entries are append-only at the database level (forbid_ledger_mutation),
-- so the balance is carried across by new rows: one per open document on the survivor (so the
-- debt still names the invoice that created it) and one for any residual credit, with the
-- exact negation on the source. Both accounts then read correctly and the sum is conserved.

ALTER TABLE customers
    ADD COLUMN IF NOT EXISTS merged_into_id UUID REFERENCES customers(id);
ALTER TABLE customers
    ADD COLUMN IF NOT EXISTS merged_at TIMESTAMPTZ;
ALTER TABLE customers
    ADD COLUMN IF NOT EXISTS merge_reason VARCHAR(200);

COMMENT ON COLUMN customers.merged_into_id IS
    'The account this one was consolidated into. NULL on a live record. A merged record is '
    'kept so every invoice, return and ledger row it owns still resolves, and so a search can '
    'say where the person went.';

-- An account cannot be merged into itself, and a record that has been merged cannot be moved
-- again: the transfer entries were written once, and a second merge would move money twice.
ALTER TABLE customers
    ADD CONSTRAINT chk_customer_merged_into_other
    CHECK (merged_into_id IS NULL OR merged_into_id <> id);

CREATE INDEX IF NOT EXISTS idx_customers_merged_into
    ON customers (merged_into_id)
    WHERE merged_into_id IS NOT NULL;

-- THE TRANSFER ENTRY TYPE, in both money tables. A merge is not a collection, a sale or a
-- relief: it moves an existing position between two accounts, so it carries no invoice and no
-- return of its own, no payment method, and a non-zero amount in either direction.
ALTER TABLE customer_ledger_entries
    DROP CONSTRAINT IF EXISTS chk_ledger_entry_type;
ALTER TABLE customer_ledger_entries
    ADD CONSTRAINT chk_ledger_entry_type CHECK (
        entry_type IN ('credit_sale', 'collection', 'return_relief', 'opening_balance',
                       'collection_reversal', 'merge_transfer')
    );

ALTER TABLE customer_ledger_entries
    DROP CONSTRAINT IF EXISTS chk_ledger_entry_sign;
ALTER TABLE customer_ledger_entries
    ADD CONSTRAINT chk_ledger_entry_sign CHECK (
        (entry_type = 'credit_sale' AND amount > 0)
        OR (entry_type IN ('collection', 'return_relief') AND amount < 0)
        OR (entry_type = 'collection_reversal' AND amount > 0)
        OR (entry_type = 'opening_balance' AND amount <> 0)
        OR (entry_type = 'merge_transfer' AND amount <> 0)
    );

ALTER TABLE customer_ledger_entries
    DROP CONSTRAINT IF EXISTS chk_ledger_entry_source;
ALTER TABLE customer_ledger_entries
    ADD CONSTRAINT chk_ledger_entry_source CHECK (
        (entry_type = 'credit_sale' AND invoice_id IS NOT NULL)
        OR (entry_type = 'return_relief' AND invoice_id IS NOT NULL AND return_id IS NOT NULL)
        OR (entry_type = 'collection'
            AND method IN ('cash', 'card', 'wallet', 'bank_transfer'))
        OR (entry_type = 'collection_reversal'
            AND reverses_entry_id IS NOT NULL
            AND method IN ('cash', 'card', 'wallet', 'bank_transfer'))
        OR (entry_type = 'opening_balance' AND invoice_id IS NULL AND return_id IS NULL)
        -- A document-level transfer names the invoice it carries; the residual row names none,
        -- because it is credit that no document can claim.
        OR (entry_type = 'merge_transfer' AND method IS NULL)
    );

ALTER TABLE customer_store_credit_entries
    DROP CONSTRAINT IF EXISTS chk_store_credit_type;
ALTER TABLE customer_store_credit_entries
    ADD CONSTRAINT chk_store_credit_type CHECK (
        entry_type IN ('issue', 'spend', 'merge_transfer')
    );

ALTER TABLE customer_store_credit_entries
    DROP CONSTRAINT IF EXISTS chk_store_credit_shape;
ALTER TABLE customer_store_credit_entries
    ADD CONSTRAINT chk_store_credit_shape CHECK (
        (entry_type = 'issue' AND amount > 0 AND return_id IS NOT NULL)
        OR (entry_type = 'spend' AND amount < 0 AND invoice_id IS NOT NULL)
        OR (entry_type = 'merge_transfer' AND amount <> 0)
    );
