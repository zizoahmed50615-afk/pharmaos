-- 20261229001400 — down: a closed drawer keeps no stored Z
--
-- The session, its counts, its discrepancy and its close time are untouched; what is lost is the
-- exact sheet that was printed, and the report goes back to recomputing it with the frozen
-- expected_cash it always had.
--
-- So this refuses while any session carries a stored document, with the count: a pharmacy that has
-- signed Z sheets would silently start printing different ones.

DO $$
DECLARE carried bigint;
BEGIN
    SELECT count(*) INTO carried FROM cash_sessions WHERE z_document IS NOT NULL;
    IF carried > 0 THEN
        RAISE EXCEPTION
            'refusing to drop stored Z documents: % closed session(s) carry the sheet that was signed', carried;
    END IF;
END $$;

ALTER TABLE cash_sessions
    DROP COLUMN IF EXISTS z_document;
