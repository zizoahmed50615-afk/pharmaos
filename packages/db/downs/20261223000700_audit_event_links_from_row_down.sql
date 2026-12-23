-- 20261223000700_audit_event_links_from_row_down.sql
-- Reverses 20261223000700_audit_event_links_from_row.sql.
--
-- The derivation trigger and its function go; the link table and the backfill function belong to
-- 20261223000300 and are reversed there. Removing the trigger stops new links being derived from
-- audit_logs rows - it does not touch a link already written, and audit_event_links_backfill()
-- re-projects the same rows on demand, so nothing is lost and nothing needs a confirmation switch.
--
-- Order: the trigger first, then the function. PostgreSQL refuses to drop a function a trigger
-- still points at.

DROP TRIGGER IF EXISTS trg_audit_event_links_row ON audit_logs;

DROP FUNCTION IF EXISTS audit_event_links_from_row();
