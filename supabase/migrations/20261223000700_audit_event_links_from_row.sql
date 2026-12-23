-- 20261223000700 — every audit writer gets its subject and actor link, from the database
--
-- The link table (20261223000300) answers "everything that touched this invoice" — but only for
-- the events somebody remembered to link. Measured while building the returns lane: `return.created`
-- wrote NO link to the return it created, because `return_service` calls `audit_service.record`
-- directly and always has. That is not a defect in the return service. It is the shape of a system
-- where each of dozens of writers is responsible for remembering a second insert.
--
-- So the two links every event has — what it acted on, and who did it — are derived here, on
-- INSERT, for every writer, including the ones that do not know this table exists. The helper
-- (`services/event_log.record`) still derives them at the call site; the insert is
-- ON CONFLICT DO NOTHING, so the two statements of the same intent cannot disagree.
--
-- The extra links (the customer, the tender rows, the approver) are the caller's, because only the
-- caller knows them.
--
-- Idempotent by construction: CREATE OR REPLACE, DROP TRIGGER IF EXISTS. The backfill is re-run at
-- the end so a device that upgraded in this wave has its whole ledger linked, not just new rows.

CREATE OR REPLACE FUNCTION audit_event_links_from_row()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.entity_type IS NOT NULL
       AND NEW.entity_id IS NOT NULL
       AND NEW.entity_type ~ '^[a-z][a-z0-9_]{1,49}$' THEN
        INSERT INTO audit_event_links (audit_id, entity_type, entity_id, relation, created_at)
        VALUES (NEW.id, NEW.entity_type, NEW.entity_id, 'subject', NEW.created_at)
        ON CONFLICT DO NOTHING;
    END IF;
    IF NEW.actor_user_id IS NOT NULL THEN
        INSERT INTO audit_event_links (audit_id, entity_type, entity_id, relation, created_at)
        VALUES (NEW.id, 'employee', NEW.actor_user_id, 'actor', NEW.created_at)
        ON CONFLICT DO NOTHING;
    END IF;
    RETURN NULL;
END;
$$;

COMMENT ON FUNCTION audit_event_links_from_row() IS
    'Derives the subject and actor links of every audit row on INSERT, so a writer cannot forget '
    'them. The caller adds the rest (customer, tenders, approver) through services/event_log.';

DROP TRIGGER IF EXISTS trg_audit_event_links_row ON audit_logs;
CREATE TRIGGER trg_audit_event_links_row
    AFTER INSERT ON audit_logs
    FOR EACH ROW EXECUTE FUNCTION audit_event_links_from_row();

SELECT audit_event_links_backfill();
