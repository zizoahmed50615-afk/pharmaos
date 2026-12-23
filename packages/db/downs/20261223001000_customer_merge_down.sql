-- Down for 20261223001000_customer_merge.
--
-- REFUSES IF A MERGE HAS HAPPENED. The transfer entries this migration makes possible are real
-- ledger rows in an append-only table; restoring the old CHECK constraints would fail on them
-- anyway, and deleting them to make the down succeed would delete money movements. So the down
-- says so in one sentence instead of failing on a constraint name halfway through.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM customer_ledger_entries WHERE entry_type = 'merge_transfer')
       OR EXISTS (SELECT 1 FROM customer_store_credit_entries WHERE entry_type = 'merge_transfer')
    THEN
        RAISE EXCEPTION
            'a customer merge has been recorded on this database: the transfer entries are '
            'append-only money rows, so this migration cannot be reversed without deleting them';
    END IF;
END
$$;

ALTER TABLE customer_ledger_entries DROP CONSTRAINT IF EXISTS chk_ledger_entry_source;
ALTER TABLE customer_ledger_entries ADD CONSTRAINT chk_ledger_entry_source CHECK (
    (entry_type = 'credit_sale' AND invoice_id IS NOT NULL)
    OR (entry_type = 'return_relief' AND invoice_id IS NOT NULL AND return_id IS NOT NULL)
    OR (entry_type = 'collection' AND method IN ('cash', 'card', 'wallet', 'bank_transfer'))
    OR (entry_type = 'collection_reversal'
        AND reverses_entry_id IS NOT NULL
        AND method IN ('cash', 'card', 'wallet', 'bank_transfer'))
    OR (entry_type = 'opening_balance' AND invoice_id IS NULL AND return_id IS NULL)
);
ALTER TABLE customer_ledger_entries DROP CONSTRAINT IF EXISTS chk_ledger_entry_sign;
ALTER TABLE customer_ledger_entries ADD CONSTRAINT chk_ledger_entry_sign CHECK (
    (entry_type = 'credit_sale' AND amount > 0)
    OR (entry_type IN ('collection', 'return_relief') AND amount < 0)
    OR (entry_type = 'collection_reversal' AND amount > 0)
    OR (entry_type = 'opening_balance' AND amount <> 0)
);
ALTER TABLE customer_ledger_entries DROP CONSTRAINT IF EXISTS chk_ledger_entry_type;
ALTER TABLE customer_ledger_entries ADD CONSTRAINT chk_ledger_entry_type CHECK (
    entry_type IN ('credit_sale', 'collection', 'return_relief', 'opening_balance',
                   'collection_reversal')
);
ALTER TABLE customer_store_credit_entries DROP CONSTRAINT IF EXISTS chk_store_credit_shape;
ALTER TABLE customer_store_credit_entries ADD CONSTRAINT chk_store_credit_shape CHECK (
    (entry_type = 'issue' AND amount > 0 AND return_id IS NOT NULL)
    OR (entry_type = 'spend' AND amount < 0 AND invoice_id IS NOT NULL)
);
ALTER TABLE customer_store_credit_entries DROP CONSTRAINT IF EXISTS chk_store_credit_type;
ALTER TABLE customer_store_credit_entries ADD CONSTRAINT chk_store_credit_type CHECK (
    entry_type IN ('issue', 'spend')
);
DROP INDEX IF EXISTS idx_customers_merged_into;
ALTER TABLE customers DROP CONSTRAINT IF EXISTS chk_customer_merged_into_other;
ALTER TABLE customers DROP COLUMN IF EXISTS merge_reason;
ALTER TABLE customers DROP COLUMN IF EXISTS merged_at;
ALTER TABLE customers DROP COLUMN IF EXISTS merged_into_id;
