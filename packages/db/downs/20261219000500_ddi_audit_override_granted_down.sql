-- Reverse of 20261219000500_ddi_audit_override_granted: the event-type constraint is dropped
-- and the pre-migration set restored by the earlier migration's own definition.
ALTER TABLE ddi_audit_log DROP CONSTRAINT IF EXISTS ddi_audit_log_event_type_check;
