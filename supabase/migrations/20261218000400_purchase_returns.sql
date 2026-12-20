-- 20261218000300_purchase_returns.sql
--
-- A pharmacy returns expired or damaged stock to its distributor, and that reduces
-- what it owes. Until now nothing could record it: supplier_ledger_entries allowed
-- purchase_invoice, supplier_payment and opening_balance, so the payable could only
-- grow and only a payment could bring it down. A pharmacy that hands a crate back
-- carried a debt it did not have, and nothing in the product disagreed.
--
-- TWO STRUCTURES, THE SAME SHAPE AS THE CUSTOMER SIDE:
--   purchase_returns       the document. draft -> posted | cancelled. A draft moves
--                          nothing: no stock, no money. Posting is the moment.
--   purchase_return_items  the lines, each against a real batch, so the units that
--                          leave are the units that were received.
--
-- AND ONE NEW LEDGER TYPE. 'purchase_return' is the mirror of the customer side's
-- 'return_relief': a negative amount, tied to the document that caused it, so the
-- payable stays SUM(amount) for ever and a return nets against it like any other
-- entry. The sign is enforced: a return can only reduce what we owe, and a return
-- larger than the outstanding debt leaves the supplier in credit, which is real and
-- must be storable (same reasoning as opening_balance).

CREATE TABLE IF NOT EXISTS purchase_returns (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    branch_id       UUID NOT NULL REFERENCES branches(id),
    supplier_id     UUID NOT NULL REFERENCES suppliers(id),
    -- The order the stock came in on, when the pharmacy knows it. A return does not
    -- need one: expired stock is often older than any order in this system.
    purchase_order_id UUID REFERENCES purchase_orders(id),
    status          VARCHAR(12) NOT NULL DEFAULT 'draft',
    return_date     DATE NOT NULL,
    reason          TEXT,
    currency_code   CHAR(3) NOT NULL REFERENCES currencies(code),
    total_amount    DECIMAL(14,2) NOT NULL DEFAULT 0,
    posted_at       TIMESTAMPTZ,
    posted_by       UUID REFERENCES users(id),
    cancelled_at    TIMESTAMPTZ,
    cancel_reason   TEXT,

    is_deleted      BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version    BIGINT NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by      UUID REFERENCES users(id),
    updated_by      UUID REFERENCES users(id),

    CONSTRAINT chk_purchase_returns_status CHECK (status IN ('draft', 'posted', 'cancelled')),
    CONSTRAINT chk_purchase_returns_amount CHECK (total_amount >= 0),
    -- A posted return names who posted it; a draft cannot. The columns cannot tell
    -- two stories about whether the money moved.
    CONSTRAINT chk_purchase_returns_posted CHECK (
        (status = 'posted' AND posted_at IS NOT NULL AND posted_by IS NOT NULL)
        OR (status <> 'posted' AND posted_at IS NULL AND posted_by IS NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_purchase_returns_branch
    ON purchase_returns (branch_id, return_date DESC)
    WHERE NOT is_deleted;
CREATE INDEX IF NOT EXISTS idx_purchase_returns_supplier
    ON purchase_returns (supplier_id, return_date DESC)
    WHERE NOT is_deleted;

CREATE TABLE IF NOT EXISTS purchase_return_items (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    purchase_return_id UUID NOT NULL REFERENCES purchase_returns(id),
    medication_id   UUID NOT NULL REFERENCES medications(id),
    batch_id        UUID NOT NULL REFERENCES medication_batches(id),
    quantity        DECIMAL(12,3) NOT NULL,          -- smallest unit
    unit_cost       DECIMAL(12,4) NOT NULL,
    amount          DECIMAL(14,2) NOT NULL,

    is_deleted      BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version    BIGINT NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by      UUID REFERENCES users(id),
    updated_by      UUID REFERENCES users(id),

    CONSTRAINT chk_purchase_return_items_quantity CHECK (quantity > 0),
    CONSTRAINT chk_purchase_return_items_cost CHECK (unit_cost >= 0),
    CONSTRAINT chk_purchase_return_items_amount CHECK (amount >= 0)
);

CREATE INDEX IF NOT EXISTS idx_purchase_return_items_return
    ON purchase_return_items (purchase_return_id)
    WHERE NOT is_deleted;

-- The ledger learns a fourth type, and the type carries its own sign and source.
ALTER TABLE supplier_ledger_entries
    ADD COLUMN IF NOT EXISTS purchase_return_id UUID REFERENCES purchase_returns(id);

ALTER TABLE supplier_ledger_entries
    DROP CONSTRAINT IF EXISTS chk_supplier_ledger_entry_type;

ALTER TABLE supplier_ledger_entries
    ADD CONSTRAINT chk_supplier_ledger_entry_type CHECK (
        entry_type IN ('purchase_invoice', 'supplier_payment', 'opening_balance', 'purchase_return')
    );

ALTER TABLE supplier_ledger_entries
    DROP CONSTRAINT IF EXISTS chk_supplier_ledger_entry_sign;

ALTER TABLE supplier_ledger_entries
    ADD CONSTRAINT chk_supplier_ledger_entry_sign CHECK (
        (entry_type = 'purchase_invoice' AND amount > 0)
        OR (entry_type = 'supplier_payment' AND amount < 0)
        OR (entry_type = 'opening_balance' AND amount <> 0)
        OR (entry_type = 'purchase_return' AND amount < 0)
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
    );

COMMENT ON TABLE purchase_returns IS
    'Stock going back to the distributor (20261218000300). Posting takes the units out of the batch and writes one negative supplier_ledger_entries row; a draft does neither.';
COMMENT ON COLUMN supplier_ledger_entries.purchase_return_id IS
    'Set only on entry_type purchase_return: the document that reduced the payable.';
