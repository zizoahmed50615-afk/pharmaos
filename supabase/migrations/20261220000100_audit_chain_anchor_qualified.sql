-- THE AUDIT CHAIN'S CURRENT DEFINITIONS, FOR THE DATABASES THAT ALREADY APPLIED THE FILE THEY LIVE IN.
--
-- 20261217001200_audit_chain_position_at_commit.sql was edited in place after release - 03a7a1e4 changed
-- the append's lock from transaction-scoped to session-scoped, 73e2a28d qualified the anchor's constraint
-- name, and a numbering pass touched it again. The runner keys its ledger on the file's STEM, so a database
-- that applied that stem before those edits never re-ran them: fresh installs got the fixed functions, and
-- every existing install kept the versions before them. Measured by
-- apps/api/scripts/check-upgrade-path.py upgrading from 6768b5fa - first the anchor's unqualified
-- SET CONSTRAINTS trg_audit_chain_append, then the append's transaction-scoped advisory lock.
--
-- So the current definitions ship as a NEW file, which is the only thing the runner runs on an existing
-- database. Every statement here is idempotent: CREATE OR REPLACE on functions with no data change, and
-- DROP TRIGGER IF EXISTS before each CREATE. A fresh install that already has these bodies ends with the
-- same objects, and check-upgrade-path proves the two paths converge by comparing their catalogs rather
-- than by trusting this comment.

CREATE OR REPLACE FUNCTION public.audit_chain_append()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    v_prev TEXT;
    v_seq  BIGINT;
BEGIN
    -- Still one writer at a time, and still the same lock: what changed is WHEN it
    -- is taken. At commit the lock is held for the commit, not for the request.
    -- SESSION-scoped, and released at the end of this function. A
    -- transaction-scoped lock is held until the transaction ends, and the anchor
    -- forces an append mid-request - so the request would carry the chain lock
    -- until it committed, and the close's own discrepancy audit (which writes on
    -- its own connection so it survives a failed close) would wait on a lock this
    -- request holds while it waits for that write. The lock only has to cover
    -- MAX+1 and the UPDATE, so it is held for exactly that.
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
        -- A session lock outlives a failed statement, and a leaked one would block
        -- every future append on this pooled connection.
        PERFORM pg_advisory_unlock(hashtext('pharmaos.audit_chain')::bigint);
        RAISE;
    END;
    PERFORM pg_advisory_unlock(hashtext('pharmaos.audit_chain')::bigint);
    RETURN NULL;
END;
$function$;

CREATE OR REPLACE FUNCTION public.audit_chain_clear_position()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
    NEW.chain_seq := NULL;
    NEW.prev_hash := NULL;
    NEW.row_hash := NULL;
    RETURN NEW;
END;
$function$;

DROP TRIGGER IF EXISTS trg_audit_chain_clear ON public.audit_logs;

CREATE TRIGGER trg_audit_chain_clear
    BEFORE INSERT ON public.audit_logs
    FOR EACH ROW EXECUTE FUNCTION public.audit_chain_clear_position();

DROP TRIGGER IF EXISTS trg_audit_chain_append ON public.audit_logs;

CREATE CONSTRAINT TRIGGER trg_audit_chain_append
    AFTER INSERT ON public.audit_logs
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION public.audit_chain_append();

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
