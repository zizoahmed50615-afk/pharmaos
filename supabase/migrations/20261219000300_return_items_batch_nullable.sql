-- 20261219000300_return_items_batch_nullable.sql
-- The mirror of 20261218000100 on the return side: if a sold slice can come from no batch, a
-- returned slice can too. A customer handing back 40 units of an oversold line returns units
-- that were never on a shelf, so there is no batch to credit - and the credit note must still
-- list what came back, or the customer's money and the record of the return disagree.
--
-- The stock effect is handled in return_service: an unbatched return decrements
-- oversell_variances.shortfall_returned and touches no batch and no cache. A NULL batch here
-- means "this return came from no shelf", never "the batch was lost" - the service refuses a
-- return whose batched item no longer resolves its batch, which is the other case.

ALTER TABLE return_items
    ALTER COLUMN batch_id DROP NOT NULL;

COMMENT ON COLUMN return_items.batch_id IS
    'The lot the returned units go back to, or NULL when the sold slice came from no batch '
    '(an acknowledged oversell). NULL never means the lot was lost.';
