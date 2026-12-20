-- Down for 20261212001900_anchor_verifies_before_sealing.sql
--
-- Restores the sealing function that does not check the chain first: it seals
-- whatever the head is. That is the previous behaviour, and a rollback has to
-- restore it rather than keep the stricter one silently.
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
BEGIN
    SELECT a.chain_seq, a.row_hash INTO v_head, v_head_hash
      FROM audit_logs a ORDER BY a.chain_seq DESC LIMIT 1;
    IF v_head IS NULL THEN
        RETURN;  -- an empty ledger has no head to seal
    END IF;

    SELECT c.chain_seq, c.created_at INTO v_last_seq, v_last_at
      FROM audit_chain_anchors c ORDER BY c.chain_seq DESC, c.created_at DESC LIMIT 1;

    IF v_last_seq IS NOT NULL AND v_last_seq >= v_head THEN
        RETURN;  -- nothing new since the newest seal: nothing to do
    END IF;

    v_newer := v_head - COALESCE(v_last_seq, 0);

    -- Seal when the head moved AND either the clock or the row count says the
    -- unsealed window is big enough to matter. A first seal (no anchor yet) is
    -- always due: that is the blind window this migration exists to close.
    IF v_last_seq IS NULL
       OR v_newer >= p_max_rows
       OR v_last_at IS NULL
       OR v_last_at <= NOW() - make_interval(mins => p_max_age_minutes) THEN
        INSERT INTO audit_chain_anchors (reason, chain_seq, row_hash)
        VALUES (COALESCE(p_reason, 'cadence'), v_head, v_head_hash);
        chain_seq := v_head;
        row_hash := v_head_hash;
        RETURN NEXT;
    END IF;
END;
$$ LANGUAGE plpgsql;
