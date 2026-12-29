-- 20261229001500 — a cheque waits until it clears
--
-- Part 5, row 5.10 (third part): the cheques under collection. Until now `method = 'cheque'` wrote a
-- supplier_payment ledger row the moment the paper was handed over, so a post-dated cheque or one
-- still at the bank counted as money already paid: the payable fell, the ageing bucket emptied, and
-- the owner read a supplier as settled while the cheque was still in a drawer. If it bounced, the
-- only way back was to edit or delete a ledger row - which the ledger refuses, and should.
--
-- THE SHAPE, AND WHY IT IS A TABLE RATHER THAN A FLAG ON THE LEDGER ROW. A cheque has a life of its
-- own: it is received on one day, clears on another, and can come back unpaid on a third. The
-- ledger's rows are signed facts that are never edited (SUM(amount) is the balance, for ever), so the
-- cheque's state cannot live on one of them. This table holds the state; the ledger holds the money,
-- and only when there is money:
--
--   under_collection  recorded, nothing in the ledger, the payable is UNCHANGED.
--   cleared           the supplier_payment row is written here (ledger_entry_id) and the payable falls
--                     on the day it cleared, not the day the paper arrived.
--   bounced           under_collection -> bounced writes nothing (nothing was ever taken off);
--                     cleared -> bounced writes a REVERSING row (bounce_entry_id) and keeps both, so
--                     the record says the money left and came back rather than pretending it never did.
--
-- A NULL never stands in for a correction: status only moves forward, and the triggers below refuse a
-- row that goes back to under_collection, a row that loses a timestamp it had, and any DELETE at all.
--
-- WHAT THE PHARMACY SEES WHEN A CHEQUE IS OUT FOR A MONTH. Nothing moves. The payable stays exactly
-- where it was on the day the paper arrived - it is a debt until it is money - and the cheque sits on
-- the supplier's statement as a cheque under collection, with its number and its date, for as long as
-- it takes. It never appears as a debt that grew: the balance is the ledger's and this table adds
-- nothing to it. On the day it clears the balance falls by the cheque's amount, once, and the row
-- leaves the under-collection list in the same statement.

-- A PAYMENT THAT CAME BACK IS ITS OWN KIND OF ROW. `supplier_payment` is negative by constraint and
-- must stay so: it is money leaving. A bounce after clearing puts the money back, which is the
-- opposite sign, and calling it a payment would make the ledger's own vocabulary lie. So the ledger
-- gets a fifth entry type for exactly this case, and the cheque that owns it is named by
-- supplier_cheques.bounce_entry_id (unique, so one reversal per cheque).
-- The type column was VARCHAR(24), which 'supplier_payment_reversal' (25 characters) does not fit.
-- Widened rather than abbreviated: an entry type is read by people and by queries, and a truncated
-- kind would be a different kind.
ALTER TABLE supplier_ledger_entries
    ALTER COLUMN entry_type TYPE VARCHAR(32);

ALTER TABLE supplier_ledger_entries
    DROP CONSTRAINT IF EXISTS chk_supplier_ledger_entry_type;

ALTER TABLE supplier_ledger_entries
    ADD CONSTRAINT chk_supplier_ledger_entry_type CHECK (
        entry_type IN (
            'purchase_invoice', 'supplier_payment', 'opening_balance', 'purchase_return',
            'supplier_payment_reversal'
        )
    );

ALTER TABLE supplier_ledger_entries
    DROP CONSTRAINT IF EXISTS chk_supplier_ledger_entry_sign;

ALTER TABLE supplier_ledger_entries
    ADD CONSTRAINT chk_supplier_ledger_entry_sign CHECK (
        (entry_type = 'purchase_invoice' AND amount > 0)
        OR (entry_type = 'supplier_payment' AND amount < 0)
        OR (entry_type = 'opening_balance' AND amount <> 0)
        OR (entry_type = 'purchase_return' AND amount < 0)
        OR (entry_type = 'supplier_payment_reversal' AND amount > 0)
    );

ALTER TABLE supplier_ledger_entries
    DROP CONSTRAINT IF EXISTS chk_supplier_ledger_entry_source;

ALTER TABLE supplier_ledger_entries
    ADD CONSTRAINT chk_supplier_ledger_entry_source CHECK (
        (entry_type = 'purchase_invoice' AND purchase_order_id IS NOT NULL)
        OR (entry_type = 'supplier_payment' AND method IN ('cash', 'bank', 'cheque'))
        OR (entry_type = 'opening_balance' AND purchase_order_id IS NULL)
        OR (
            entry_type = 'purchase_return'
            AND purchase_return_id IS NOT NULL
            AND purchase_order_id IS NULL
        )
        OR (
            entry_type = 'supplier_payment_reversal'
            AND method = 'cheque'
            AND purchase_order_id IS NULL
        )
    );

CREATE TABLE IF NOT EXISTS supplier_cheques (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    branch_id           UUID NOT NULL REFERENCES branches(id),
    supplier_id         UUID NOT NULL REFERENCES suppliers(id),
    -- The number written on the paper. Unique per supplier per branch: two rows for one cheque is
    -- the same double-count the payment path spends its idempotency key on.
    cheque_number       VARCHAR(40) NOT NULL,
    note                VARCHAR(200),
    bank_name           VARCHAR(120),
    -- The date on the paper, when it was recorded. NULL means nobody wrote it down, which is a fact
    -- about the record and not a due date of today.
    due_date            DATE,
    amount              DECIMAL(14,2) NOT NULL,
    status              VARCHAR(20) NOT NULL DEFAULT 'under_collection',

    -- The money, when there is any. Both are ledger rows and both are kept: the payment that the
    -- clearing wrote, and the reversal that the bounce wrote.
    ledger_entry_id     UUID REFERENCES supplier_ledger_entries(id),
    bounce_entry_id     UUID REFERENCES supplier_ledger_entries(id),

    cleared_at          TIMESTAMPTZ,
    cleared_by          UUID REFERENCES users(id),
    bounced_at          TIMESTAMPTZ,
    bounced_by          UUID REFERENCES users(id),
    bounce_reason       VARCHAR(200),

    idempotency_key     VARCHAR(80),
    idempotency_fingerprint VARCHAR(64),

    sync_version        BIGINT NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by          UUID REFERENCES users(id),
    updated_by          UUID REFERENCES users(id),

    CONSTRAINT chk_supplier_cheques_amount CHECK (amount > 0),
    CONSTRAINT chk_supplier_cheques_status CHECK (
        status IN ('under_collection', 'cleared', 'bounced')
    ),
    -- Each state carries the evidence that it happened. A `cleared` row with no ledger row would be
    -- the claim without the money; a `bounced` row with no time would be a bounce nobody can date.
    CONSTRAINT chk_supplier_cheques_cleared CHECK (
        status <> 'cleared'
        OR (ledger_entry_id IS NOT NULL AND cleared_at IS NOT NULL)
    ),
    CONSTRAINT chk_supplier_cheques_bounced CHECK (
        status <> 'bounced' OR bounced_at IS NOT NULL
    ),
    -- A cheque that cleared and then came back keeps BOTH rows; one that never cleared has neither.
    CONSTRAINT chk_supplier_cheques_bounce_row CHECK (
        bounce_entry_id IS NULL OR status = 'bounced'
    ),
    CONSTRAINT uq_supplier_cheques_number UNIQUE (branch_id, supplier_id, cheque_number)
);

-- One ledger row is one cheque's money. Two cheques pointing at one payment row would double-count it.
CREATE UNIQUE INDEX IF NOT EXISTS uq_supplier_cheques_ledger_entry
    ON supplier_cheques (ledger_entry_id) WHERE ledger_entry_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_supplier_cheques_bounce_entry
    ON supplier_cheques (bounce_entry_id) WHERE bounce_entry_id IS NOT NULL;

-- The two reads this table exists for: what is still out (by supplier), and what cleared on a day.
CREATE INDEX IF NOT EXISTS idx_supplier_cheques_open
    ON supplier_cheques (branch_id, supplier_id) WHERE status = 'under_collection';
CREATE INDEX IF NOT EXISTS idx_supplier_cheques_cleared_at
    ON supplier_cheques (branch_id, cleared_at) WHERE cleared_at IS NOT NULL;

-- A RECORD, NOT A DRAFT. Rows are never deleted, status only moves forward, and a timestamp that was
-- written stays written. This is the database saying it, not a service that could forget.
CREATE OR REPLACE FUNCTION supplier_cheques_are_records() RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a supplier cheque is a record: it is never deleted (id %)', OLD.id;
    END IF;

    IF NEW.status <> OLD.status THEN
        IF OLD.status = 'cleared' AND NEW.status <> 'bounced' THEN
            RAISE EXCEPTION
                'a cleared cheque moves to bounced or nowhere: % -> % (id %)',
                OLD.status, NEW.status, OLD.id;
        END IF;
        IF OLD.status = 'bounced' THEN
            RAISE EXCEPTION 'a bounced cheque is final: it cannot become % (id %)', NEW.status, OLD.id;
        END IF;
    END IF;

    -- Clearing is a fact about the past: its money row and its time are not rewritten later.
    IF OLD.ledger_entry_id IS NOT NULL AND NEW.ledger_entry_id IS DISTINCT FROM OLD.ledger_entry_id THEN
        RAISE EXCEPTION 'the clearing ledger row of a cheque is not re-pointed (id %)', OLD.id;
    END IF;
    IF OLD.cleared_at IS NOT NULL AND NEW.cleared_at IS DISTINCT FROM OLD.cleared_at THEN
        RAISE EXCEPTION 'the clearing time of a cheque is not rewritten (id %)', OLD.id;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_supplier_cheques_are_records ON supplier_cheques;
CREATE TRIGGER trg_supplier_cheques_are_records
    BEFORE UPDATE OR DELETE ON supplier_cheques
    FOR EACH ROW EXECUTE FUNCTION supplier_cheques_are_records();
