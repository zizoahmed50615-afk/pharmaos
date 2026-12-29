-- Manual inverse. Roll the application back before running this file.
--
-- The two columns are additive: an application rolled back past 2026-12-27 never reads them, so
-- keeping them would cost nothing. This inverse drops exactly what the migration added, because the
-- pairing check requires one and an inverse that does nothing is not an inverse.
--
-- WHAT THE DOWN DIRECTION LOSES, stated rather than implied: every row written since the migration
-- keeps its English sentence in last_error, so a row still says why it needs a human - in the
-- language it was written in, which is the defect the migration closed. Rolling forward again
-- cannot recover the codes: the facts that varied (the authority's message, the attempt count) were
-- only ever in the parameters.
DROP INDEX IF EXISTS ix_ereceipt_queue_last_error_code;
ALTER TABLE ereceipt_queue
    DROP COLUMN IF EXISTS last_error_params,
    DROP COLUMN IF EXISTS last_error_code;
