-- Down for 20261212000600_audit_chain_verify_findings.sql
--
-- Restores the counter that never resynchronised, so the verifier reports the
-- pre-20261212000600 way (a hole flags every later row).
CREATE OR REPLACE FUNCTION audit_chain_verify()
RETURNS TABLE (chain_seq BIGINT, id UUID, problem TEXT) AS $$
DECLARE
    r          RECORD;
    v_prev     TEXT := repeat('0', 64);
    v_expected BIGINT := 0;
    v_hash     TEXT;
BEGIN
    FOR r IN SELECT * FROM audit_logs ORDER BY chain_seq LOOP
        v_expected := v_expected + 1;
        IF r.chain_seq <> v_expected THEN
            chain_seq := r.chain_seq; id := r.id;
            problem := format('gap: expected position %s', v_expected);
            RETURN NEXT;
        END IF;
        IF r.prev_hash <> v_prev THEN
            chain_seq := r.chain_seq; id := r.id;
            problem := 'broken link: prev_hash does not match the previous row';
            RETURN NEXT;
        END IF;
        v_hash := audit_row_hash(r.chain_seq, r.id, r.action, r.actor_user_id, r.actor_username,
                                 r.branch_id, r.entity_type, r.entity_id, r.ip_address,
                                 r.metadata, r.created_at, r.prev_hash);
        IF r.row_hash <> v_hash THEN
            chain_seq := r.chain_seq; id := r.id;
            problem := 'hash mismatch: the row content changed after it was written';
            RETURN NEXT;
        END IF;
        v_prev := r.row_hash;
    END LOOP;
END;
$$ LANGUAGE plpgsql STABLE;
