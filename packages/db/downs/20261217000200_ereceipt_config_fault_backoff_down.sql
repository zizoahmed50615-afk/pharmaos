-- 20261217000200_ereceipt_config_fault_backoff_down.sql
-- Remove the credential backoff: the partial index first, then the two columns.
-- Dropping config_fault_attempts forgets how many times the device failed to
-- authenticate, which is the point of reverting - the drain goes back to retrying
-- every waiting row at drain cadence.
DROP INDEX IF EXISTS idx_ereceipt_queue_next_attempt;
ALTER TABLE ereceipt_queue
    DROP COLUMN IF EXISTS next_attempt_at,
    DROP COLUMN IF EXISTS config_fault_attempts;
