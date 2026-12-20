-- 20261212001900 — a seal is a claim about the chain, so check the chain first
--
-- audit_chain_anchor_if_due() seals whatever the head of audit_logs happens to
-- be. If the chain underneath is broken - a row edited, a row removed, a hash
-- that does not link - the seal still gets written, and it says "this is what the
-- ledger was" over rows that no longer prove anything. That is worse than no seal:
-- the next reader sees a fresh anchor and concludes the ledger is fine.
--
-- So the function now verifies before it vouches. A broken chain is refused, with
-- a warning, and no seal is written. Refusing is the honest answer rather than a
-- loud failure at boot: the cadence keeps running, the ledger keeps working, and
-- the broken chain is reported by the audit_chain_broken alert and by the health
-- endpoint, which are the places a person looks.
--
-- The whole chain is checked, not only the rows newer than the last seal: the
-- hashes link forward, so a break at any position makes every later hash a
-- statement about forged data.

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
    -- always due: that is the blind window this cadence exists to close.
    IF v_last_seq IS NULL
       OR v_newer >= p_max_rows
       OR v_last_at IS NULL
       OR v_last_at <= NOW() - make_interval(mins => p_max_age_minutes) THEN
        -- Verify before vouching: a seal over a broken chain is a false statement.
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
