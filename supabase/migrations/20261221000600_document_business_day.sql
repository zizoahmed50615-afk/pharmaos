-- The day a document belongs to is a fact recorded when it is issued.
--
-- Until now two things decided it. `pharmacy_today()` (timeutil) chose the day for
-- numbering, from the device timezone in the process at that moment; the reports chose
-- the day with `CAST(created_at AS date)` in the database session's timezone. When those
-- two disagree - a device whose timezone setting changes under an open shift, a clock that
-- steps back - a sale is numbered into one day and reported in another. That is not a
-- cosmetic mismatch: the number says which day's sequence it belongs to, and the Z is the
-- record of what that day took.
--
-- So each document records its own day at issue, and every report reads that value. There
-- is no default and no fallback: a document cannot be written without a day, and nothing
-- recomputes one later from a clock that may have moved since.
--
-- A session records its own day too, and NOT because it can be derived from its documents:
-- a drawer that opens at 23:50 and closes at 00:10 holds documents from two calendar days,
-- and the Z is about the session, so the session's day is the day it opened. Deriving it
-- from the documents would give the Z two possible answers and no way to choose.
--
-- Backfill: the existing rows get the day they were always reported under - created_at (or
-- opened_at) cast in the session's timezone, which is the device's timezone on a device.

-- The financial tables are append-only (a trigger refuses UPDATE on them), which is
-- exactly the rule this backfill has to step around: the column is new, so every
-- existing row needs its day filled once. The triggers are disabled for the duration
-- of the backfill and re-enabled immediately - inside the migration's transaction, so
-- a failure leaves them enabled and nothing half-filled.
ALTER TABLE invoices DISABLE TRIGGER USER;
ALTER TABLE invoices ADD COLUMN IF NOT EXISTS business_day date;
UPDATE invoices
   SET business_day = (created_at AT TIME ZONE current_setting('TimeZone'))::date
 WHERE business_day IS NULL;
ALTER TABLE invoices ALTER COLUMN business_day SET NOT NULL;
ALTER TABLE invoices ENABLE TRIGGER USER;

ALTER TABLE returns DISABLE TRIGGER USER;
ALTER TABLE returns ADD COLUMN IF NOT EXISTS business_day date;
UPDATE returns
   SET business_day = (created_at AT TIME ZONE current_setting('TimeZone'))::date
 WHERE business_day IS NULL;
ALTER TABLE returns ALTER COLUMN business_day SET NOT NULL;
ALTER TABLE returns ENABLE TRIGGER USER;

ALTER TABLE cash_sessions DISABLE TRIGGER USER;
ALTER TABLE cash_sessions ADD COLUMN IF NOT EXISTS business_day date;
UPDATE cash_sessions
   SET business_day = (opened_at AT TIME ZONE current_setting('TimeZone'))::date
 WHERE business_day IS NULL;
ALTER TABLE cash_sessions ALTER COLUMN business_day SET NOT NULL;
ALTER TABLE cash_sessions ENABLE TRIGGER USER;

-- The reports group and filter by it, so it is indexed per branch the way the cast was.
CREATE INDEX IF NOT EXISTS ix_invoices_branch_business_day
    ON invoices (branch_id, business_day);
CREATE INDEX IF NOT EXISTS ix_returns_branch_business_day
    ON returns (branch_id, business_day);
CREATE INDEX IF NOT EXISTS ix_cash_sessions_branch_business_day
    ON cash_sessions (branch_id, business_day);
