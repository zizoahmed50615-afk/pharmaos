-- 20261230005000 — a supplier payment records which order it settles
--
-- THE DEFECT THIS CLOSES. A payment was recorded against the SUPPLIER with no
-- allocation at all: `supplier_ledger_entries.purchase_order_id` is written for
-- invoices only, and the per-order "settled" figure was recomputed at read time
-- by pooling every `supplier_payment` entry of that supplier and applying it
-- oldest-debt-first (services/purchase_service.py, attach_settlement). Because
-- that pool carried no branch predicate, a payment taken in branch A reduced the
-- outstanding shown on branch B's order, while branch A's own invoice could still
-- read unpaid because branch B held the older debt. Two readers of one ledger
-- could disagree, and neither figure was something a person had asserted.
--
-- THE DECISION (owner, 24 Dec): the supplier account stays CHAIN-WIDE — an
-- Egyptian chain buys from a distributor on one account and receives into
-- branches — but chain-wide is not the same as unpredicated. Every payment now
-- names the orders it settles, so a per-order figure is a fact rather than a rule.
--
-- THE RULE THAT FOLLOWS, and it is the reason this table stores two branches: the
-- automatic oldest-debt pass may allocate only WITHIN the paying branch. Anything
-- that crosses a branch must be named by the person taking the money. A branch B
-- invoice is therefore never settled by a branch A payment because of an ordering
-- rule nobody chose. `branch_id` (who paid) and `settling_branch_id` (whose order
-- was settled) are both stored so a cross-branch settlement is visible as one
-- rather than inferred by joining two tables and hoping.
--
-- WHAT THIS TABLE IS NOT. It does not move money. `supplier_ledger_entries` stays
-- the truth about the balance; these rows only explain it, exactly as
-- `customer_payment_allocations` does for collections (20261222000400).

CREATE TABLE supplier_payment_allocations (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    -- Who paid. Derived by the trigger below from the payment entry, never passed in.
    branch_id           UUID NOT NULL REFERENCES branches(id),
    -- Whose order was settled. Derived from the purchase order, never passed in.
    settling_branch_id  UUID NOT NULL REFERENCES branches(id),
    payment_entry_id    UUID NOT NULL REFERENCES supplier_ledger_entries(id),
    purchase_order_id   UUID NOT NULL REFERENCES purchase_orders(id),
    amount              DECIMAL(14, 2) NOT NULL,

    is_deleted          BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version        BIGINT NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by          UUID REFERENCES users(id),
    updated_by          UUID REFERENCES users(id),

    CONSTRAINT chk_supplier_allocation_positive CHECK (amount > 0),
    -- One payment applies to an order at most once: a second row for the same pair
    -- would be a double count with no way to tell which one was meant.
    CONSTRAINT uq_supplier_allocation_payment_order UNIQUE (payment_entry_id, purchase_order_id)
);

CREATE INDEX ix_supplier_allocations_payment
    ON supplier_payment_allocations (payment_entry_id);
CREATE INDEX ix_supplier_allocations_order
    ON supplier_payment_allocations (purchase_order_id);
CREATE INDEX ix_supplier_allocations_settling_branch
    ON supplier_payment_allocations (settling_branch_id);

-- THE BRANCH COLUMNS ARE DERIVED, AND THIS TRIGGER IS WHAT MAKES THEM TRUE.
-- A denormalised copy that the application passes in is a copy that can be wrong,
-- and a wrong `settling_branch_id` is exactly what would hide a cross-branch
-- settlement. The trigger overwrites both from their parents on every insert and
-- refuses an allocation that hangs off anything but a payment: an allocation
-- against an invoice entry would double-count the debt it claims to settle.
CREATE OR REPLACE FUNCTION derive_supplier_allocation_branches() RETURNS trigger AS $$
DECLARE
    entry_branch  UUID;
    entry_type    VARCHAR(24);
    order_branch  UUID;
BEGIN
    SELECT e.branch_id, e.entry_type
      INTO entry_branch, entry_type
      FROM supplier_ledger_entries e
     WHERE e.id = NEW.payment_entry_id;

    IF entry_branch IS NULL THEN
        RAISE EXCEPTION 'supplier_payment_allocations: no ledger entry %', NEW.payment_entry_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF entry_type <> 'supplier_payment' THEN
        RAISE EXCEPTION
            'supplier_payment_allocations: entry % is a %, and only a supplier_payment allocates',
            NEW.payment_entry_id, entry_type
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT po.branch_id INTO order_branch
      FROM purchase_orders po
     WHERE po.id = NEW.purchase_order_id;

    IF order_branch IS NULL THEN
        RAISE EXCEPTION 'supplier_payment_allocations: no purchase order %', NEW.purchase_order_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;

    NEW.branch_id := entry_branch;
    NEW.settling_branch_id := order_branch;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
-- PINNED, because a trigger body that resolves its tables through the caller's path
-- breaks the moment something runs with an empty search_path - which this repository
-- tests for (test_function_dependencies::test_every_trigger_body_resolves_when_a_row_
-- actually_arrives, and 20261210001700 pins the older functions the same way).
SET search_path = public, pg_temp;

CREATE TRIGGER trg_supplier_allocation_branches
    BEFORE INSERT ON supplier_payment_allocations
    FOR EACH ROW EXECUTE FUNCTION derive_supplier_allocation_branches();

-- Append-only, the same two layers the other money tables use. No touch trigger:
-- an append-only row never updates, so a touch trigger here would be dead code
-- (customer_payment_allocations carries both, which is a wart rather than a rule).
CREATE OR REPLACE FUNCTION forbid_supplier_allocation_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'supplier_payment_allocations is append-only';
END;
$$ LANGUAGE plpgsql
SET search_path = public, pg_temp;

CREATE TRIGGER trg_supplier_allocations_no_update
    BEFORE UPDATE ON supplier_payment_allocations
    FOR EACH ROW EXECUTE FUNCTION forbid_supplier_allocation_mutation();
CREATE TRIGGER trg_supplier_allocations_no_delete
    BEFORE DELETE ON supplier_payment_allocations
    FOR EACH ROW EXECUTE FUNCTION forbid_supplier_allocation_mutation();

-- NO BACKFILL. A payment recorded before this has no rows and is labelled as
-- allocated by rule at read time. Inventing rows for it would invent an assertion
-- nobody made, which is worse than a labelled approximation.
