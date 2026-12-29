-- 20261229000400 — down: a stocktake approval keeps no retry key and reports no counts
--
-- The key is the same shape as the other two money routes. The three counts are different: they
-- record what the approval DID (how many diffs moved stock, how many counted lines matched and
-- moved nothing, how many controlled-substance rows were written), and nothing else in the schema
-- can reconstruct them - the session afterwards does not say what its own approval did. Dropping
-- them is therefore not recoverable by re-reading anything, which is why the guard refuses while
-- any session carries an approval rather than only while one carries a key: an approved session
-- that loses its counts can never answer its own replay correctly again.

DO $$
DECLARE approved bigint;
DECLARE keyed bigint;
BEGIN
    SELECT count(*) INTO approved FROM stocktake_sessions WHERE status = 'approved';
    SELECT count(*) INTO keyed FROM stocktake_sessions WHERE idempotency_key IS NOT NULL;
    IF keyed > 0 OR approved > 0 THEN
        RAISE EXCEPTION
            'refusing to drop the approval record: % approved session(s), % carrying a retry key; their counts exist only on these columns and cannot be recomputed from the session', approved, keyed;
    END IF;
END $$;

ALTER TABLE stocktake_sessions
    DROP COLUMN IF EXISTS controlled_rows_count,
    DROP COLUMN IF EXISTS zero_diff_skipped_count,
    DROP COLUMN IF EXISTS applied_count,
    DROP COLUMN IF EXISTS idempotency_fingerprint,
    DROP COLUMN IF EXISTS idempotency_key;
