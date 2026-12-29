-- One row per job run, including the runs that did nothing.
--
-- THE DEFECT. The inventory header prints «آخر حجر تلقائي: {date}» - when the product
-- last quarantined expired stock BY ITSELF - and it read that from the stock ledger:
-- MAX(created_at) over expiry_writeoff movements whose reason was 'expiry_sweep'. Two
-- ways that line said something untrue. The manual button calls the same service and
-- wrote the same reason, so a person pressing it moved a line that says "automatic".
-- And a sweep that finds nothing writes no movement at all, so a shelf where nothing
-- expires for a week showed a date a week old while the cadence had run every midnight:
-- silence read as failure, which is the reading that gets a working job reported broken.
--
-- A run is a fact about the job; a movement is a fact about a batch. The label needs the
-- first, and the ledger cannot carry it: an expiry_writeoff row is per batch, and a run
-- that quarantined nothing has no batch to hang a row on. So each invocation records
-- itself here. Same shape and same reasoning as privacy_retention_runs (20261220000400):
-- "we looked and found nothing" is a different fact from "we never looked".
CREATE TABLE IF NOT EXISTS maintenance_runs (
    id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job       TEXT NOT NULL,
    trigger   TEXT NOT NULL,
    ran_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    outcome   JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT maintenance_runs_trigger
        CHECK (trigger IN ('auto', 'boot', 'cli', 'manual'))
);

-- The read is always "newest run of this job, by this class of trigger".
CREATE INDEX IF NOT EXISTS idx_maintenance_runs_job_ran_at
    ON maintenance_runs (job, ran_at DESC);

COMMENT ON TABLE maintenance_runs IS
    'One row per maintenance-job invocation, with what started it. A job that ran and found nothing must be distinguishable from a job that never ran, because the screen states when it last ran.';
