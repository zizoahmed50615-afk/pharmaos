-- 20261222000500_collection_reversal_down.sql
--
-- WHAT IS LOST BY REVERTING THIS. The only way the system has to undo a collection. A collection is
-- a negative ledger entry plus a payment row, and after this runs there is no entry type that
-- represents "this collection was undone": the debt cannot be put back by a movement of its own. The
-- correction then has no shape the database accepts, which leaves editing or deleting the original
-- collection as the only way to fix a mistake - exactly what the specification forbids, and exactly
-- the shape that makes a financial history unreadable. The one-reversal-per-collection index goes
-- with it, so even a caller that writes its own reversal by hand loses the database's guarantee that
-- a collection cannot be reversed twice.
--
-- REVERSALS ALREADY WRITTEN STOP THE ROLLBACK. A 'collection_reversal' row cannot be represented
-- after this migration: the type leaves the CHECK list and the column that says what it reverses is
-- dropped. The file therefore refuses while any exist and names the count, rather than dropping a
-- movement that somebody made deliberately. On a device that never reversed a collection - the
-- normal case - it runs clean.
--
-- THE CONSTRAINTS GO BEFORE THE COLUMN. chk_ledger_entry_source names reverses_entry_id; dropping the
-- column first would fail on the constraint rather than the other way round. The forms restored here
-- are the ones 20261222000300 left: this file's down runs BEFORE 000300's down in reverse order, and
-- 000300's down is what puts back the pre-000300 form with no wallet or bank_transfer in it.

DO $$
DECLARE
    reversals INTEGER;
BEGIN
    SELECT count(*) INTO reversals
      FROM customer_ledger_entries
     WHERE entry_type = 'collection_reversal';
    IF reversals > 0 THEN
        RAISE EXCEPTION
            '% collection reversal(s) are recorded. Reverting this migration cannot represent them: '
            'the entry type leaves the CHECK list and the column naming what each one reverses is '
            'dropped. Resolve or export them first.', reversals
            USING ERRCODE = 'check_violation';
    END IF;
END $$;

DROP INDEX IF EXISTS uq_ledger_one_reversal;

ALTER TABLE customer_ledger_entries DROP CONSTRAINT IF EXISTS chk_ledger_entry_source;
ALTER TABLE customer_ledger_entries ADD CONSTRAINT chk_ledger_entry_source
    CHECK (
        (entry_type = 'credit_sale' AND invoice_id IS NOT NULL)
        OR (entry_type = 'return_relief' AND invoice_id IS NOT NULL AND return_id IS NOT NULL)
        OR (entry_type = 'collection'
            AND method IN ('cash', 'card', 'wallet', 'bank_transfer'))
        OR (entry_type = 'opening_balance' AND invoice_id IS NULL AND return_id IS NULL)
    );

ALTER TABLE customer_ledger_entries DROP CONSTRAINT IF EXISTS chk_ledger_entry_sign;
ALTER TABLE customer_ledger_entries ADD CONSTRAINT chk_ledger_entry_sign
    CHECK (
        (entry_type = 'credit_sale' AND amount > 0)
        OR (entry_type IN ('collection', 'return_relief') AND amount < 0)
        OR (entry_type = 'opening_balance' AND amount <> 0)
    );

ALTER TABLE customer_ledger_entries DROP CONSTRAINT IF EXISTS chk_ledger_entry_type;
ALTER TABLE customer_ledger_entries ADD CONSTRAINT chk_ledger_entry_type
    CHECK (entry_type IN ('credit_sale', 'collection', 'return_relief', 'opening_balance'));

ALTER TABLE customer_ledger_entries DROP COLUMN IF EXISTS reverses_entry_id;
