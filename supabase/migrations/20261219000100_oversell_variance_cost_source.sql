-- 20261219000100_oversell_variance_cost_source.sql
-- An audited number without its provenance is a number nobody can defend.
--
-- oversell_variances.unit_cost is frozen at the sale, which is right, but it records ONE number
-- and nothing about where it came from. Two years from now somebody looks at a variance valued
-- at 2.0000 and asks why, and there is no way to answer: was it this branch's last purchase,
-- another branch's, or a default? The same failure as a refusal code that does not name the
-- permission: the figure is right and the reader cannot check it.
--
-- unit_cost_source names the place the cost came from, and unit_cost_batch_id names the batch
-- when there was one. Three values, because those are the three cases the code distinguishes:
--
--   branch_last_batch        the most recent batch of this medicine IN THIS BRANCH
--   other_branch_last_batch  the most recent batch of this medicine elsewhere - a real cost from
--                            the same chain beats a zero, but it is not this branch's own price
--   none                     no batch of this medicine anywhere carries a cost. There is no
--                            medicine-level default in the catalog to fall back to, so this is
--                            stated rather than valued at zero and left to look like a free unit.
--
-- A zero unit_cost is only legal with source 'none': a zero that claims to come from a batch is
-- a batch with no cost, and the two must not be readable as the same row.

ALTER TABLE oversell_variances
    ADD COLUMN unit_cost_source TEXT NOT NULL DEFAULT 'branch_last_batch',
    ADD COLUMN unit_cost_batch_id UUID REFERENCES medication_batches(id);

ALTER TABLE oversell_variances
    ADD CONSTRAINT chk_oversell_cost_source
    CHECK (unit_cost_source IN ('branch_last_batch', 'other_branch_last_batch', 'none'));

ALTER TABLE oversell_variances
    ADD CONSTRAINT chk_oversell_cost_source_value
    CHECK (
        (unit_cost_source = 'none' AND unit_cost = 0)
        OR (unit_cost_source <> 'none' AND unit_cost > 0)
    );

-- The batch id is present exactly when a batch supplied the cost.
ALTER TABLE oversell_variances
    ADD CONSTRAINT chk_oversell_cost_batch
    CHECK (
        (unit_cost_source = 'none' AND unit_cost_batch_id IS NULL)
        OR (unit_cost_source <> 'none')
    );

COMMENT ON COLUMN oversell_variances.unit_cost_source IS
    'Where unit_cost came from: branch_last_batch, other_branch_last_batch, or none (no batch '
    'of this medicine anywhere carries a cost - stated rather than valued at zero).';
COMMENT ON COLUMN oversell_variances.unit_cost_batch_id IS
    'The batch whose cost was used, when one supplied it. NULL only when source is none.';
