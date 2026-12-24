-- 20261220000400_pdpl_subject_rights.sql
-- PDPL subject rights: erasure, access, consent and a retention clock.
--
-- WHY THIS EXISTS. A patient can ask a pharmacy to forget them, and until today the product
-- could not answer. `delete_customer` sets is_deleted/is_active/updated_by and nothing else, so
-- the name, the phone and every prescription stay readable; prescriptions have no delete route;
-- and there is no consent row, no notice version, no retention clock and no record that an
-- erasure was ever performed. For a paid product in Egypt that is a launch item.
--
-- WHAT ERASURE MEANS HERE. A pharmacy cannot delete a dispensing record: the sale happened, the
-- batch left the shelf, and the tax authority may ask. So erasure is ANONYMISATION - the person
-- stops being identifiable and the record that the sale happened survives, attached to a
-- reference that no longer resolves to a person.
--
-- WHY THE IDENTIFIERS MOVE. `customers.name` and `customers.phone` were the person AND the row
-- every invoice points at. An erasure that only flags that row leaves the name on it, readable
-- by every screen, export, backup and report that already reads it. Severance means something
-- only when the identifiers live somewhere the transaction does not: they move to
-- `data_subjects`, the transactions keep pointing at `customers.id`, and `customers.subject_id`
-- joins the two. The customer API keeps returning `name`/`phone`, now read from the subject, so
-- no screen has to change to keep working.
--
-- THE TWO LEGAL QUESTIONS ARE DATA, NOT CODE. "Is a dispensing record sensitive personal data?"
-- and "does tax or dispensing-record law give a basis independent of consent?" are open with a
-- lawyer. The three mandated classes carry a NULL basis and NULL retention_days plus the
-- question in `legal_question`; an erasure event copies whatever the rules say when it runs. When
-- the lawyer answers, the answer changes the retention period and the basis written into future
-- erasure events. No migration, no code change, and nothing here assumes either answer.

-- ---------------------------------------------------------------------------
-- 1. The subject: every direct identifier, and a token that survives erasure.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS data_subjects (
    id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    -- 32 hex, no dashes. This is what a later request quotes when the person is already
    -- anonymised: it matches without naming anybody.
    subject_token               TEXT NOT NULL UNIQUE
                                DEFAULT replace(gen_random_uuid()::text, '-', ''),
    full_name                   TEXT,
    phone                       TEXT,
    address_line                TEXT,
    national_id_encrypted       BYTEA,   -- AES-256-GCM (service layer), context customers.national_id
    insurance_number_encrypted  BYTEA,   -- AES-256-GCM (service layer), context customers.insurance_number
    notes                       TEXT,
    status                      TEXT NOT NULL DEFAULT 'active',
    anonymised_at               TIMESTAMPTZ,

    is_deleted                  BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version                BIGINT NOT NULL DEFAULT 0,
    created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by                  UUID REFERENCES users(id),
    updated_by                  UUID REFERENCES users(id),

    CONSTRAINT data_subjects_status_known CHECK (status IN ('active', 'anonymised')),
    -- An anonymised row carries the stamp; a live one does not.
    CONSTRAINT data_subjects_anonymised_stamp CHECK ((status = 'anonymised') = (anonymised_at IS NOT NULL)),
    -- THE PROMISE, ENFORCED WHERE NO SERVICE CAN WALK AROUND IT. An anonymised subject holds no
    -- identifier at all. A service bug that clears the phone and forgets the national ID fails
    -- the write instead of leaving a half-erased person behind.
    CONSTRAINT data_subjects_anonymised_is_empty CHECK (
        status <> 'anonymised' OR (
            full_name IS NULL
            AND phone IS NULL
            AND address_line IS NULL
            AND national_id_encrypted IS NULL
            AND insurance_number_encrypted IS NULL
            AND notes IS NULL
        )
    ),
    -- And a live subject is a person with a name: a blank row is not a subject.
    CONSTRAINT data_subjects_active_has_name CHECK (
        status <> 'active' OR (full_name IS NOT NULL AND btrim(full_name) <> '')
    )
);

CREATE TRIGGER trg_data_subjects_touch BEFORE UPDATE ON data_subjects
    FOR EACH ROW EXECUTE FUNCTION touch_row();

-- The same Arabic-name search the customer list has today (trigram on the normalised name), plus
-- the phone lookup the counter makes.
CREATE INDEX IF NOT EXISTS idx_data_subjects_name_trgm ON data_subjects
    USING GIN (normalize_arabic(full_name) gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_data_subjects_phone ON data_subjects (phone)
    WHERE phone IS NOT NULL AND NOT is_deleted;

COMMENT ON TABLE data_subjects IS
    'One row per natural person the pharmacy holds data about. Every direct identifier lives here; transactions reference customers.id, never a name.';
COMMENT ON COLUMN data_subjects.subject_token IS
    'Opaque reference that survives erasure. Quoted on a later request instead of a name or a phone.';
COMMENT ON COLUMN data_subjects.status IS
    'active | anonymised. An anonymised row may hold no identifier - enforced by data_subjects_anonymised_is_empty.';

-- ---------------------------------------------------------------------------
-- 2. customers -> the account. Identifiers are copied across, then dropped.
-- ---------------------------------------------------------------------------

ALTER TABLE customers ADD COLUMN IF NOT EXISTS subject_id UUID REFERENCES data_subjects(id);

-- WHAT THIS DOES TO A DATABASE THAT ALREADY HAS CUSTOMERS. Every row in `customers` - soft
-- deleted ones included - gets exactly one subject, and the five identifier columns are copied
-- verbatim (the ciphertext is copied as bytes: it is encrypted under the same field contexts,
-- so it decrypts unchanged). The whole file runs in ONE transaction (`psql -1`), so a failure
-- anywhere leaves the database exactly as it was: there is no half-migrated state to clean up.
--
-- A ROW THAT CANNOT BECOME A SUBJECT IS A REFUSAL, NOT A GUESS. `data_subjects_active_has_name`
-- refuses an active subject with a blank name, and `customers.name` is NOT NULL but not
-- non-blank - so a customer whose name is '' or spaces would abort this migration. That is
-- deliberate: the alternatives are inventing a name or silently marking a live customer as
-- anonymised, and both would put a lie in the record. The check below names the count first,
-- so the operator sees how many rows need a name instead of reading a constraint error.
DO $$
DECLARE blanks INTEGER;
BEGIN
    SELECT COUNT(*) INTO blanks FROM customers WHERE btrim(coalesce(name, '')) = '';
    IF blanks > 0 THEN
        RAISE EXCEPTION
            'pdpl backfill refused: % customer row(s) have a blank name. Give them a name, or delete them, then re-run. Nothing has been changed.',
            blanks;
    END IF;
END $$;

-- One subject per existing customer, identifiers copied verbatim.
CREATE TEMP TABLE _subject_backfill ON COMMIT DROP AS
    SELECT
        c.id                          AS customer_id,
        gen_random_uuid()             AS subject_id,
        c.name                        AS full_name,
        c.phone                       AS phone,
        c.national_id_encrypted       AS national_id_encrypted,
        c.insurance_number_encrypted  AS insurance_number_encrypted,
        c.notes                       AS notes,
        c.created_at                  AS created_at,
        c.created_by                  AS created_by,
        c.updated_by                  AS updated_by
    FROM customers c;

INSERT INTO data_subjects (
    id, full_name, phone, national_id_encrypted, insurance_number_encrypted, notes,
    created_at, created_by, updated_by
)
SELECT
    subject_id, full_name, phone, national_id_encrypted, insurance_number_encrypted, notes,
    created_at, created_by, updated_by
FROM _subject_backfill;

UPDATE customers c
SET subject_id = b.subject_id
FROM _subject_backfill b
WHERE c.id = b.customer_id;

ALTER TABLE customers ALTER COLUMN subject_id SET NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_customers_subject ON customers (subject_id);

-- One home for a name. The columns go, and with them the trigram index that pointed at
-- customers.name.
--
-- REVERSIBILITY. The shape is reversible: packages/db/downs/20261220000400_pdpl_subject_rights_down.sql
-- re-adds the five columns and copies them back from data_subjects. The DATA is not: a subject
-- erased before the rollback has no identifiers to copy back, and that is the point of the
-- feature, not a defect in the rollback.
ALTER TABLE customers
    DROP COLUMN IF EXISTS name,  -- allow-destructive: PDPL erasure: the identifiers move to data_subjects, and the down re-adds them
    DROP COLUMN IF EXISTS phone,  -- allow-destructive: PDPL erasure: the identifiers move to data_subjects, and the down re-adds them
    DROP COLUMN IF EXISTS national_id_encrypted,  -- allow-destructive: PDPL erasure: the identifiers move to data_subjects, and the down re-adds them
    DROP COLUMN IF EXISTS insurance_number_encrypted,  -- allow-destructive: PDPL erasure: the identifiers move to data_subjects, and the down re-adds them
    DROP COLUMN IF EXISTS notes;  -- allow-destructive: PDPL erasure: the identifiers move to data_subjects, and the down re-adds them

COMMENT ON COLUMN customers.subject_id IS
    'The person this account belongs to. Identifiers live on data_subjects; this row is the account (loyalty, credit, branch scope) that invoices, returns, prescriptions and parked carts point at.';

-- ---------------------------------------------------------------------------
-- 3. Notices and consent: which words, accepted when, by whom.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS privacy_notices (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code           TEXT NOT NULL,
    version        INTEGER NOT NULL,
    body_ar        TEXT NOT NULL,
    body_en        TEXT NOT NULL,
    summary        TEXT NOT NULL,
    effective_from DATE NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by     UUID REFERENCES users(id),
    CONSTRAINT privacy_notices_version_positive CHECK (version > 0),
    CONSTRAINT privacy_notices_unique_version UNIQUE (code, version)
);

COMMENT ON TABLE privacy_notices IS
    'The notice text itself, versioned. A consent points at (code, version), so the exact words a patient accepted can be reproduced years later without trusting a file or a hash.';

CREATE TABLE IF NOT EXISTS subject_consents (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subject_id         UUID NOT NULL REFERENCES data_subjects(id),
    notice_code        TEXT NOT NULL,
    notice_version     INTEGER NOT NULL,
    purpose            TEXT NOT NULL,
    granted_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    granted_via        TEXT NOT NULL,
    recorded_by        UUID REFERENCES users(id),
    evidence_ref       TEXT,
    withdrawn_at       TIMESTAMPTZ,
    withdrawn_by       UUID REFERENCES users(id),
    withdrawal_reason  TEXT,

    is_deleted         BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version       BIGINT NOT NULL DEFAULT 0,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by         UUID REFERENCES users(id),
    updated_by         UUID REFERENCES users(id),

    CONSTRAINT subject_consents_purpose_known CHECK (purpose IN ('processing', 'marketing')),
    CONSTRAINT subject_consents_channel_known CHECK (granted_via IN ('counter', 'phone', 'written', 'app')),
    -- A withdrawal is a time AND a person, or neither.
    CONSTRAINT subject_consents_withdrawn_pair CHECK ((withdrawn_at IS NULL) = (withdrawn_by IS NULL)),
    -- "He asked us to stop" is a fact worth having; "withdrawn" alone is not.
    CONSTRAINT subject_consents_withdrawal_reason CHECK (
        withdrawn_at IS NULL OR (withdrawal_reason IS NOT NULL AND btrim(withdrawal_reason) <> '')
    ),
    CONSTRAINT subject_consents_notice_fk FOREIGN KEY (notice_code, notice_version)
        REFERENCES privacy_notices (code, version)
);

-- One LIVE consent per subject and purpose. Withdrawing and re-granting is two rows, and both
-- stay in the history.
CREATE UNIQUE INDEX IF NOT EXISTS uq_subject_consent_live
    ON subject_consents (subject_id, purpose)
    WHERE withdrawn_at IS NULL AND is_deleted = FALSE;

CREATE INDEX IF NOT EXISTS idx_subject_consents_subject ON subject_consents (subject_id);

-- ---------------------------------------------------------------------------
-- 4. Erasure: the request as received, and the proof of what was done.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS subject_erasure_requests (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subject_id   UUID NOT NULL REFERENCES data_subjects(id),
    received_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    channel      TEXT NOT NULL,
    reference    TEXT,
    note         TEXT,
    recorded_by  UUID REFERENCES users(id),
    status       TEXT NOT NULL DEFAULT 'pending',
    completed_at TIMESTAMPTZ,

    is_deleted   BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version BIGINT NOT NULL DEFAULT 0,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by   UUID REFERENCES users(id),
    updated_by   UUID REFERENCES users(id),

    CONSTRAINT subject_erasure_requests_channel CHECK (channel IN ('in_person', 'phone', 'written', 'email', 'app')),
    CONSTRAINT subject_erasure_requests_status CHECK (status IN ('pending', 'completed')),
    CONSTRAINT subject_erasure_requests_completed_pair CHECK ((status = 'completed') = (completed_at IS NOT NULL))
);

-- Append-only, like controlled_substance_log and audit_logs: no updated_at, no is_deleted, no
-- sync_version, and a trigger that refuses UPDATE and DELETE for every role. An erasure that can
-- be edited afterwards is not proof of anything.
CREATE TABLE IF NOT EXISTS subject_erasure_events (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id            UUID NOT NULL UNIQUE REFERENCES subject_erasure_requests(id),
    subject_id            UUID NOT NULL REFERENCES data_subjects(id),
    -- Copied in on purpose: the proof has to survive even if the subject row is ever removed.
    subject_token         TEXT NOT NULL,
    performed_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    performed_by          UUID REFERENCES users(id),
    identifiers_scrubbed  JSONB NOT NULL DEFAULT '{}'::jsonb,
    retained              JSONB NOT NULL DEFAULT '[]'::jsonb,
    legal_basis           TEXT,
    legal_question        TEXT,
    retention_until       DATE,
    note                  TEXT
);

CREATE OR REPLACE FUNCTION refuse_erasure_event_change() RETURNS trigger AS $f$
BEGIN
    RAISE EXCEPTION 'subject_erasure_events is append-only: % refused', TG_OP;
END $f$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_subject_erasure_events_immutable ON subject_erasure_events;
CREATE TRIGGER trg_subject_erasure_events_immutable
    BEFORE UPDATE OR DELETE ON subject_erasure_events
    FOR EACH ROW EXECUTE FUNCTION refuse_erasure_event_change();

COMMENT ON TABLE subject_erasure_events IS
    'Append-only proof of an erasure: when, by whom, on what request, what was scrubbed, what was retained and on what basis.';

-- ---------------------------------------------------------------------------
-- 5. Retention: a period per class, and the question where there is no period.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS privacy_retention_rules (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code            TEXT NOT NULL UNIQUE,
    data_class      TEXT NOT NULL,
    description     TEXT NOT NULL,
    retention_days  INTEGER,
    basis           TEXT,
    legal_question  TEXT,
    enforced        BOOLEAN NOT NULL DEFAULT FALSE,
    enforced_by     TEXT,
    decided_at      TIMESTAMPTZ,
    decided_by      UUID REFERENCES users(id),

    is_deleted      BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version    BIGINT NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by      UUID REFERENCES users(id),
    updated_by      UUID REFERENCES users(id),

    CONSTRAINT privacy_retention_rules_days_positive CHECK (retention_days IS NULL OR retention_days > 0),
    CONSTRAINT privacy_retention_rules_how_known CHECK (enforced_by IS NULL OR enforced_by IN ('blank_columns', 'delete_rows')),
    -- A rule either has a basis or names the question it is waiting on. Silence is not an option.
    CONSTRAINT privacy_retention_rules_basis_or_question CHECK (basis IS NOT NULL OR legal_question IS NOT NULL),
    -- A rule cannot be enforced without a period, so the sweep can never invent one.
    CONSTRAINT privacy_retention_rules_enforced_needs_period CHECK (
        enforced = FALSE OR (retention_days IS NOT NULL AND enforced_by IS NOT NULL)
    )
);

INSERT INTO privacy_retention_rules (code, data_class, description, retention_days, basis, legal_question, enforced, enforced_by)
VALUES
    ('dispensing_record',
     'Invoice and return records that identify the patient',
     'The sale, its lines and any return, referenced by the subject. A dispensing record cannot be deleted; how long the identifiers may be linked to it is the open question.',
     NULL, NULL,
     'Is a dispensing record sensitive personal data, and does tax or dispensing-record law give a basis independent of consent?',
     FALSE, NULL),
    ('prescription_record',
     'Prescriptions and their lines',
     'Doctor, date, items and the patient they were written for.',
     NULL, NULL,
     'Is a dispensing record sensitive personal data, and does tax or dispensing-record law give a basis independent of consent?',
     FALSE, NULL),
    ('controlled_substance_record',
     'The controlled-substance register',
     'Insert-only register of every controlled dispense. Never deleted by design.',
     NULL, NULL,
     'Is a dispensing record sensitive personal data, and does tax or dispensing-record law give a basis independent of consent?',
     FALSE, NULL),
    ('shortage_contact_details',
     'Name and phone kept on a restock request',
     'A patient asked the pharmacy to call them when an item arrives. Kept to make that call, not as a record of care. Product default; the pharmacy may shorten it.',
     90, 'operational_need', NULL,
     TRUE, 'blank_columns'),
    ('access_export_log',
     'The record of who exported a subject''s data',
     'Metadata only: who exported, when, in what format and how big. The export itself is never stored.',
     730, 'accountability', NULL,
     TRUE, 'delete_rows'),
    ('consent_evidence',
     'Consent rows and their withdrawal',
     'Which notice version a person accepted, when, and when they took it back. Kept as long as the subject exists: it is the evidence that the processing was allowed.',
     NULL, 'accountability', NULL,
     FALSE, NULL)
ON CONFLICT (code) DO NOTHING;

CREATE TABLE IF NOT EXISTS privacy_retention_runs (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rule_code     TEXT NOT NULL,
    ran_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    trigger       TEXT NOT NULL,
    rows_purged   INTEGER NOT NULL DEFAULT 0,
    detail        JSONB NOT NULL DEFAULT '{}'::jsonb,
    actor_user_id UUID REFERENCES users(id),
    CONSTRAINT privacy_retention_runs_trigger CHECK (trigger IN ('boot', 'manual'))
);

CREATE INDEX IF NOT EXISTS idx_privacy_retention_runs_ran_at ON privacy_retention_runs (ran_at DESC);

COMMENT ON TABLE privacy_retention_runs IS
    'One row per rule per sweep, including sweeps that purged nothing: "we looked and found nothing" is a different fact from "we never looked".';

-- ---------------------------------------------------------------------------
-- 6. The access export: proof that a copy was made, not the copy itself.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS subject_access_exports (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subject_id   UUID NOT NULL REFERENCES data_subjects(id),
    format       TEXT NOT NULL,
    produced_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    produced_by  UUID REFERENCES users(id),
    row_counts   JSONB NOT NULL DEFAULT '{}'::jsonb,
    byte_size    INTEGER NOT NULL DEFAULT 0,
    CONSTRAINT subject_access_exports_format CHECK (format IN ('json', 'csv'))
);

CREATE INDEX IF NOT EXISTS idx_subject_access_exports_subject ON subject_access_exports (subject_id);

COMMENT ON TABLE subject_access_exports IS
    'Who exported what, when. The export body is never stored: a copy of everything held about a person, kept on the device, is a second copy to protect.';

-- ---------------------------------------------------------------------------
-- 7. Seed the notice the product shows (v1).
-- ---------------------------------------------------------------------------

INSERT INTO privacy_notices (code, version, body_ar, body_en, summary, effective_from)
VALUES (
    'pharmacy_privacy_notice',
    1,
    E'إشعار الخصوصية\n\n'
    'ما نحتفظ به: الاسم ورقم الهاتف، وأحيانًا الرقم القومي أو رقم التأمين إن أعطيتنا إياه، وفواتير الشراء والمرتجعات والوصفات الطبية وسجل الأدوية المراقبة.\n'
    'لماذا: لصرف الدواء، ولحساب النقاط والآجل، وللوفاء بما يطلبه القانون من سجلات الصرف والفاتورة.\n'
    'من يراه: العاملون في الصيدلية حسب صلاحياتهم، ولا يُرسل إلى أي جهة خارجية إلا حيث يطلبه القانون.\n'
    'كم نحتفظ به: الفاتورة وسجل الصرف مدة يحددها القانون. أما الاسم والهاتف على طلبات التوريد فتُحذف بعد ٩٠ يومًا من الطلب.\n'
    'حقوقك: أن تعرف ما نحتفظ به، وأن تطلب تصحيحه، وأن تطلب إخفاء هويتك، وأن تسحب موافقتك على الرسائل التسويقية في أي وقت. اطلب ذلك من الصيدلي ويُسجَّل طلبك بتاريخه.',
    E'Privacy notice\n\n'
    'What we keep: your name and phone number, and a national ID or insurance number if you give us one, plus purchase invoices, returns, prescriptions and the controlled-medicine register.\n'
    'Why: to dispense your medicine, to run the points and credit accounts, and to keep the dispensing and invoice records the law requires.\n'
    'Who sees it: pharmacy staff according to their permissions. It is not sent to anyone outside the pharmacy except where the law requires it.\n'
    'How long: invoices and the dispensing record are kept for the period the law sets. The name and phone on a restock request are removed 90 days after the request.\n'
    'Your rights: to know what we hold, to have it corrected, to have your identity hidden, and to withdraw consent to marketing at any time. Ask the pharmacist and the request is recorded with its date.',
    'What the pharmacy holds, why, who sees it, how long it keeps it, and the four rights.',
    DATE '2026-12-20'
)
ON CONFLICT (code, version) DO NOTHING;

-- ---------------------------------------------------------------------------
-- 8. Privileges: the append-only tables lose UPDATE/DELETE for the app role too.
-- ---------------------------------------------------------------------------

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        EXECUTE 'REVOKE UPDATE, DELETE, TRUNCATE ON subject_erasure_events FROM app_user';
        EXECUTE 'REVOKE UPDATE, DELETE ON privacy_retention_runs FROM app_user';
        EXECUTE 'GRANT SELECT, INSERT ON subject_erasure_events TO app_user';
    END IF;
END $$;
