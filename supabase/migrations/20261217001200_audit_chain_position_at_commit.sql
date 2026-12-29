-- 20261217001200_audit_chain_position_at_commit.sql
-- The chain position is assigned when the row COMMITS, not when it is written.
--
-- WHY. 20261212000500 assigns chain_seq in a BEFORE INSERT trigger under
-- pg_advisory_xact_lock(hashtext('pharmaos.audit_chain')). A transaction-scoped lock
-- is held until the transaction ends, and since 17 Dec a request holds one
-- transaction for its whole life — so the lock is held from a request's first audit
-- row until it commits. `audit_service.record_independent` opens a SECOND connection
-- (a failure row must survive the failure it records), and a lock belongs to a
-- connection: it waits for a lock the waiting request will only release when it
-- finishes. Deadlock, no timeout, on every failed-login path. Eight tests fail on it
-- and tests/test_audit_chain_lock.py reproduces it in 3.8 seconds.
--
-- WHAT CHANGES. The append becomes an AFTER INSERT constraint trigger, DEFERRABLE
-- INITIALLY DEFERRED, so it runs at COMMIT. It still takes the same advisory lock, so
-- two concurrent appends still serialise and the second still sees the first one's
-- row — density survives and nothing is traded. The lock is now held for the append
-- itself and released inside the function, so no transaction carries it across its
-- own work: not across the request (which is what deadlocked) and not even across
-- the commit.
--
-- THREE CONSEQUENCES, each handled here rather than discovered later:
--
-- 1. The row exists before its position does, so chain_seq, prev_hash and row_hash
--    lose NOT NULL. A unique index tolerates many NULLs, so uq_audit_logs_chain_seq
--    still refuses two rows with the same position; a placeholder value would not,
--    because two uncommitted rows would both take it.
-- 2. audit_logs is append-only by trigger (20260711000600), which raises on ANY
--    update. The append has to update the row it just inserted, so the guard gains
--    exactly one exception: an UPDATE that changes nothing but those three columns,
--    and only while the transaction-local flag this function sets is on. Anything
--    else still raises, and tests/test_audit_chain_lock.py's sibling test proves it.
-- 3. row_hash is computed over the position, so it moves to commit with it. Computed
--    at insert it would hash a position that did not exist yet.
--
-- AND THE SEAL. audit_chain_anchor() seals the chain head, and it is called from
-- INSIDE a request that has just written audit rows (the Z-report seal,
-- cashier_service.py, and the boot seal). With positions assigned at commit, that
-- seal would cover the chain WITHOUT this request's rows, and those rows would then
-- be numbered after the anchor — an anchor that still verifies and no longer means
-- "the chain up to here". The anchor now forces the pending appends first, naming
-- only this trigger so no other deferred constraint in the transaction fires early.
--
-- Design note: docs/audit-chain-position-at-commit.md.

ALTER TABLE public.audit_logs ALTER COLUMN chain_seq DROP NOT NULL;
ALTER TABLE public.audit_logs ALTER COLUMN prev_hash DROP NOT NULL;
ALTER TABLE public.audit_logs ALTER COLUMN row_hash DROP NOT NULL;

-- 1) The guard, with one narrow exception.
CREATE OR REPLACE FUNCTION public.forbid_audit_mutation()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
    IF TG_OP = 'UPDATE'
       AND current_setting('pharmaos.audit_chain_append', true) = 'on'
       AND (to_jsonb(NEW) - 'chain_seq' - 'prev_hash' - 'row_hash')
           IS NOT DISTINCT FROM (to_jsonb(OLD) - 'chain_seq' - 'prev_hash' - 'row_hash')
    THEN
        -- The chain append filling in the position it just assigned. Every other
        -- column is unchanged, and the flag is set only by that function.
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'audit_logs is append-only';
END;
$function$;

-- 2) The append, now running at commit.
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

-- A caller cannot even stage a position: whatever it supplies is cleared at insert
-- and assigned at commit. Without this a forged chain_seq would either collide at
-- insert (a unique violation that looks like a bug) or sit in the row until commit.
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

-- 3) The seal covers the rows this transaction wrote.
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
