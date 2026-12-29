-- Plan 4.10 (30 December 2026): the retention periods are DECIDED, and they are rows.
--
-- WHY THIS MIGRATION EXISTS. The rules table shipped with four rows that carried the lawyer's open
-- question instead of a period, and the erasure event answered "kept until: nothing decided". A
-- pharmacy that cannot say how long it keeps a dispensing record cannot answer a patient, an
-- inspector or its own staff - and "no period" is not a neutral answer, it is an answer nobody
-- wrote down. The plan takes the decision here, on the record, with the reason in the row:
--
--   invoices and tax records ............ 5 years   (a tax requirement, not a preference)
--   prescriptions ....................... 2 years   (the pharmacy's own need to look back)
--   the controlled-substance register ... 10 years  (the least that accountability needs)
--   the person's identity ............... while the account is active, then 2 years
--
-- WHAT THIS DOES NOT DO, and the row says so: it does not make the sweep delete anything. A period
-- recorded with `enforced = FALSE` is a policy the product states and applies when a person asks
-- (the erasure event now carries a real `retention_until`), not an automatic purge of clinical and
-- tax records. `enforced_by` has exactly two values - blank_columns and delete_rows - and neither
-- is "delete a patient's invoice": that is not a period, it is a different product.
--
-- THE LEGAL QUESTION STAYS ON THE ROW. The periods are the pharmacy's policy decision (the plan's
-- own words: "if this is wrong, it is a policy row that changes, not data"), and the lawyer still
-- owes the answer on whether a dispensing record is sensitive personal data with a basis of its
-- own. Both facts live in the same row, so a reader sees the decision and the review together.
--
-- REVERSIBLE WITHOUT TOUCHING DATA: changing a period is an UPDATE of this table. Nothing here
-- deletes, and no column is added.


-- Invoices, returns and the tax documents built from them.
UPDATE privacy_retention_rules
   SET retention_days = 1826,            -- five years, a leap day included
       basis = 'tax_law_record_keeping',
       legal_question = 'Is a dispensing record sensitive personal data, and does tax or '
                        'dispensing-record law give a basis independent of consent?',
       decided_at = NOW(),
       updated_at = NOW()
 WHERE code = 'dispensing_record';

-- Prescriptions: the paper and its lines.
UPDATE privacy_retention_rules
   SET retention_days = 731,             -- two years, a leap day included
       basis = 'pharmacy_recall_and_repeat_check',
       legal_question = 'Is a dispensing record sensitive personal data, and does tax or '
                        'dispensing-record law give a basis independent of consent?',
       decided_at = NOW(),
       updated_at = NOW()
 WHERE code = 'prescription_record';

-- The controlled-substance register: insert-only, and kept longest.
UPDATE privacy_retention_rules
   SET retention_days = 3653,            -- ten years, leap days included
       basis = 'controlled_substance_accountability',
       legal_question = 'Is a dispensing record sensitive personal data, and does tax or '
                        'dispensing-record law give a basis independent of consent?',
       decided_at = NOW(),
       updated_at = NOW()
 WHERE code = 'controlled_substance_record';

-- The person: as long as the account is active, then two years. A new row rather than a period on
-- an existing one, because no row covered the identifiers themselves.
INSERT INTO privacy_retention_rules
    (code, data_class, description, retention_days, basis, legal_question, enforced, enforced_by,
     decided_at)
VALUES
    ('subject_identity',
     'The person''s own identifiers (name, phone, address, national id, insurance number, notes)',
     'Kept while the account is active, and for two years after it stops being used. '
     'The period is applied by an erasure request today; no automatic sweep anonymises a person '
     'who has not asked, because a person who stopped buying is not a person who asked to be '
     'forgotten.',
     731,
     'account_lifetime_then_two_years',
     NULL,
     FALSE, NULL,
     NOW())
ON CONFLICT (code) DO UPDATE
   SET data_class = EXCLUDED.data_class,
       description = EXCLUDED.description,
       retention_days = EXCLUDED.retention_days,
       basis = EXCLUDED.basis,
       legal_question = EXCLUDED.legal_question,
       decided_at = NOW(),
       updated_at = NOW();

