-- 20261212001400 — seal the chain on a clock too, not only at a drawer close (F-03b)
--
-- The first seal is taken when a drawer closes. Two windows stayed blind:
--
--   * before the FIRST close of a device's life, nothing is sealed at all, so
--     rows can be removed from the tail and every existing check passes;
--   * after the LAST close, rows written since are equally unsealed until the
--     next drawer closes — on a quiet day that can be hours.
--
-- This adds a cadence: a cheap function that seals the head when it has moved
-- and either the newest seal is older than the interval or more than N rows have
-- accumulated since. It is idempotent (it writes nothing when the head has not
-- moved), so a scheduler may call it as often as it likes.
--
-- It also answers the question a stale seal invites — "how much of the ledger is
-- newer than the newest seal?" — through audit_chain_anchor_gap(). That is a
-- measurement, not a verdict: an unsealed tail is normal between two cadence
-- ticks, and it is exactly the region a deletion would go unnoticed in.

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

-- How much of the ledger sits beyond the newest seal, and how old that seal is.
CREATE OR REPLACE FUNCTION audit_chain_anchor_gap()
RETURNS TABLE (
    sealed_seq BIGINT,
    head_seq BIGINT,
    rows_unsealed BIGINT,
    seal_age_minutes BIGINT
) AS $$
DECLARE
    v_head BIGINT;
    v_seq  BIGINT;
    v_at   TIMESTAMPTZ;
BEGIN
    SELECT COALESCE(MAX(a.chain_seq), 0) INTO v_head FROM audit_logs a;
    SELECT c.chain_seq, c.created_at INTO v_seq, v_at
      FROM audit_chain_anchors c ORDER BY c.chain_seq DESC, c.created_at DESC LIMIT 1;
    sealed_seq := v_seq;
    head_seq := v_head;
    rows_unsealed := v_head - COALESCE(v_seq, 0);
    seal_age_minutes := CASE
        WHEN v_at IS NULL THEN NULL
        ELSE (EXTRACT(EPOCH FROM (NOW() - v_at)) / 60)::BIGINT
    END;
    RETURN NEXT;
END;
$$ LANGUAGE plpgsql STABLE;
