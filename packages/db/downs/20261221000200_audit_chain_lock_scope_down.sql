-- Down for 20261221000200_audit_chain_lock_scope.sql.
--
-- WHAT THIS REINTRODUCES, named rather than glossed: the previous body holds the chain
-- lock with pg_advisory_lock (session-scoped) and releases it INSIDE the function, which
-- is before the transaction commits. Two appends committing at the same moment can then
-- read the same MAX(chain_seq) and the second one dies on uq_audit_logs_chain_seq - the
-- defect the up migration fixes, measured as six simultaneous wrong passwords giving
-- "duplicate key value violates unique constraint uq_audit_logs_chain_seq".
--
-- The anchor goes back to forcing the appends without naming itself, so the append has no
-- way to tell the forced case from the commit case.
--
-- THIS DOWN EXISTS FOR DEVELOPMENT ROLLBACK ONLY. Running it on a device puts that
-- duplicate-position failure back on the login path, and a refused login is the event the
-- ledger exists to record. It is a faithful inverse of the up - the two function bodies
-- exactly as 20261220000100 left them - not a no-op, because a down that pretends to undo
-- something it leaves in place is worse than a failing gate.

CREATE OR REPLACE FUNCTION public.audit_chain_append()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    v_prev TEXT;
    v_seq  BIGINT;
BEGIN
    -- One writer at a time. Session-scoped, and released at the end of this function: a
    -- transaction-scoped lock is held until the transaction ends, and the anchor forces an
    -- append mid-request, so the request would carry the chain lock until it committed.
    PERFORM pg_advisory_lock(hashtext('pharmaos.audit_chain')::bigint);
    BEGIN
        SELECT COALESCE(MAX(chain_seq), 0) + 1 INTO v_seq FROM public.audit_logs;
        SELECT row_hash INTO v_prev FROM public.audit_logs
         ORDER BY chain_seq DESC NULLS LAST LIMIT 1;
        v_prev := COALESCE(v_prev, repeat('0', 64));

        PERFORM set_config('pharmaos.audit_chain_append', 'on', true);
        UPDATE public.audit_logs
           SET chain_seq = v_seq,
               prev_hash = v_prev,
               row_hash  = public.audit_row_hash(
                   v_seq, id, action, actor_user_id, actor_username, branch_id,
                   entity_type, entity_id, ip_address, metadata, created_at, v_prev)
         WHERE id = NEW.id;
        PERFORM set_config('pharmaos.audit_chain_append', 'off', true);
    EXCEPTION WHEN OTHERS THEN
        PERFORM pg_advisory_unlock(hashtext('pharmaos.audit_chain')::bigint);
        RAISE;
    END;
    PERFORM pg_advisory_unlock(hashtext('pharmaos.audit_chain')::bigint);
    RETURN NULL;
END;
$function$;

CREATE OR REPLACE FUNCTION public.audit_chain_anchor(
    p_branch uuid, p_session uuid, p_reason character varying, p_actor uuid)
 RETURNS TABLE(chain_seq bigint, row_hash text)
 LANGUAGE plpgsql
AS $function$
DECLARE
    v_seq  BIGINT;
    v_hash TEXT;
BEGIN
    -- The appends above are deferred to commit; seal AFTER them, not before them.
    -- Named, not ALL: no other deferred constraint in this transaction should fire
    -- early because a Z-report was sealed.
    SET CONSTRAINTS public.trg_audit_chain_append IMMEDIATE;
    SELECT a.chain_seq, a.row_hash INTO v_seq, v_hash
      FROM public.audit_logs a
     ORDER BY a.chain_seq DESC
     LIMIT 1;
    IF v_seq IS NULL THEN
        RETURN;  -- nothing written yet: there is no head to seal
    END IF;
    INSERT INTO public.audit_chain_anchors
        (branch_id, cash_session_id, reason, chain_seq, row_hash, created_by)
    VALUES
        (p_branch, p_session, COALESCE(p_reason, 'session_close'), v_seq, v_hash, p_actor);
    chain_seq := v_seq;
    row_hash := v_hash;
    RETURN NEXT;
END;
$function$;
