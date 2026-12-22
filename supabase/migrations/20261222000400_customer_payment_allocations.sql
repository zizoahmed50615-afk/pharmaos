-- 20261222000400 — a collection records which invoices it settled
--
-- The spec asks for ONE payment distributed across several invoices. Until now a
-- collection was recorded against the customer and the per-invoice split was
-- recomputed at read time (oldest document first). That made the answer a rule
-- rather than a fact: two readers could disagree about which invoice a payment
-- settled, a reversal had nothing to put the debt back on, and a cashier could
-- not say "this 500 goes on these two invoices".
--
-- `customer_payment_allocations` records the split when the money is taken:
-- one row per (collection, invoice) with the amount applied. The ledger stays the
-- truth about the balance - this table explains it, it never adds to it.
--
-- Append-only like every other money table: a wrong allocation is corrected by
-- reversing the collection (which reverses its allocations with it), never by
-- editing a row. The invariant is held in the service and checked in the tests:
-- the allocations of a collection sum to exactly the collection's own amount, so
-- the per-invoice figures always add up to the balance they came from.

CREATE TABLE customer_payment_allocations (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    branch_id           UUID NOT NULL REFERENCES branches(id),
    collection_entry_id UUID NOT NULL REFERENCES customer_ledger_entries(id),
    invoice_id          UUID NOT NULL REFERENCES invoices(id),
    amount              DECIMAL(12, 2) NOT NULL,

    is_deleted          BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version        BIGINT NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by          UUID REFERENCES users(id),
    updated_by          UUID REFERENCES users(id),

    CONSTRAINT chk_allocation_positive CHECK (amount > 0),
    -- One collection applies to an invoice at most once: a second row for the same
    -- pair would be a double count with no way to tell which one was meant.
    CONSTRAINT uq_allocation_collection_invoice UNIQUE (collection_entry_id, invoice_id)
);

CREATE INDEX ix_allocations_collection ON customer_payment_allocations (collection_entry_id)
    WHERE NOT is_deleted;
CREATE INDEX ix_allocations_invoice ON customer_payment_allocations (invoice_id)
    WHERE NOT is_deleted;

CREATE TRIGGER trg_customer_payment_allocations_touch
    BEFORE UPDATE ON customer_payment_allocations
    FOR EACH ROW EXECUTE FUNCTION touch_row();

-- Append-only, the same two layers the other money tables use: a trigger for every
-- role, and no DELETE at all.
CREATE OR REPLACE FUNCTION forbid_allocation_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'customer_payment_allocations is append-only';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_allocations_no_update
    BEFORE UPDATE ON customer_payment_allocations
    FOR EACH ROW EXECUTE FUNCTION forbid_allocation_mutation();
CREATE TRIGGER trg_allocations_no_delete
    BEFORE DELETE ON customer_payment_allocations
    FOR EACH ROW EXECUTE FUNCTION forbid_allocation_mutation();
