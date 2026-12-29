-- 20261222000500 — a collection is reversed by a movement, never by a delete
--
-- The spec forbids deleting a historical financial record and requires the
-- correction to be a movement of its own. A collection is a negative ledger entry
-- plus a payment row; undoing it means writing the opposite of both, pointing at
-- what is being undone, and leaving the original exactly as it was.
--
-- `collection_reversal` is that movement: a POSITIVE ledger entry (the debt comes
-- back) carrying `reverses_entry_id`, plus a negative payment row so the drawer and
-- the terminal see the money leaving. UNIQUE(reverses_entry_id) is the guard that
-- makes a second reversal of the same collection impossible - the same shape as a
-- twice-written import chunk being a database error rather than a duplicate.
--
-- It is not a `collection` with a positive amount: chk_ledger_entry_sign exists so
-- that the direction of every entry is a property of its type, and a positive
-- collection would make the sign of a row mean nothing.

ALTER TABLE customer_ledger_entries
    ADD COLUMN reverses_entry_id UUID REFERENCES customer_ledger_entries(id);

ALTER TABLE customer_ledger_entries DROP CONSTRAINT chk_ledger_entry_type;
ALTER TABLE customer_ledger_entries ADD CONSTRAINT chk_ledger_entry_type
    CHECK (entry_type IN ('credit_sale', 'collection', 'return_relief', 'opening_balance',
                          'collection_reversal'));

ALTER TABLE customer_ledger_entries DROP CONSTRAINT chk_ledger_entry_sign;
ALTER TABLE customer_ledger_entries ADD CONSTRAINT chk_ledger_entry_sign
    CHECK (
        (entry_type = 'credit_sale' AND amount > 0)
        OR (entry_type IN ('collection', 'return_relief') AND amount < 0)
        OR (entry_type = 'collection_reversal' AND amount > 0)
        OR (entry_type = 'opening_balance' AND amount <> 0)
    );

ALTER TABLE customer_ledger_entries DROP CONSTRAINT chk_ledger_entry_source;
ALTER TABLE customer_ledger_entries ADD CONSTRAINT chk_ledger_entry_source
    CHECK (
        (entry_type = 'credit_sale' AND invoice_id IS NOT NULL)
        OR (entry_type = 'return_relief' AND invoice_id IS NOT NULL AND return_id IS NOT NULL)
        OR (entry_type = 'collection'
            AND method IN ('cash', 'card', 'wallet', 'bank_transfer'))
        OR (entry_type = 'collection_reversal'
            AND reverses_entry_id IS NOT NULL
            AND method IN ('cash', 'card', 'wallet', 'bank_transfer'))
        OR (entry_type = 'opening_balance' AND invoice_id IS NULL AND return_id IS NULL)
    );

-- One reversal per collection, enforced by the database rather than by a check in
-- the service that a second caller could forget.
CREATE UNIQUE INDEX uq_ledger_one_reversal
    ON customer_ledger_entries (reverses_entry_id)
    WHERE reverses_entry_id IS NOT NULL;
