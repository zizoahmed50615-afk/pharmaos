-- Manual inverse of 20261229001600_the_retention_periods_are_decided.sql.
-- Roll the application back before running this file.
--
-- WHAT A DOWN HERE ACTUALLY RESTORES, and the judgement rather than the mechanics:
--
-- The rows this migration wrote are POLICY, not data a person entered. The plan took the periods
-- as a decision on the record (bins 4.10 and the decisions table, 30 Dec 2026), so the question a
-- down has to answer is not "how do I remove what I inserted" but "what does this pharmacy believe
-- about retention after the rollback". Two mechanical answers were rejected:
--
--   * DELETE the rows. The three record classes existed before with no period, and deleting
--     `subject_identity` would leave no row at all for the person's own identifiers - a class the
--     table is supposed to name. Removing a rule is not the same as reverting a policy: it makes
--     the product silent about a class it used to describe.
--   * REFUSE while data depends on it. Nothing depends on it in the way that argument means. An
--     erasure event COPIES the numbers it recorded (`retained[].retention_until`,
--     `retention_until`), so no stored proof is recomputed from this table and no event becomes
--     unreadable or wrong. Refusing here would block a rollback to protect rows that are already
--     safe.
--
-- So this restores the PREVIOUS POLICY exactly as it stood before 20261229001600: the three record
-- classes go back to "no period, the lawyer's open question", and the `subject_identity` row - which
-- did not exist before - is deleted, because a rule that was never there is the one thing a down can
-- remove outright.
--
-- WHAT IT DOES NOT DO, and the operator should know it: it does not touch a single erasure event.
-- An event already written keeps the end date it recorded, and a report that reads it still shows
-- the period that was in force on the day the person was erased. That is the point of copying the
-- numbers into the event rather than joining the rule at read time.
--
-- The count is printed rather than used as a gate: it is the number of proofs that will now name a
-- period the rules no longer carry, which is exactly the state an operator rolling back should see
-- before they continue.

DO $$
DECLARE
    proofs INTEGER;
BEGIN
    SELECT COUNT(*) INTO proofs
      FROM subject_erasure_events
     WHERE retention_until IS NOT NULL;

    IF proofs > 0 THEN
        RAISE NOTICE
            'retention rollback: % erasure event(s) keep a retention_until recorded under the '
            'periods this file reverts; they are copies and are not rewritten', proofs;
    END IF;
END
$$;

-- The three record classes: back to the open question, no period, no decision.
UPDATE privacy_retention_rules
   SET retention_days = NULL,
       basis = NULL,
       legal_question = 'Is a dispensing record sensitive personal data, and does tax or '
                        'dispensing-record law give a basis independent of consent?',
       enforced = FALSE,
       enforced_by = NULL,
       decided_at = NULL,
       updated_at = NOW()
 WHERE code IN ('dispensing_record', 'prescription_record', 'controlled_substance_record');

-- A row that did not exist before this migration.
DELETE FROM privacy_retention_rules WHERE code = 'subject_identity';
