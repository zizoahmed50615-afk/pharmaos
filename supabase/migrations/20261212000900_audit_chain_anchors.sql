-- 20261212000900 — a seal on the end of the audit chain (F-03)
--
-- `audit_chain_verify()` (20261212000200, corrected in 20261212000600) catches a
-- hole BETWEEN rows and a row whose content changed. It cannot catch the
-- deletion of the LAST row: the ledger that remains is shorter and perfectly
-- consistent, so it verifies clean. The owner role on a device can disable the
-- triggers, delete the last rows, re-enable them, and nothing in the database
-- says those rows ever existed.
--
-- The anchor closes that: every drawer close (the Z report the cashier prints
-- and keeps) writes the chain head here in the same transaction, and the printed
-- report carries the position and hash — so a copy of the seal exists outside the
-- database, on paper. `audit_chain_anchor_check()` then answers the question the
-- chain cannot: is the ledger still as long as the last thing we sealed, and is
-- the sealed row still the row it was?
--
-- What a seal does NOT cover, stated so nobody reads more into it: a seal is a
-- statement about the ledger UP TO the sealed position. Rows written after the
-- last seal are protected once the next drawer closes; until then deleting them
-- leaves a ledger that still satisfies every existing seal. That is why the seal
-- is taken at every close rather than once a day — the window is "since the last
-- drawer closed", and the printed report bounds it on paper.
--
-- The anchor table is append-only by the same database triggers as the ledger
-- itself (they fire for every role, owner included).

CREATE TABLE IF NOT EXISTS audit_chain_anchors (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    branch_id       UUID REFERENCES branches(id),
    cash_session_id UUID REFERENCES cash_sessions(id),
    reason          VARCHAR(40) NOT NULL DEFAULT 'session_close',
    chain_seq       BIGINT NOT NULL,
    row_hash        TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by      UUID REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS ix_audit_chain_anchors_seq
    ON audit_chain_anchors (chain_seq DESC);
CREATE INDEX IF NOT EXISTS ix_audit_chain_anchors_session
    ON audit_chain_anchors (cash_session_id);

CREATE TRIGGER trg_audit_anchors_immutable
    BEFORE UPDATE OR DELETE ON audit_chain_anchors
    FOR EACH ROW EXECUTE FUNCTION forbid_audit_mutation();

CREATE TRIGGER trg_audit_anchors_no_truncate
    BEFORE TRUNCATE ON audit_chain_anchors
    FOR EACH STATEMENT EXECUTE FUNCTION forbid_audit_truncate();

-- Seal the current head. Called inside the transaction that closes the drawer, so
-- the seal and the business fact it belongs to commit together or not at all.
CREATE OR REPLACE FUNCTION audit_chain_anchor(
    p_branch UUID,
    p_session UUID,
    p_reason VARCHAR,
    p_actor UUID
) RETURNS TABLE (chain_seq BIGINT, row_hash TEXT) AS $$
DECLARE
    v_seq  BIGINT;
    v_hash TEXT;
BEGIN
    SELECT a.chain_seq, a.row_hash INTO v_seq, v_hash
      FROM audit_logs a
     ORDER BY a.chain_seq DESC
     LIMIT 1;
    IF v_seq IS NULL THEN
        RETURN;  -- nothing written yet: there is no head to seal
    END IF;
    INSERT INTO audit_chain_anchors
        (branch_id, cash_session_id, reason, chain_seq, row_hash, created_by)
    VALUES
        (p_branch, p_session, COALESCE(p_reason, 'session_close'), v_seq, v_hash, p_actor);
    chain_seq := v_seq;
    row_hash := v_hash;
    RETURN NEXT;
END;
$$ LANGUAGE plpgsql;

-- Every anchor the ledger no longer satisfies. Empty is the healthy state.
CREATE OR REPLACE FUNCTION audit_chain_anchor_check()
RETURNS TABLE (anchor_id UUID, chain_seq BIGINT, problem TEXT) AS $$
DECLARE
    r      RECORD;
    v_head BIGINT;
    v_hash TEXT;
BEGIN
    SELECT COALESCE(MAX(a.chain_seq), 0) INTO v_head FROM audit_logs a;
    FOR r IN SELECT * FROM audit_chain_anchors ORDER BY chain_seq DESC LOOP
        IF v_head < r.chain_seq THEN
            anchor_id := r.id;
            chain_seq := r.chain_seq;
            problem := format(
                'tail truncated: the ledger ends at position %s, but position %s was sealed',
                v_head, r.chain_seq
            );
            RETURN NEXT;
            CONTINUE;
        END IF;
        SELECT a.row_hash INTO v_hash FROM audit_logs a WHERE a.chain_seq = r.chain_seq;
        IF v_hash IS NULL OR v_hash <> r.row_hash THEN
            anchor_id := r.id;
            chain_seq := r.chain_seq;
            problem := format(
                'sealed row changed: position %s no longer carries the hash that was sealed',
                r.chain_seq
            );
            RETURN NEXT;
        END IF;
    END LOOP;
END;
$$ LANGUAGE plpgsql STABLE;
