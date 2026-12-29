-- 20261226000100_eda_dispense_log.sql
-- EDA dispense reporting: the branch's EPTTS location code, and a dispense log
-- that cannot lose a dispense.
--
-- Two additions, and one deliberate omission.
--
-- 1) settings.eda_location_code — the branch's EPTTS location code (a GLN:
--    13 digits). It is the one fact every dispense event needs and the tree had
--    nowhere to store: without it a dispense cannot be linked to a site, which
--    is the whole point of the national track-and-trace record.
--
--    Stored per BRANCH, because the code identifies a site (a GLN is assigned
--    to a location, not to a company), and one code may not name two sites:
--    uq_settings_eda_location_code is partial-unique over the non-null values.
--
--    The GS1 check digit is NOT enforced, and that is a decision, not an
--    oversight: EDA's own worked example in EDREX.NP.CIP.006 fails the GS1
--    check digit, so enforcing it would refuse the authority's own example.
--    Shape only (13 digits), plus an optional hyphen for readability.
--
-- 2) tt_dispense_log — one row per dispensed invoice line: how many units went
--    out, and how many of them carried a scanned pack serial.
--
--    This is the record that makes an unreportable dispense VISIBLE instead of
--    absent. Before it, `create_sale` enqueued track-and-trace events only when
--    the cashier passed serials, so a sale that dispensed a serialized pack
--    without scanning left no trace anywhere in the tree: nothing pending,
--    nothing failed, nothing to reconcile. A gap that leaves no row is the one
--    failure mode a queue cannot report on.
--
--    Rows are written inside the sale transaction, so the log is atomic with
--    the sale it describes (no sale without its dispense row, and no dispense
--    row without its sale).
--
-- NOT added: any dispense file in an EDA format. EDA's Phase-1 CSV
-- (EDREX:NP.CIP.004) covers commissioning and packing only and lists dispensing
-- among the event types outside its scope; its fixed header has no dispense
-- form. Dispensing is an EPCIS event (GL.CIP/PPMA.001 §11) reported through
-- EDA's own dashboard, mobile app and Desktop Pharmacy Agent. So this lane
-- builds no "EDA dispense CSV". The daily export it does add is PharmaOS's own
-- reconciliation record, and it says so in its own header. The reasoning and
-- the two open questions are written down in docs/eda-dispense-reporting.md.

-- DROPPED AT MERGE (26 Dec 2026): this tree already added settings.eda_location_code and its
-- partial unique index in an earlier migration, and this commit's copy of that hunk was the
-- duplicate. Adding it here failed the whole migration on a fresh database with
-- 'column "eda_location_code" of relation "settings" already exists', which is the merge telling
-- us the two versions cannot both be right. The rest of this migration (the dispense log) is
-- independent and is kept.

COMMENT ON COLUMN settings.eda_location_code IS
    'EPTTS location code (GLN, 13 digits) for this branch. Shape only: the GS1 '
    'check digit is deliberately not enforced (EDA''s own example fails it). '
    'NULL means unregistered — dispense events then stay pending, never reported.';

-- DROPPED AT MERGE: the index already exists from the earlier migration.

CREATE TABLE tt_dispense_log (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    branch_id        UUID NOT NULL REFERENCES branches(id),
    invoice_id       UUID NOT NULL REFERENCES invoices(id),
    invoice_item_id  UUID NOT NULL REFERENCES invoice_items(id),
    medication_id    UUID NOT NULL REFERENCES medications(id),
    batch_id         UUID REFERENCES medication_batches(id),
    packaging_id     UUID REFERENCES medication_packaging(id),
    -- Units dispensed, at the packaging level the line was SOLD at.
    quantity_dispensed INTEGER NOT NULL,
    -- Pack serials actually scanned and linked to this invoice for this batch.
    quantity_scanned INTEGER NOT NULL DEFAULT 0,
    -- True when the batch carries captured pack serials at all, i.e. this is an
    -- in-scope (serialized) pack. False means there is nothing to report.
    requires_serial  BOOLEAN NOT NULL DEFAULT FALSE,
    -- not_required | complete | partial | unscanned | review   (see the CHECK)
    status           VARCHAR(20) NOT NULL DEFAULT 'not_required',
    -- Why this row is not reportable, in words a pharmacist can act on.
    reason           TEXT,

    is_deleted       BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version     BIGINT NOT NULL DEFAULT 0,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by       UUID REFERENCES users(id),
    updated_by       UUID REFERENCES users(id),

    -- One row per invoice line: a re-run of the same sale cannot double-log it.
    CONSTRAINT uq_tt_dispense_log_item UNIQUE (invoice_item_id),
    CONSTRAINT chk_tt_dispense_log_status CHECK (
        status IN ('not_required', 'complete', 'partial', 'unscanned', 'review')
    ),
    CONSTRAINT chk_tt_dispense_log_quantities CHECK (
        quantity_dispensed >= 0 AND quantity_scanned >= 0
    )
);

CREATE TRIGGER trg_tt_dispense_log_touch BEFORE UPDATE ON tt_dispense_log
    FOR EACH ROW EXECUTE FUNCTION touch_row();

-- The pending view ("what is dispensed and not reportable") and the daily
-- reconciliation both scan one branch by day.
CREATE INDEX idx_tt_dispense_log_branch_day
    ON tt_dispense_log (branch_id, created_at)
    WHERE NOT is_deleted;

CREATE INDEX idx_tt_dispense_log_pending
    ON tt_dispense_log (branch_id, status)
    WHERE status IN ('partial', 'unscanned', 'review') AND NOT is_deleted;
