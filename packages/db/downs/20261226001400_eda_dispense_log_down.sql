-- Manual inverse of 20261226001400_eda_dispense_log.sql.
--
-- The log is dropped with its trigger and indexes. What is lost is the record of what was
-- dispensed and how much of it carried a scanned pack serial - which is the only place an
-- unreportable dispense is visible. A rollback to a schema that did not have it is a rollback to a
-- product where such a dispense leaves no trace; that is the honest cost, and the reason this
-- table exists.
DROP INDEX IF EXISTS idx_tt_dispense_log_pending;
DROP INDEX IF EXISTS idx_tt_dispense_log_branch_day;
DROP TRIGGER IF EXISTS trg_tt_dispense_log_touch ON tt_dispense_log;
DROP TABLE IF EXISTS tt_dispense_log;
