-- 20261229000400 — approving a stocktake keeps the client's retry key, and the numbers it reported
--
-- The third of the three money routes that received an Idempotency-Key and threw it away
-- (POST /stocktake/sessions/{id}/approve). The stock moves once and a repeat is a named 409, so the
-- stock was safe; the answer was not - a client whose response was lost retried into "the approval
-- stands and no second stock movement was written", an error for an operation that succeeded.
--
-- WHY THIS ONE ALSO NEEDS THREE COUNTS. A purchase return or an opening balance can answer a replay
-- by re-reading the document, because the document IS the answer. A stocktake approval reports what
-- the approval DID - how many diffs moved stock, how many counted lines matched and moved nothing,
-- and how many controlled-substance rows it wrote. Those numbers exist only at the moment of
-- approval and are not derivable from the session afterwards, so a replay that recomputed them
-- would be a different (and wrong) answer to the same question. They are stored here with the key.
--
-- Same shape as 20261229000200 and 20261229000300: the key and the fingerprint live on the row they
-- protect. No partial unique index - the session is named in the path and `_approve_once` loads it
-- under a lock.

ALTER TABLE stocktake_sessions
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS idempotency_fingerprint VARCHAR(64),
    ADD COLUMN IF NOT EXISTS applied_count INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS zero_diff_skipped_count INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS controlled_rows_count INTEGER NOT NULL DEFAULT 0;
