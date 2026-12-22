-- Down for 20261221000600_document_business_day.
--
-- The up migration added a column to three append-only financial tables, backfilled it
-- under a trigger-disable window, and indexed it. Nothing else was changed: the triggers
-- were re-enabled inside the up migration's own transaction, so there is no trigger state
-- to restore here. Undoing it drops the indexes and the columns, which is the whole of
-- what it added - the documents themselves and their created_at are untouched.
DROP INDEX IF EXISTS ix_invoices_branch_business_day;
DROP INDEX IF EXISTS ix_returns_branch_business_day;
DROP INDEX IF EXISTS ix_cash_sessions_branch_business_day;

ALTER TABLE invoices DROP COLUMN IF EXISTS business_day;
ALTER TABLE returns DROP COLUMN IF EXISTS business_day;
ALTER TABLE cash_sessions DROP COLUMN IF EXISTS business_day;
