-- 20261230007000 — the customer side's reversal reason gets its own column
--
-- WHY. 20261222000500 gave a collection reversal a required reason and stored it in
-- `note`. That made the reason a fact of free text: unqueryable, indistinguishable from
-- any other note, and invisible to anything that wants to report why money went back.
-- The supplier side (20261230006000) gives the same fact its own column, and two
-- ledgers keeping one fact two ways is how a third way gets invented later.
--
-- THE BACKFILL IS THE DELICATE PART. customer_ledger_entries is append-only - a
-- BEFORE UPDATE trigger refuses every write - so the copy runs inside the documented
-- window: USER triggers off, UPDATE, triggers back on, all inside the migration's own
-- transaction. ALTER TABLE takes ACCESS EXCLUSIVE and holds it to commit, so no second
-- connection can write a ledger row while the window is open. This is the same pattern
-- 20261221000600 documents for the supplier ledger and 20261221000800 uses for
-- business_day.
--
-- NO ROW LOSES ITS REASON. The backfill only fills rows where the reason is missing and
-- `note` has something. If any reversal row still has nothing afterwards - a row written
-- by some path that bypassed the service - the constraint is added NOT VALID: it
-- enforces every new write immediately, and the old rows are reported rather than
-- silently blocking the migration or being given an invented reason.

ALTER TABLE customer_ledger_entries
    ADD COLUMN IF NOT EXISTS reversal_reason VARCHAR(200);

ALTER TABLE customer_ledger_entries DISABLE TRIGGER USER;
UPDATE customer_ledger_entries
   SET reversal_reason = left(btrim(note), 200)
 WHERE entry_type = 'collection_reversal'
   AND reversal_reason IS NULL
   AND note IS NOT NULL
   AND length(btrim(note)) >= 3;
ALTER TABLE customer_ledger_entries ENABLE TRIGGER USER;

DO $$
DECLARE
    unexplained INTEGER;
BEGIN
    SELECT count(*) INTO unexplained
      FROM customer_ledger_entries
     WHERE entry_type = 'collection_reversal'
       AND (reversal_reason IS NULL OR length(btrim(reversal_reason)) < 3);

    IF unexplained > 0 THEN
        RAISE WARNING
            '% collection_reversal row(s) have no reason in either column; the constraint is added '
            'NOT VALID, so every new reversal must state one while these stay as they are. Name them '
            'with: SELECT id, created_at FROM customer_ledger_entries WHERE entry_type = '
            '''collection_reversal'' AND reversal_reason IS NULL;', unexplained;
    END IF;
END $$;

-- Mandatory on a reversal, forbidden everywhere else, so the column has exactly one
-- meaning. NOT VALID only when the rows above could not be filled.
DO $$
DECLARE
    unexplained INTEGER;
BEGIN
    SELECT count(*) INTO unexplained
      FROM customer_ledger_entries
     WHERE entry_type = 'collection_reversal'
       AND (reversal_reason IS NULL OR length(btrim(reversal_reason)) < 3);

    IF unexplained > 0 THEN
        ALTER TABLE customer_ledger_entries
            ADD CONSTRAINT chk_customer_reversal_reason CHECK (
                (
                    entry_type = 'collection_reversal'
                    AND reversal_reason IS NOT NULL
                    AND length(btrim(reversal_reason)) >= 3
                )
                OR (entry_type <> 'collection_reversal' AND reversal_reason IS NULL)
            ) NOT VALID;
    ELSE
        ALTER TABLE customer_ledger_entries
            ADD CONSTRAINT chk_customer_reversal_reason CHECK (
                (
                    entry_type = 'collection_reversal'
                    AND reversal_reason IS NOT NULL
                    AND length(btrim(reversal_reason)) >= 3
                )
                OR (entry_type <> 'collection_reversal' AND reversal_reason IS NULL)
            );
    END IF;
END $$;

COMMENT ON COLUMN customer_ledger_entries.reversal_reason IS
    'Set only on entry_type collection_reversal, and mandatory there: why the money went back. Its own column rather than note (20261230007000), so it can be queried and reported.';
