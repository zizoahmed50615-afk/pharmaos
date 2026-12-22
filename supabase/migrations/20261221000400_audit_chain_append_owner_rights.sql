-- 20261221000400_audit_chain_append_owner_rights.sql
-- The audit chain's append must run as the table's owner, not as the serving role.
--
-- WHAT WAS BROKEN. 20261212000300_app_user_least_privilege.sql revokes UPDATE on
-- audit_logs from app_user, deliberately: the ledger is append-only, and a test pins
-- the refusal. 20261217001200_audit_chain_position_at_commit.sql then moved the chain
-- position from a BEFORE INSERT trigger into an AFTER INSERT DEFERRED trigger whose
-- body runs
--
--     UPDATE public.audit_logs SET chain_seq = ..., prev_hash = ..., row_hash = ...
--
-- as SECURITY INVOKER. Before 17 Dec the append never updated the row, so the revoke
-- cost nothing. Since 17 Dec every audit append is an UPDATE that app_user is
-- forbidden to make, and because the trigger is DEFERRED the failure lands at COMMIT:
--
--     ERROR: permission denied for table audit_logs
--     PL/pgSQL function audit_chain_append() line 22 at SQL statement
--
-- The consequence on a device: the API answers HTTP 200 for the request, the commit
-- rolls back, and nothing is stored - a branch, a user, a medicine, a receipt, a sale,
-- a return, a shift, a close, all of them. Found on 2026-12-21 by trading a day on a
-- database built only by the documented install path.
--
-- WHY SECURITY DEFINER AND NOT A COLUMN GRANT. Granting
-- UPDATE (chain_seq, prev_hash, row_hash) to app_user would let the append run, but the
-- immutability trigger (forbid_audit_mutation) permits that update whenever the
-- transaction-local setting pharmaos.audit_chain_append is 'on', and any client can set
-- it with set_config. A column grant would therefore hand the serving role the ability
-- to rewrite the chain it is supposed to be unable to rewrite. Running the append as
-- the owner keeps the grant model exactly as 20261212000300 states it.
--
-- WHY search_path IS PINNED. A SECURITY DEFINER function that resolves unqualified
-- names through the caller's path is the classic escalation. Every table and function
-- in this body is already schema-qualified (20261216001300), and the pin closes the
-- remaining builtin/operator surface.
--
-- The body is unchanged from 20261221000200_audit_chain_lock_scope.sql.

CREATE OR REPLACE FUNCTION public.audit_chain_append()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path = pg_catalog, public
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

-- The trigger still fires for app_user: EXECUTE on it is already granted
-- (20261212000300), and SECURITY DEFINER changes whose rights the body runs with, not
-- who may fire it.
