-- Restore the unqualified body, which is what 20261223000300 shipped. Only for a rollback of this
-- one migration; the qualified body is the one that resolves on a pinned path.
CREATE OR REPLACE FUNCTION audit_event_links_backfill(p_limit INTEGER DEFAULT NULL)
RETURNS INTEGER
LANGUAGE plpgsql
AS $$
DECLARE
    inserted INTEGER := 0;
    added    INTEGER;
BEGIN
    WITH src AS (
        SELECT a.id, a.entity_type, a.entity_id, a.created_at
          FROM audit_logs a
         WHERE a.entity_type IS NOT NULL
           AND a.entity_id IS NOT NULL
           AND a.entity_type ~ '^[a-z][a-z0-9_]{1,49}$'
         LIMIT p_limit
    ), ins AS (
        INSERT INTO audit_event_links (audit_id, entity_type, entity_id, relation, created_at)
        SELECT src.id, src.entity_type, src.entity_id, 'subject', src.created_at
          FROM src
        ON CONFLICT DO NOTHING
        RETURNING 1
    )
    SELECT count(*) INTO added FROM ins;
    inserted := inserted + added;
    WITH src AS (
        SELECT a.id, a.actor_user_id, a.created_at
          FROM audit_logs a
         WHERE a.actor_user_id IS NOT NULL
         LIMIT p_limit
    ), ins AS (
        INSERT INTO audit_event_links (audit_id, entity_type, entity_id, relation, created_at)
        SELECT src.id, 'employee', src.actor_user_id, 'actor', src.created_at
          FROM src
        ON CONFLICT DO NOTHING
        RETURNING 1
    )
    SELECT count(*) INTO added FROM ins;
    inserted := inserted + added;
    RETURN inserted;
END;
$$;
ALTER FUNCTION audit_event_links_backfill(INTEGER) RESET search_path;
