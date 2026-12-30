-- 20261230007000_customer_reversal_reason_down.sql
--
-- WHAT IS LOST BY REVERTING THIS. The reason a collection was reversed, for every
-- reversal written after this migration - the service stops putting the reason in
-- `note`, so for those rows the new column is the only place it exists. Rows that were
-- backfilled from `note` keep their reason there and lose nothing.
--
-- SO THE REFUSAL IS NARROW ON PURPOSE: it fires only when a reversal row has a reason
-- in the new column and nothing in `note`, which is exactly the set that would lose it.
-- Refusing on any reversal at all would be a down that can never run once the feature
-- has been used, and a down nobody can run is a down that gets edited by hand at the
-- worst moment.
--
-- The column is dropped; `note` is untouched, and the entries themselves are untouched.

DO $$
DECLARE
    only_in_new_column INTEGER;
BEGIN
    SELECT count(*) INTO only_in_new_column
      FROM customer_ledger_entries
     WHERE entry_type = 'collection_reversal'
       AND reversal_reason IS NOT NULL
       AND (note IS NULL OR btrim(note) = '');
    IF only_in_new_column > 0 THEN
        RAISE EXCEPTION
            '% collection_reversal row(s) carry their reason only in reversal_reason: dropping the '
            'column destroys the only record of why the money went back. Export them first - COPY '
            '(SELECT id, reversal_reason FROM customer_ledger_entries WHERE entry_type = '
            '''collection_reversal'' AND reversal_reason IS NOT NULL) TO ''customer_reversals.csv'' '
            'CSV HEADER - and re-run if that is the decision.', only_in_new_column
            USING ERRCODE = 'check_violation';
    END IF;
END $$;

ALTER TABLE customer_ledger_entries DROP CONSTRAINT IF EXISTS chk_customer_reversal_reason;
ALTER TABLE customer_ledger_entries DROP COLUMN IF EXISTS reversal_reason;
