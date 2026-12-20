-- 20261218000200_opening_balances.sql
--
-- The owner's rule (accepted 2026-12-14 23:50 EET with «خلاص ضيف كل حاجة بالصور»):
-- opening balances are a DRAFT until approved, then locked.
--
-- Today the cutover import posts opening balances straight into the ledger as real
-- entries, so a figure somebody typed at cutover is indistinguishable from a debt
-- the pharmacy actually has, and nothing can tell whether anyone ever looked at it.
--
-- THE DRAFT LIVES OUTSIDE THE LEDGER, on purpose. A status column on the ledger
-- rows would put a draft inside the one structure that is supposed to be a record
-- of what happened; then every report, statement and reconciliation has to remember
-- to filter it, and the first query that forgets shows a pharmacy a debt it does
-- not have. Here the ledger only ever holds posted facts, and "is it approved" is
-- answered by whether the entries exist.
--
-- THREE STATES, ONE OF THEM DERIVED:
--   draft      - a claim, replaceable, invisible to every balance a screen shows.
--   approved   - posted to the ledger in one transaction, with who approved it.
--   locked     - DERIVED, not stored: an approved balance is locked once the branch
--                posts its first real document on that side (a credit sale or a
--                collection for customers, a purchase invoice or a supplier payment
--                for suppliers). From then on the opening figure is the first term
--                of a running balance and changing it would rewrite every statement
--                that follows. A flag would need someone to set it at exactly the
--                right moment; the ledger already knows.
--
-- Rows posted BEFORE this table existed are neither draft nor approved. They are
-- locked, carry approved_by NULL, and are reported as 'predates_approval' so nobody
-- mistakes them for figures that passed a gate.

CREATE TABLE IF NOT EXISTS opening_balances (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    branch_id       UUID NOT NULL REFERENCES branches(id),
    side            VARCHAR(10) NOT NULL,
    status          VARCHAR(12) NOT NULL DEFAULT 'draft',
    version         INTEGER NOT NULL DEFAULT 1,
    currency_code   VARCHAR(3) NOT NULL,
    switch_date     DATE NOT NULL,
    -- The signed total of the claim (customer side: + they owe; supplier side:
    -- + we owe). Kept on the row so a screen can show it without walking the lines.
    total_amount    DECIMAL(14, 2) NOT NULL,
    -- The claim itself: [{"party_id": "...", "amount": "120.00"}, ...]. Replaced
    -- wholesale by the next draft and never queried per line - once approved, the
    -- ledger entries are the record and these are history.
    lines           JSONB NOT NULL DEFAULT '[]'::JSONB,
    note            TEXT,
    approved_by     UUID REFERENCES users(id),
    approved_at     TIMESTAMPTZ,
    -- Recorded rather than pretended away: a one-owner pharmacy is the pilot's
    -- shape, and a rule that needs a second person where there is none produces a
    -- bypass, not a second pair of eyes.
    self_approved   BOOLEAN NOT NULL DEFAULT FALSE,
    superseded_by   UUID REFERENCES opening_balances(id),
    reversed_at     TIMESTAMPTZ,
    reversal_reason TEXT,

    is_deleted      BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version    BIGINT NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by      UUID REFERENCES users(id),
    updated_by      UUID REFERENCES users(id),

    CONSTRAINT chk_opening_balances_side CHECK (side IN ('customer', 'supplier')),
    CONSTRAINT chk_opening_balances_status CHECK (status IN ('draft', 'approved', 'superseded')),
    -- A draft has no approver; an approved row cannot be missing one. The two
    -- columns cannot tell different stories about whether anyone signed.
    CONSTRAINT chk_opening_balances_approval CHECK (
        (status = 'draft' AND approved_by IS NULL AND approved_at IS NULL)
        OR (status IN ('approved', 'superseded') AND approved_by IS NOT NULL AND approved_at IS NOT NULL)
    ),
    CONSTRAINT chk_opening_balances_version CHECK (version >= 1)
);

-- One live row per branch and side. A draft and an approved row cannot coexist:
-- the approved one is the fact and the draft has nothing left to claim.
CREATE UNIQUE INDEX IF NOT EXISTS uq_opening_balances_live
    ON opening_balances (branch_id, side)
    WHERE NOT is_deleted AND status IN ('draft', 'approved');

CREATE INDEX IF NOT EXISTS idx_opening_balances_branch
    ON opening_balances (branch_id, side, created_at DESC)
    WHERE NOT is_deleted;

COMMENT ON TABLE opening_balances IS
    'Opening balances as a claim until approved (20261218000200). Drafts never reach the ledger; approval posts the entries; locked is derived from a later real document on the same side.';
COMMENT ON COLUMN opening_balances.status IS
    'draft | approved | superseded. "locked" is not stored: it is approved plus a later non-opening ledger entry on that side.';
