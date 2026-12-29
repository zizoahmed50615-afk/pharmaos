-- 20261221000200_audit_chain_lock_scope.sql
-- The chain append holds its lock until the transaction that owns it ENDS, except when the
-- append is forced mid-request - and the case is named, not guessed.
--
-- THE DEFECT. 20261217001200 moved the position to commit and, to stop a deadlock, replaced
-- the transaction-scoped lock with a session-scoped one released INSIDE the function. The
-- release happens before the transaction commits, so the row is not visible to anyone yet
-- while the lock is already free: a second append takes the lock, reads MAX(chain_seq)
-- without the first row, and assigns the same position. Measured on this tree through the
-- real login route - six simultaneous wrong passwords:
--
--   asyncpg.exceptions.UniqueViolationError: duplicate key value violates unique constraint
--   "uq_audit_logs_chain_seq"   DETAIL: Key (chain_seq)=(557) already exists.
--
-- Two concurrent audit writes therefore crash a request (500, not the 401 it was counting)
-- and one of the two rows never reaches the ledger. A failed login is the event the chain
-- exists to record, and it is also the easiest event to produce in parallel: the defect is
-- reachable by anyone who can send requests at the same time.
--
-- WHY THE SESSION LOCK WAS THERE, and why it stays for exactly one case. audit_chain_anchor()
-- forces the pending appends mid-request (SET CONSTRAINTS public.trg_audit_chain_append
-- IMMEDIATE) so a seal covers the rows the request just wrote. A transaction-scoped lock
-- taken there is held until commit, and the same request's independent writes (the close's
-- discrepancy audit, the failed-login audit) open their own connection and wait for it: the
-- deadlock 20261217001200 fixed and tests/test_audit_chain_lock.py reproduces.
--
-- So: at commit (the normal path, the only path that can run concurrently across requests)
-- the lock is transaction-scoped and outlives the statement, which is what makes the next
-- append see this row. When the anchor forces the append mid-request, the lock is
-- session-scoped and released immediately, so the request does not carry it into its own
-- independent writes. The anchor names the case with a transaction-local setting; nothing
-- else sets it, and the append treats "not forced" as the commit case.
--
-- The two lock flavours conflict with each other on the same key (a session-level and a
-- transaction-level advisory lock on one key exclude each other), so mixing them keeps the
-- append serialised in both cases.

CREATE OR REPLACE FUNCTION public.audit_chain_append()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    v_prev   TEXT;
    v_seq    BIGINT;
    v_forced BOOLEAN := COALESCE(current_setting('pharmaos.audit_chain_forced', true), 'off') = 'on';
BEGIN
    IF v_forced THEN
        -- Forced mid-request by the seal: held for this function only.
        PERFORM pg_advisory_lock(hashtext('pharmaos.audit_chain')::bigint);
    ELSE
        -- Running at commit: held until this transaction ends, so the row this statement is
        -- about to number is visible to the next append that takes the lock.
        PERFORM pg_advisory_xact_lock(hashtext('pharmaos.audit_chain')::bigint);
    END IF;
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
        -- A session lock outlives a failed statement, and a leaked one would block every
        -- future append on this pooled connection. A transaction lock needs no cleanup.
        IF v_forced THEN
            PERFORM pg_advisory_unlock(hashtext('pharmaos.audit_chain')::bigint);
        END IF;
        RAISE;
    END;
    IF v_forced THEN
        PERFORM pg_advisory_unlock(hashtext('pharmaos.audit_chain')::bigint);
    END IF;
    RETURN NULL;
END;
$function$;

-- THE SEAL SAYS WHICH CASE IT IS. Set for the length of the forced append and cleared
-- immediately after it, so nothing later in the request inherits it.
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
    --
    -- Forced: this append runs inside the request, so it must not take the chain lock for
    -- the rest of the transaction (see this migration's header). The setting is transaction
    -- local and cleared as soon as the appends have run.
    PERFORM set_config('pharmaos.audit_chain_forced', 'on', true);
    SET CONSTRAINTS public.trg_audit_chain_append IMMEDIATE;
    PERFORM set_config('pharmaos.audit_chain_forced', 'off', true);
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
