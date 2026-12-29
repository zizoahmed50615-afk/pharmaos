-- 20261221110000_prescription_reference_and_validity.sql
--
-- TWO FACTS A PRESCRIPTION HAS NEVER CARRIED, AND A PERSON READS BOTH OF THEM.
--
-- 1) A REFERENCE. The only identifier on a prescription was a UUID, so the paper could not be
--    quoted to a doctor, written on a form, or typed at the till - and a cashier had nothing to
--    type when the till asked which prescription a prescription-only box goes against.
--
--    It is allocated per branch from `document_number_counters`, the same allocator invoices,
--    credit notes and purchase orders use: one INSERT ... ON CONFLICT DO UPDATE ... RETURNING
--    whose row lock serialises concurrent writers until their transactions end, plus
--    UNIQUE(branch_id, reference) as the backstop. Formatted RX-YYYYMMDD-NNNN: short enough to
--    read down a phone, per branch and per local day like every other document number, and
--    carrying the day it was written, which matters because validity is counted from the date
--    on the paper.
--
--    NOT DERIVED FROM THE ROW. A hash or a UUID prefix is not something a person says out loud,
--    and six characters of a UUID collide at a rate nobody measured. A row ordinal (row_number
--    over the table) is assigned by a read, so two concurrent creates read the same "next" and
--    one of them is refused - which is exactly the 409 loop `services/numbering.py` exists to
--    end. A counter row cannot go backwards and cannot hand out a value twice.
--
-- 2) A VALIDITY DATE. `expired` was a status the schema allowed and nothing ever produced, so a
--    prescription written in September still read «قيد الانتظار» in December and looked
--    dispensable. `valid_until` is stamped at creation from the date written on the paper, and
--    the effective status is derived from it against the pharmacy's business day whenever a
--    prescription is read (services/prescription_service.effective_status).
--
--    STAMPED, NOT COMPUTED ON READ. A prescription is a document a patient is holding: changing
--    the policy next year must not silently expire one that was written under the old rule, and
--    must not resurrect one that already lapsed. The stamp is what the paper says.

ALTER TABLE prescriptions ADD COLUMN reference VARCHAR(32);
ALTER TABLE prescriptions ADD COLUMN valid_until DATE;

-- EXISTING ROWS GET A REFERENCE TOO, and the numbers they take are the numbers the allocator
-- will continue from. A pharmacy that upgrades with a drawer of prescriptions on file must not
-- have a history that reads "no reference", and the counter must not start again at 0001 over
-- references that are already printed. The day used here is the UTC day of creation because a
-- legacy row has no local day recorded; the counter seed below takes the maximum per day, so no
-- future allocation on that day can collide with a backfilled one.
WITH legacy AS (
    SELECT id,
           (created_at AT TIME ZONE 'UTC')::date AS local_day,
           row_number() OVER (
               PARTITION BY branch_id, (created_at AT TIME ZONE 'UTC')::date
               ORDER BY created_at, id
           ) AS seq
    FROM prescriptions
)
UPDATE prescriptions p
SET reference = 'RX-' || to_char(l.local_day, 'YYYYMMDD') || '-' || lpad(l.seq::text, 4, '0'),
    valid_until = p.prescription_date + 30
FROM legacy l
WHERE p.id = l.id;

ALTER TABLE prescriptions ALTER COLUMN reference SET NOT NULL;
ALTER TABLE prescriptions ALTER COLUMN valid_until SET NOT NULL;

-- The allocator's kind list is closed on purpose (20261217001100): a new kind is a code change
-- and a migration, never a value somebody types. 'prescription' is the new kind.
ALTER TABLE document_number_counters DROP CONSTRAINT document_number_counters_type_known;
ALTER TABLE document_number_counters ADD CONSTRAINT document_number_counters_type_known
    CHECK (doc_type IN ('invoice', 'return', 'purchase_order', 'prescription'));

-- Continue the sequence past every reference the backfill just issued.
INSERT INTO document_number_counters (branch_id, doc_type, local_day, last_value)
SELECT p.branch_id,
       'prescription',
       to_date(split_part(p.reference, '-', 2), 'YYYYMMDD'),
       MAX(split_part(p.reference, '-', 3)::int)
FROM prescriptions p
GROUP BY 1, 2, 3
ON CONFLICT (branch_id, doc_type, local_day)
DO UPDATE SET last_value = GREATEST(document_number_counters.last_value, EXCLUDED.last_value),
              updated_at = NOW();

-- The backstop the allocator leans on: a reference is unique inside its branch, and it is the
-- key a till resolves. Soft-deleted rows keep their reference (a cancelled paper is still that
-- paper), so the index is not partial.
CREATE UNIQUE INDEX uq_prescriptions_reference ON prescriptions (branch_id, reference);

-- The expiry sweep reads open prescriptions by branch and validity; the register's own index is
-- on created_at and cannot answer "which of these has lapsed".
CREATE INDEX idx_prescriptions_valid_until ON prescriptions (branch_id, valid_until)
    WHERE NOT is_deleted;

COMMENT ON COLUMN prescriptions.reference IS
    'Human reference, RX-YYYYMMDD-NNNN, unique per branch and allocated from '
    'document_number_counters. The number a person reads off the paper and types at the till.';
COMMENT ON COLUMN prescriptions.valid_until IS
    'The last day this prescription may be dispensed, stamped at creation from the date written '
    'on the paper. The effective status is derived from it; the status column alone never says '
    'expired for a prescription that lapsed on its own.';
