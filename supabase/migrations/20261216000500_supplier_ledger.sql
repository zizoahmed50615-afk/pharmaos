-- 20261216000500_supplier_ledger.sql
--
-- What the pharmacy owes its distributors. There was no supplier ledger at all,
-- which meant purchase receiving created stock without creating a payable: the
-- product believed the stock arrived for free, and a pharmacy switching over had
-- nowhere to put debts it has carried for years.
--
-- MIRRORED, NOT POLYMORPHIC. A separate table with supplier_id rather than a
-- party_type column on the customer ledger: the foreign keys stay clean, the
-- entry types genuinely differ (purchase_invoice / supplier_payment /
-- opening_balance against credit_sale / collection / return_relief), and a
-- polymorphic table would make every query carry a discriminator for a benefit
-- nobody uses.
--
-- Same property as the customer side, deliberately: a signed amount where the
-- running balance is SUM(amount) for ever. Positive = we owe the supplier.

CREATE TABLE IF NOT EXISTS supplier_ledger_entries (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    branch_id       UUID NOT NULL REFERENCES branches(id),
    supplier_id     UUID NOT NULL REFERENCES suppliers(id),
    entry_type      VARCHAR(24) NOT NULL,
    amount          DECIMAL(14,2) NOT NULL,        -- signed: + we owe, - we paid
    purchase_order_id UUID REFERENCES purchase_orders(id),
    method          VARCHAR(20),                   -- supplier_payment: cash | bank | cheque
    note            VARCHAR(200),

    is_deleted      BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version    BIGINT NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by      UUID REFERENCES users(id),
    updated_by      UUID REFERENCES users(id),

    CONSTRAINT chk_supplier_ledger_entry_type CHECK (
        entry_type IN ('purchase_invoice', 'supplier_payment', 'opening_balance')
    ),
    -- A supplier in credit (we paid ahead) is real and must be storable, which
    -- is why opening_balance is signed either way rather than forced positive.
    CONSTRAINT chk_supplier_ledger_entry_sign CHECK (
        (entry_type = 'purchase_invoice' AND amount > 0)
        OR (entry_type = 'supplier_payment' AND amount < 0)
        OR (entry_type = 'opening_balance' AND amount <> 0)
    ),
    CONSTRAINT chk_supplier_ledger_entry_source CHECK (
        (entry_type = 'purchase_invoice' AND purchase_order_id IS NOT NULL)
        OR (entry_type = 'supplier_payment' AND method IN ('cash', 'bank', 'cheque'))
        OR (entry_type = 'opening_balance' AND purchase_order_id IS NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_supplier_ledger_supplier
    ON supplier_ledger_entries(supplier_id, created_at DESC)
    WHERE NOT is_deleted;
