-- 20261223001200 — the link backfill resolves its own relations, with the path pinned
--
-- WHY. `audit_event_links_backfill` (20261223000300) names `audit_logs` and `audit_event_links`
-- unqualified inside its body. It works on the machine it was written on, where search_path happens
-- to include public, and raises 42P01 the moment it runs somewhere the path is pinned - which is what
-- `pg_restore` and an index build do, and what tests/test_function_dependencies.py does to every
-- function in the catalog. It is the same class as 20261216001300's twenty-two, and the gate that
-- exists to keep that class from coming back caught this one on the day it landed.
--
-- THE FIX IS QUALIFICATION, NOT A WIDER PATH. Every relation in the body is named by schema, so the
-- function cannot depend on the caller's path at all; the function's own `SET search_path` is then
-- pinned explicitly, so it cannot be redirected by one either. Widening the path would have made the
-- function work by removing the condition that found the defect.
--
-- Idempotent by construction: CREATE OR REPLACE, and the ALTER is a no-op when already set.

CREATE OR REPLACE FUNCTION audit_event_links_backfill(p_limit INTEGER DEFAULT NULL)
RETURNS INTEGER
LANGUAGE plpgsql
AS $$
DECLARE
    inserted INTEGER := 0;
    added    INTEGER;
BEGIN
    -- The subject: what the row says it acted on, where it said it.
    WITH src AS (
        SELECT a.id, a.entity_type, a.entity_id, a.created_at
          FROM public.audit_logs a
         WHERE a.entity_type IS NOT NULL
           AND a.entity_id IS NOT NULL
           AND a.entity_type ~ '^[a-z][a-z0-9_]{1,49}$'
         LIMIT p_limit
    ), ins AS (
        INSERT INTO public.audit_event_links (audit_id, entity_type, entity_id, relation, created_at)
        SELECT src.id, src.entity_type, src.entity_id, 'subject', src.created_at
          FROM src
        ON CONFLICT DO NOTHING
        RETURNING 1
    )
    SELECT count(*) INTO added FROM ins;
    inserted := inserted + added;

    -- The actor: the person the row already names. 'employee' is the vocabulary of the
    -- employee phase; a row written for a system event has no actor and gets no link.
    WITH src AS (
        SELECT a.id, a.actor_user_id, a.created_at
          FROM public.audit_logs a
         WHERE a.actor_user_id IS NOT NULL
         LIMIT p_limit
    ), ins AS (
        INSERT INTO public.audit_event_links (audit_id, entity_type, entity_id, relation, created_at)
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

-- The path is pinned to what the body actually needs, which is public and nothing else. A function
-- that names its relations does not need a path to find them; pinning it means a caller cannot put
-- one in front of them.
ALTER FUNCTION audit_event_links_backfill(INTEGER) SET search_path = public, pg_temp;

COMMENT ON FUNCTION audit_event_links_backfill(INTEGER) IS
    'Project the ledger into audit_event_links for rows written before the link table existed. '
    'Idempotent: inserts what is missing, touches nothing else. Returns the number of links added. '
    'Every relation is schema-qualified and the search_path is pinned, so it resolves on a restore '
    'as well as on the machine it was written on (20261223001200).';
