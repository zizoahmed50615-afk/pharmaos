-- 20261212000600 — a finding must name what happened, once
--
-- `audit_chain_verify()` counted rows and compared each row's position with a
-- counter that never resynchronised. One hole therefore flagged every later row
-- as a gap: a ledger with 46 holes reported 496 problems, and the support report
-- could not tell a single deleted row from a long tail of noise. The counter now
-- resynchronises on the row it just reported, so a hole is named exactly once
-- and the rows after it are judged on their own links and hashes.
--
-- The hash check also stops cascading: the link check compares stored hashes
-- (the structural chain), and the content check compares a row's stored hash
-- with its recomputed one. A row whose content was rewritten is reported on its
-- own line, and the rows after it still link to it, because they do.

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
            -- Judge the rest of the ledger from where it actually is: one
            -- missing row is one finding, not one finding per later row.
            v_expected := r.chain_seq;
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
