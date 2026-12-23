-- 20261223000500 — cancelling an invoice: its own document, and the invoice never edited
--
-- WHY. `invoices.status` has accepted 'cancelled' since the first schema and the update guard
-- (20261212000400) explicitly allows `completed -> cancelled`; the permission `sales.cancel` has
-- been seeded since the permission matrix was written; and NOTHING in the tree could cancel an
-- invoice. `invoice.cancelled` was a registered audit action with no call site. So the product had
-- a status it never set, a permission that gated nothing, and no answer to "who cancelled this,
-- why, and who allowed it" — which is exactly what section 4B.4 of the specification asks the
-- employee page to show.
--
-- THE SHAPE, and why the record is a table rather than columns on the invoice:
-- the tree's rule is that an issued invoice is frozen — `forbid_financial_update` lets only
-- status, customer_id, created_at and bookkeeping move. That rule is right: the amounts, the lines
-- and the seller are what the customer and the tax authority hold. So a cancellation does exactly
-- what the rule allows on the invoice (`status = 'cancelled'`) and writes everything that happened
-- into ITS OWN append-only row here. The invoice keeps being the sale it was; this table says the
-- sale was undone, by whom, why, and on whose authority.
--
-- SEPARATION OF DUTIES IS ENFORCED BY THE DATABASE, not by the service. The seller of an invoice
-- may not be the approver of its cancellation — a person who can erase their own sale can hide a
-- cash difference — and a trigger reads the invoice's seller on INSERT, so no future caller can
-- bypass the rule by forgetting it.
--
-- WHAT A CANCELLATION IS NOT: a return. A return is a credit note for goods that came back, with
-- its own number and its own ETA document. An invoice that already has a credit note, or was paid
-- on credit or with store credit, is corrected through that flow; the service refuses those cases
-- and names the document to use.

CREATE TABLE IF NOT EXISTS invoice_cancellations (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    branch_id     UUID NOT NULL REFERENCES branches(id),
    -- One cancellation per invoice: a second row would be a second refund with no way to tell
    -- which one was meant. The unique constraint is the whole guard.
    invoice_id    UUID NOT NULL UNIQUE REFERENCES invoices(id),
    reason        TEXT NOT NULL,
    -- What was undone, frozen here: the invoice's amounts are immutable, so a report that reads
    -- this table after a later correction still says what the cancellation actually reversed.
    total         DECIMAL(12, 2) NOT NULL,
    currency_code CHAR(3) NOT NULL REFERENCES currencies(code),
    cancelled_by  UUID NOT NULL REFERENCES users(id),
    cancelled_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    approved_by   UUID NOT NULL REFERENCES users(id),

    is_deleted    BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version  BIGINT NOT NULL DEFAULT 0,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by    UUID REFERENCES users(id),
    updated_by    UUID REFERENCES users(id),

    CONSTRAINT ck_invoice_cancellation_reason CHECK (length(btrim(reason)) >= 3)
);

COMMENT ON TABLE invoice_cancellations IS
    'A sale that was undone: who, when, why, and who approved it. Append-only. The invoice row '
    'only ever moves to status = ''cancelled''; the amounts and lines stay frozen.';
COMMENT ON COLUMN invoice_cancellations.approved_by IS
    'Who authorized the cancellation: the performer when they did not sell the invoice, otherwise '
    'a second holder of sales.cancel. Never the seller — enforced by '
    'trg_invoice_cancellation_not_self_approved.';

CREATE TRIGGER trg_invoice_cancellations_touch BEFORE UPDATE ON invoice_cancellations
    FOR EACH ROW EXECUTE FUNCTION touch_row();

-- The employee page reads "the cancellations this person performed / approved".
CREATE INDEX IF NOT EXISTS ix_invoice_cancellations_by
    ON invoice_cancellations (cancelled_by, cancelled_at DESC);
CREATE INDEX IF NOT EXISTS ix_invoice_cancellations_approved
    ON invoice_cancellations (approved_by, cancelled_at DESC);

-- ============================================================================
-- Append-only, like every other record of money.
-- ============================================================================
CREATE OR REPLACE FUNCTION forbid_invoice_cancellation_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'invoice_cancellations is append-only';
END;
$$;

CREATE TRIGGER trg_invoice_cancellations_immutable
    BEFORE UPDATE OR DELETE ON invoice_cancellations
    FOR EACH ROW EXECUTE FUNCTION forbid_invoice_cancellation_mutation();

CREATE TRIGGER trg_invoice_cancellations_no_truncate
    BEFORE TRUNCATE ON invoice_cancellations
    FOR EACH STATEMENT EXECUTE FUNCTION forbid_invoice_cancellation_mutation();

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT ON invoice_cancellations TO app_user;
        REVOKE UPDATE, DELETE, TRUNCATE ON invoice_cancellations FROM app_user;
    END IF;
END;
$$;

-- ============================================================================
-- Separation of duties, in the database. The seller may not approve the cancellation of their own
-- sale; the approver must be a live account; and the branch of the cancellation is the invoice's.
-- ============================================================================
CREATE OR REPLACE FUNCTION assert_invoice_cancellation_is_sound()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    seller     UUID;
    inv_branch UUID;
    approver_active BOOLEAN;
BEGIN
    SELECT created_by, branch_id INTO seller, inv_branch FROM invoices WHERE id = NEW.invoice_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'invoice % does not exist', NEW.invoice_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF NEW.branch_id <> inv_branch THEN
        RAISE EXCEPTION
            'cancellation of invoice % names branch %, but the invoice belongs to branch %',
            NEW.invoice_id, NEW.branch_id, inv_branch
            USING ERRCODE = 'check_violation';
    END IF;
    IF seller IS NOT NULL AND NEW.approved_by = seller THEN
        RAISE EXCEPTION
            'the seller of invoice % cannot approve its cancellation: a person who can erase '
            'their own sale can hide a cash difference', NEW.invoice_id
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT is_active INTO approver_active FROM users WHERE id = NEW.approved_by;
    IF approver_active IS NOT TRUE THEN
        RAISE EXCEPTION 'the approver of a cancellation must be an active account'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_invoice_cancellation_not_self_approved
    BEFORE INSERT ON invoice_cancellations
    FOR EACH ROW EXECUTE FUNCTION assert_invoice_cancellation_is_sound();

-- ============================================================================
-- Stock that comes back from a cancellation is its own movement type. Recording it as
-- 'adjustment' would put a document-driven correction in the bucket the inventory report calls "a
-- counted correction"; the two are different facts.
-- ============================================================================
ALTER TABLE stock_movements DROP CONSTRAINT IF EXISTS chk_movement_type;
ALTER TABLE stock_movements
    ADD CONSTRAINT chk_movement_type CHECK (
        movement_type IN (
            'purchase_in', 'sale_out', 'return_in', 'return_out',
            'adjustment', 'quarantine', 'expiry_writeoff', 'transfer_in', 'transfer_out',
            'sale_cancelled'
        )
    );

-- ============================================================================
-- The e-receipt queue. A cancelled sale must not be reported to the tax authority afterwards, so
-- the queue row is retired with its own word. 'rejected' would be a lie (the authority rejected
-- nothing) and deleting the row would lose the fact that a receipt was built for a document that
-- was then cancelled.
-- ============================================================================
ALTER TABLE ereceipt_queue DROP CONSTRAINT IF EXISTS chk_ereceipt_status;
ALTER TABLE ereceipt_queue
    ADD CONSTRAINT chk_ereceipt_status CHECK (status IN (
        'pending', 'building', 'signed', 'submitting',
        'submitted', 'accepted', 'validated', 'invalid', 'rejected', 'failed', 'held',
        'cancelled'
    ));
