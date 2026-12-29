-- Down for 20261217001200_audit_chain_position_at_commit.
--
-- Restores the pre-commit assignment: BEFORE INSERT trigger computes the position,
-- columns NOT NULL, immutability guard with no exception, anchor reads the head as-is.
--
-- CAVEAT, read before running: this down path assumes every audit_logs row already
-- carries a position. If the down runs on a database where the deferred trigger left
-- unpositioned rows behind (it cannot: the trigger fires at commit, so a committed row
-- is always positioned), it is a no-op for the data. It does NOT backfill; a table that
-- somehow holds NULL positions will fail the SET NOT NULL below, loudly, which is the
-- intended behaviour rather than a silent dense-chain corruption.

BEGIN;

DROP TRIGGER IF EXISTS trg_audit_chain_clear ON public.audit_logs;
DROP FUNCTION IF EXISTS public.audit_chain_clear_position();

DROP TRIGGER IF EXISTS trg_audit_chain_append ON public.audit_logs;

CREATE OR REPLACE FUNCTION public.audit_chain_append()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    v_seq  BIGINT;
    v_prev TEXT;
    v_hash TEXT;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext('audit_logs.chain'));
    SELECT a.chain_seq, a.row_hash INTO v_seq, v_prev
      FROM public.audit_logs a
     ORDER BY a.chain_seq DESC
     LIMIT 1;
    v_seq := COALESCE(v_seq, 0) + 1;
    v_hash := encode(digest(
        COALESCE(v_prev, '') || '|' || NEW.id::text || '|' || NEW.action || '|' ||
        COALESCE(NEW.entity_type, '') || '|' || COALESCE(NEW.entity_id::text, '') || '|' ||
        COALESCE(NEW.metadata::text, '') || '|' || NEW.created_at::text, 'sha256'), 'hex');
    NEW.chain_seq := v_seq;
    NEW.prev_hash := v_prev;
    NEW.row_hash := v_hash;
    RETURN NEW;
END;
$function$;

CREATE TRIGGER trg_audit_chain_append
    BEFORE INSERT ON public.audit_logs
    FOR EACH ROW EXECUTE FUNCTION public.audit_chain_append();

ALTER TABLE public.audit_logs
    ALTER COLUMN chain_seq SET NOT NULL,
    ALTER COLUMN prev_hash SET NOT NULL,
    ALTER COLUMN row_hash SET NOT NULL;

CREATE OR REPLACE FUNCTION public.forbid_audit_mutation()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
    RAISE EXCEPTION 'audit_logs is append-only (attempted % on row %)',
        TG_OP, COALESCE(OLD.id::text, '?')
        USING ERRCODE = 'integrity_constraint_violation';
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
    SELECT a.chain_seq, a.row_hash INTO v_seq, v_hash
      FROM public.audit_logs a
     ORDER BY a.chain_seq DESC
     LIMIT 1;
    IF v_seq IS NULL THEN
        RETURN;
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

COMMIT;
