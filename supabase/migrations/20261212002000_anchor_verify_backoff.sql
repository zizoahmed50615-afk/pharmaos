-- 20261212002000 — do not re-walk the whole ledger on every tick while it is broken
--
-- 20261212001900 made the sealing function verify the chain before it vouches for
-- it. Correct, and expensive during an incident: every cadence tick walks the entire
-- ledger, and a broken chain stays broken for as long as it takes a person to look.
--
-- This adds a backoff: after a refusal, the function does not verify again for
-- p_recheck_minutes (default 15). The state is a row, not a module variable, so a
-- restart does not reset the backoff and turn an incident into a verification storm.
--
-- Fifteen minutes because the cadence is a scheduler tick, not a request: a broken
-- chain is a human-scale incident, and four re-checks an hour is enough to notice
-- recovery quickly while bounding the work. It is also short enough that nobody
-- waits on it to act.
--
-- Nothing is masked. The refusal is still a refusal, the audit_chain_broken alert
-- still fires from the same check the health endpoint reports, and the health
-- endpoint still answers on every call - only the RE-verification is throttled, and
-- only while the chain is known to be broken.
--
-- Recovery is immediate in the sense that matters: the first verification that finds
-- the chain clean clears the state and seals on that same tick. There is no second
-- wait after the repair.

CREATE TABLE IF NOT EXISTS audit_chain_anchor_state (
    singleton      BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    last_refusal_at TIMESTAMPTZ,
    last_problem   TEXT,
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO audit_chain_anchor_state (singleton) VALUES (TRUE) ON CONFLICT DO NOTHING;

-- A new parameter makes this a NEW function, not a replacement: the three-argument
-- version would stay behind and every unqualified call would be ambiguous. Drop it
-- explicitly, so the signature the application calls is the only one there is.
DROP FUNCTION IF EXISTS audit_chain_anchor_if_due(VARCHAR, INT, BIGINT);

CREATE OR REPLACE FUNCTION audit_chain_anchor_if_due(
    p_reason VARCHAR DEFAULT 'cadence',
    p_max_age_minutes INT DEFAULT 60,
    p_max_rows BIGINT DEFAULT 200,
    p_recheck_minutes INT DEFAULT 15
) RETURNS TABLE (chain_seq BIGINT, row_hash TEXT) AS $$
DECLARE
    v_head        BIGINT;
    v_head_hash   TEXT;
    v_last_seq    BIGINT;
    v_last_at     TIMESTAMPTZ;
    v_newer       BIGINT;
    v_problem     TEXT;
    v_refused_at  TIMESTAMPTZ;
BEGIN
    SELECT a.chain_seq, a.row_hash INTO v_head, v_head_hash
      FROM audit_logs a ORDER BY a.chain_seq DESC LIMIT 1;
    IF v_head IS NULL THEN
        RETURN;
    END IF;

    SELECT c.chain_seq, c.created_at INTO v_last_seq, v_last_at
      FROM audit_chain_anchors c ORDER BY c.chain_seq DESC, c.created_at DESC LIMIT 1;

    IF v_last_seq IS NOT NULL AND v_last_seq >= v_head THEN
        RETURN;  -- nothing new since the newest seal
    END IF;

    v_newer := v_head - COALESCE(v_last_seq, 0);

    IF v_last_seq IS NULL
       OR v_newer >= p_max_rows
       OR v_last_at IS NULL
       OR v_last_at <= NOW() - make_interval(mins => p_max_age_minutes) THEN
        -- A known-broken chain is not re-walked on every tick. The refusal stands;
        -- only the check that produced it is throttled.
        SELECT s.last_refusal_at INTO v_refused_at
          FROM audit_chain_anchor_state s WHERE s.singleton;
        IF v_refused_at IS NOT NULL
           AND v_refused_at > NOW() - make_interval(mins => p_recheck_minutes) THEN
            RETURN;
        END IF;

        SELECT v.problem INTO v_problem FROM audit_chain_verify() v LIMIT 1;
        IF v_problem IS NOT NULL THEN
            UPDATE audit_chain_anchor_state
               SET last_refusal_at = NOW(), last_problem = v_problem, updated_at = NOW()
             WHERE singleton;
            RAISE WARNING 'refusing to seal the audit chain: %', v_problem;
            RETURN;
        END IF;

        -- Verified clean: forget the refusal and seal on this same tick.
        UPDATE audit_chain_anchor_state
           SET last_refusal_at = NULL, last_problem = NULL, updated_at = NOW()
         WHERE singleton;

        INSERT INTO audit_chain_anchors (reason, chain_seq, row_hash)
        VALUES (COALESCE(p_reason, 'cadence'), v_head, v_head_hash);
        chain_seq := v_head;
        row_hash := v_head_hash;
        RETURN NEXT;
    END IF;
END;
$$ LANGUAGE plpgsql;
