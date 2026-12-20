-- 20261219000500_ddi_audit_override_granted.sql
-- A manager's override is an audit event, and the table refused to hold it.
--
-- The override route was written against the event types that existed when the log was created,
-- and `DDI_OVERRIDE_GRANTED` was not one of them. Nothing caught it until an end-to-end test drove
-- the real endpoint against a migrated database: the insert failed the check constraint, so the
-- route that exists to RECORD a grant before the sale could not record anything. A mocked session
-- answers every insert, which is why the unit tests were green.
--
-- The list is rewritten in full rather than appended, because a CHECK constraint is replaced whole;
-- every type the API writes is here.

ALTER TABLE ddi_audit_log DROP CONSTRAINT ddi_audit_log_event_type_check;

ALTER TABLE ddi_audit_log
    ADD CONSTRAINT ddi_audit_log_event_type_check
    CHECK (event_type IN (
        'DDI_ALERTS_SHOWN',
        'DDI_DECISION_RECORDED',
        'DDI_ACK_ISSUED',
        'DDI_REAUTH_FAILED',
        'DDI_ACK_REJECTED',
        'DDI_REAUTH_LOCKED',
        'DDI_OVERRIDE_GRANTED'
    ));
