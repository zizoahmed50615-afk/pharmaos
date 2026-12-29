-- Down for 20261212002000_anchor_verify_backoff.sql
--
-- Restores the sealing function that re-verifies the whole chain on every tick, and
-- drops the state table it no longer needs.
DROP TABLE IF EXISTS audit_chain_anchor_state;

-- The four-argument version this migration created has to go, or the restored
-- three-argument one would make every call ambiguous.
DROP FUNCTION IF EXISTS audit_chain_anchor_if_due(VARCHAR, INT, BIGINT, INT);

CREATE OR REPLACE FUNCTION audit_chain_anchor_if_due(
    p_reason VARCHAR DEFAULT 'cadence',
    p_max_age_minutes INT DEFAULT 60,
    p_max_rows BIGINT DEFAULT 200
) RETURNS TABLE (chain_seq BIGINT, row_hash TEXT) AS $$
DECLARE
    v_head      BIGINT;
    v_head_hash TEXT;
    v_last_seq  BIGINT;
    v_last_at   TIMESTAMPTZ;
    v_newer     BIGINT;
    v_problem   TEXT;
BEGIN
    SELECT a.chain_seq, a.row_hash INTO v_head, v_head_hash
      FROM audit_logs a ORDER BY a.chain_seq DESC LIMIT 1;
    IF v_head IS NULL THEN
        RETURN;
    END IF;

    SELECT c.chain_seq, c.created_at INTO v_last_seq, v_last_at
      FROM audit_chain_anchors c ORDER BY c.chain_seq DESC, c.created_at DESC LIMIT 1;

    IF v_last_seq IS NOT NULL AND v_last_seq >= v_head THEN
        RETURN;
    END IF;

    v_newer := v_head - COALESCE(v_last_seq, 0);

    IF v_last_seq IS NULL
       OR v_newer >= p_max_rows
       OR v_last_at IS NULL
       OR v_last_at <= NOW() - make_interval(mins => p_max_age_minutes) THEN
        SELECT v.problem INTO v_problem FROM audit_chain_verify() v LIMIT 1;
        IF v_problem IS NOT NULL THEN
            RAISE WARNING 'refusing to seal the audit chain: %', v_problem;
            RETURN;
        END IF;
        INSERT INTO audit_chain_anchors (reason, chain_seq, row_hash)
        VALUES (COALESCE(p_reason, 'cadence'), v_head, v_head_hash);
        chain_seq := v_head;
        row_hash := v_head_hash;
        RETURN NEXT;
    END IF;
END;
$$ LANGUAGE plpgsql;
