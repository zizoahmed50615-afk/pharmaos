-- 20261217001100_document_number_counters.sql
-- What number has been issued, kept as a fact rather than re-derived from the table.
--
-- An invoice, a credit note and a purchase order are numbered per branch, per local
-- day: PREFIX-YYYYMMDD-NNNN. All three computed that number as count(*)+1 over the
-- day's rows, under a per-branch advisory lock. The lock kept two tills apart; the
-- count did not survive the table changing under it. Delete one invoice - a hard
-- delete, a restore that drops the tail of a day, a support fix - and the next sale
-- counts one fewer row, computes a number that already exists, is refused by
-- UNIQUE(branch_id, invoice_number), answers 409, and tells the till to retry. The
-- retry computes the same count and is refused the same way: a till that cannot sell
-- for the rest of the day.
--
-- A counter row cannot go backwards. It is seeded from the highest number the table
-- already holds on the first allocation of a day, so an existing device continues its
-- sequence instead of restarting at 0001, and the allocation itself is one
-- INSERT ... ON CONFLICT DO UPDATE ... RETURNING whose row lock serialises the tills.
--
-- The UNIQUE index on each document number stays exactly as it is: it is the backstop,
-- and `services/numbering.py` still handles it - by moving this counter past the rows
-- and trying once more, rather than by asking the cashier to press the button again.
CREATE TABLE IF NOT EXISTS document_number_counters (
    -- The branch the sequence belongs to. A pharmacy's day restarts per branch.
    branch_id   UUID NOT NULL REFERENCES branches(id),
    -- 'invoice' | 'return' | 'purchase_order'. Closed on purpose: the numbering
    -- module maps each kind to the table it seeds from, so a new kind is a code
    -- change and a migration, never a value somebody types.
    doc_type    VARCHAR(24) NOT NULL,
    -- The LOCAL day (the pharmacy's midnight, not UTC's) the sequence resets on.
    local_day   DATE NOT NULL,
    -- The last value issued. Never decreases; a gap is allowed (a rolled-back
    -- sale that already took a number leaves one), a repeat is not.
    last_value  INTEGER NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (branch_id, doc_type, local_day),
    CONSTRAINT document_number_counters_type_known
        CHECK (doc_type IN ('invoice', 'return', 'purchase_order')),
    CONSTRAINT document_number_counters_positive
        CHECK (last_value > 0)
);

COMMENT ON TABLE document_number_counters IS
    'The last document number issued per branch, kind and local day. The number a '
    'sale takes is allocated from here, not counted from the invoices table, so a '
    'deleted invoice can never make the next sale collide with an existing number.';

COMMENT ON COLUMN document_number_counters.last_value IS
    'Last value issued. Monotonic: it never goes down, so a number is never reissued.';
