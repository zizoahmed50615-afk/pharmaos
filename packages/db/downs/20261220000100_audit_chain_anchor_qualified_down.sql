-- Reverse of 20261220000100_audit_chain_anchor_qualified: the chain functions go back to
-- the bodies 20261217001200_audit_chain_position_at_commit left, with the search_path they
-- carried before this migration qualified them.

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
