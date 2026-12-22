-- 20261222130000_customer_profile.sql
-- The customer profile page (22 Dec 2026) needs three things the schema did not hold.
--
-- 1. A way to FIND a customer by national ID. The number itself is encrypted with a random
--    nonce per row (security/crypto.py), so no index can match it and a search would have to
--    decrypt every customer on every keystroke. `national_id_lookup_hash` is a keyed digest
--    (HMAC-SHA256, context-bound) written in the same transaction as the ciphertext: equality
--    search without a plaintext column, and useless to anyone holding only the database.
--    NULL for rows written before this migration until the backfill runs
--    (apps/api/scripts/backfill_national_id_hash.py).
--
-- 2. Allergies and chronic conditions. Neither existed anywhere in the schema. They are health
--    data about a person, so they hang off `customers` (the account) and are DELETED when the
--    subject is erased - unlike invoices, which the tax law keeps.
--
-- 3. Duplicate detection needs a cheap, exact phone match. `idx_data_subjects_phone` already
--    exists; it is not unique on purpose (two family members share a landline), so the check is
--    an application decision that shows the candidate and asks, not a constraint that refuses.

ALTER TABLE data_subjects
    ADD COLUMN IF NOT EXISTS national_id_lookup_hash VARCHAR(64);

COMMENT ON COLUMN data_subjects.national_id_lookup_hash IS
    'HMAC-SHA256 of the national ID under the device field key (customers.national_id.lookup). '
    'Equality search only; NULL when no national ID is recorded or before the backfill.';

-- One person, one account. Partial: customers without an ID, and soft-deleted rows, do not
-- collide. The application raises the readable error; this index is the guarantee underneath it.
CREATE UNIQUE INDEX IF NOT EXISTS uq_data_subjects_national_id_hash
    ON data_subjects (national_id_lookup_hash)
    WHERE national_id_lookup_hash IS NOT NULL AND is_deleted = FALSE;

CREATE TABLE IF NOT EXISTS customer_clinical_flags (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    branch_id   UUID NOT NULL REFERENCES branches(id),
    customer_id UUID NOT NULL REFERENCES customers(id),
    kind        VARCHAR(16) NOT NULL,
    label       VARCHAR(160) NOT NULL,
    severity    VARCHAR(12),
    note        VARCHAR(500),

    is_deleted   BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version BIGINT NOT NULL DEFAULT 0,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by   UUID REFERENCES users(id),
    updated_by   UUID REFERENCES users(id),

    CONSTRAINT chk_clinical_flag_kind CHECK (kind IN ('allergy', 'condition')),
    CONSTRAINT chk_clinical_flag_severity CHECK (
        severity IS NULL
        OR (kind = 'allergy' AND severity IN ('mild', 'moderate', 'severe'))
    ),
    CONSTRAINT chk_clinical_flag_label CHECK (length(btrim(label)) > 0)
);

CREATE INDEX IF NOT EXISTS idx_clinical_flags_customer
    ON customer_clinical_flags (customer_id, kind, created_at)
    WHERE is_deleted = FALSE;

CREATE TRIGGER trg_clinical_flags_touch
    BEFORE UPDATE ON customer_clinical_flags
    FOR EACH ROW EXECUTE FUNCTION touch_row();

-- TWO COMPOSITE INDEXES THE PROFILE READ NEEDS, found by reading the plans rather than the
-- code: the page reads one customer's invoices newest-first (a customer-only index still
-- sorts every row it finds), and it finds returns by customer OR through the original invoice
-- (there was no index on returns.customer_id at all, so that half was a sequential scan of
-- every credit note the pharmacy has ever issued).
CREATE INDEX IF NOT EXISTS idx_invoices_customer_day
    ON invoices (customer_id, created_at DESC)
    WHERE customer_id IS NOT NULL AND is_deleted = FALSE;

CREATE INDEX IF NOT EXISTS idx_returns_customer_day
    ON returns (customer_id, created_at DESC)
    WHERE customer_id IS NOT NULL AND is_deleted = FALSE;
