-- 20261217000700_pos_draft_invoice.sql
-- The cart the counter was building, kept on the server (POS draft invoice).
--
-- The defect this closes: the POS held its cart in component state, so a
-- refresh, a walk to another screen and back, a closed tab or a restarted
-- browser threw the sale away with a patient standing at the counter. The
-- device copy (localStorage) answers the reload; it cannot answer a different
-- machine, a wiped profile or a cashier who signs in at the next counter. So
-- the survivor is a row, and the device copy is only the fast one.
--
-- The identity is (till, branch), NOT the cashier. Two cashiers across a shift
-- change on one till is the normal case in a small Egyptian pharmacy, and a
-- draft that disappears because someone else logged in is the same defect with
-- a different trigger. The cashier is recorded as data on the row: the screen
-- has to be able to say whose cart it was ("draft from Mostafa, 14:20").
--
-- One live draft per till: `uq_pos_draft_invoice_till`. Parking several carts
-- side by side already exists (parked_sales) and is a different feature; a
-- second live row for one till would be a cart nobody can name.
--
-- The cart is stored as JSONB exactly as the POS built it, because restoring is
-- "give me that cart back", not a re-entry. It books nothing: no stock is
-- reserved, no money moves, no invoice exists. What it carries that the server
-- then re-checks on restore is the price the cashier was shown at pick time -
-- `unit_price` per line - so a restore can say what changed instead of ringing
-- yesterday's price with a confident total.
--
-- TTL 12 hours, measured from `last_modified_at`, not from creation: a cart
-- being worked on must not expire mid-sale. `expires_at` is written on every
-- save so the sweep and the restore path agree on one number without
-- recomputing it in two places.

CREATE TABLE pos_draft_invoices (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    -- The branch the till belongs to, denormalised on purpose: a draft read has
    -- to be able to say which branch's prices and stock it was priced against,
    -- and a till moved between branches must not inherit the old cart silently.
    branch_id         UUID NOT NULL REFERENCES branches(id),
    till_id           UUID NOT NULL REFERENCES tills(id),
    -- Who was at the counter when it was last touched. Data, never identity.
    cashier_id        UUID REFERENCES users(id),
    -- The name to show on the restore banner, snapshotted: the row has to be
    -- readable after that user is renamed or deactivated.
    cashier_name      VARCHAR(120) NOT NULL DEFAULT '',
    -- {"lines": [...]} exactly as the POS built it.
    cart              JSONB NOT NULL,
    line_count        INTEGER NOT NULL DEFAULT 0,
    currency_code     VARCHAR(3),
    -- TTL clock. Every save moves it; nothing else does.
    last_modified_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at        TIMESTAMPTZ NOT NULL,

    is_deleted        BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version      BIGINT NOT NULL DEFAULT 0,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by        UUID REFERENCES users(id),
    updated_by        UUID REFERENCES users(id),

    CONSTRAINT chk_pos_draft_lines CHECK (line_count >= 0),
    CONSTRAINT chk_pos_draft_cart_is_object CHECK (jsonb_typeof(cart) = 'object')
);

-- ONE draft per till. Partial, so a cleared draft leaves no row behind that
-- blocks the next sale on that counter.
CREATE UNIQUE INDEX uq_pos_draft_invoice_till
    ON pos_draft_invoices (till_id) WHERE NOT is_deleted;

-- The sweep reads what has expired; the restore path reads one till.
CREATE INDEX ix_pos_draft_invoice_expiry
    ON pos_draft_invoices (expires_at) WHERE NOT is_deleted;
CREATE INDEX ix_pos_draft_invoice_branch
    ON pos_draft_invoices (branch_id) WHERE NOT is_deleted;

CREATE TRIGGER trg_pos_draft_invoices_touch
    BEFORE UPDATE ON pos_draft_invoices
    FOR EACH ROW EXECUTE FUNCTION touch_row();
