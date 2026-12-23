-- 20261223001100 — a ledger entry records the order it was written in
--
-- WHY. `_ledger_rows` reads a customer's ledger "in the order it happened" and ordered it by
-- (business_day, created_at, id). `created_at` is server_default NOW(), which is the TRANSACTION's
-- start time, so every entry one request writes carries the same value to the microsecond and the
-- relative order of those entries came from a random uuid. The read is not decorative: the
-- oldest-first rule walks these rows to decide which document a collection settles, so the same
-- collection could settle two different invoices on two runs, and a ledger page could print in an
-- order that changed between prints.
--
-- A uuid tiebreak is enough to make a LIST stop disagreeing with itself - that is the order guard's
-- rule (tests/test_order_totality.py), and it stays. This column is the stronger fact the money rule
-- needs: the order the rows were actually written in, dense, from one sequence.
--
-- THE BACKFILL IS DETERMINISTIC AND STATED HERE, not left for a reader to guess: business_day, then
-- created_at, then the invoice number, then id. WHY THE INVOICE NUMBER IS IN THAT KEY: for rows that
-- never tied the order is identical to what the read produced before (business_day, created_at), and
-- for rows that did tie the previous order was a random uuid, so nothing that already had a stable
-- meaning gets a new one - the number only decides the order of rows that had none, and it puts two
-- entries for the same document in document order rather than in uuid order. No allocation a
-- pharmacy has already seen changes meaning when this migration runs.
--
-- The column is nullable until the backfill has run, then NOT NULL and unique: a second writer must
-- not be able to reuse a number, and the sequence is the only writer.

CREATE SEQUENCE IF NOT EXISTS customer_ledger_entries_seq AS BIGINT;

ALTER TABLE customer_ledger_entries ADD COLUMN IF NOT EXISTS seq BIGINT;

-- The money-row update guard (20261212001700) freezes every column of a ledger row, and a backfill
-- is exactly the case it does not cover. Off for this one statement, on immediately after.
ALTER TABLE customer_ledger_entries DISABLE TRIGGER USER;
WITH base AS (
    SELECT COALESCE(MAX(seq), 0) AS b FROM customer_ledger_entries
), ordered AS (
    SELECT e.id,
           ROW_NUMBER() OVER (
               ORDER BY e.business_day, e.created_at, i.invoice_number NULLS LAST, e.id
           ) AS rn
      FROM customer_ledger_entries e
      LEFT JOIN invoices i ON i.id = e.invoice_id
     WHERE e.seq IS NULL
)
UPDATE customer_ledger_entries e
   SET seq = o.rn + (SELECT b FROM base)
  FROM ordered o
 WHERE o.id = e.id;
ALTER TABLE customer_ledger_entries ENABLE TRIGGER USER;

-- The sequence starts after the highest number the backfill handed out, so a new entry can never
-- take a number an existing one already has.
SELECT setval(
    'customer_ledger_entries_seq',
    COALESCE((SELECT MAX(seq) FROM customer_ledger_entries), 0) + 1,
    false
);

ALTER TABLE customer_ledger_entries
    ALTER COLUMN seq SET DEFAULT nextval('customer_ledger_entries_seq');
ALTER TABLE customer_ledger_entries ALTER COLUMN seq SET NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS ux_customer_ledger_entries_seq
    ON customer_ledger_entries (seq);
