-- 20261222160000_return_item_condition_enforced.sql
--
-- THE OWNER'S RULE WAS HELD BY THE SERVICE AND ONLY HALF BY THE DATABASE.
--
-- 20261218000150 taught return_items to carry what the pharmacist said about the
-- pack (condition) and what the build did with it (stock_disposition), and paired
-- the two in chk_return_items_stock_disposition. What it could not do is say WHY
-- in a way a person reading the error could act on: every refusal was PostgreSQL's
-- generic check-constraint violation, which names a constraint rather than a rule and
-- says nothing about the pack in the pharmacist's hand.
--
-- This migration does two things.
--
-- 1. IT WIDENS THE PAIR BY ONE VALUE. A line returned from an oversold sale came
--    from NO batch: the shelf held less than the sale, the customer handed the
--    units back, and the build decrements oversell_variances.shortfall_returned
--    instead of moving a stock row (return_service, the item.batch_id IS NULL
--    branch). That line now records the condition the caller gave it, and its
--    disposition is 'not_restocked_unbatched': no shelf moved, because there was
--    no shelf to move. 'restocked' would have been the lie that unit went back on
--    a shelf that never held it. Before this, such a row was written with both
--    columns NULL - indistinguishable from a return recorded before the columns
--    existed - so the return report grouped a line the pharmacist had answered
--    under "(not recorded)".
--
-- 2. IT MAKES THE TIE A SENTENCE. A row that records what the build did with the
--    units must record what the pharmacist said about them: the condition is the
--    only thing that decides whether a returned unit may be sold again, so a
--    disposition with no condition behind it is a restock nobody can defend. The
--    CHECK already refused the pairs it knew about; it never explained itself, and
--    a caller that caught the violation could not tell the pharmacist which pack
--    it was about. The trigger raises the rule in words, with the line's own id.
--
-- EXISTING ROWS. A row that already carries a disposition and a NULL condition -
-- the shape the service wrote for every unbatched return until 2026-12-22 - would
-- fail a validating constraint. The trigger fires on INSERT, and on UPDATE only
-- when condition or stock_disposition is actually written, so it never scans and
-- never rewrites what is already stored: those rows are the record of what
-- happened, and back-filling a condition onto them would invent a statement nobody
-- made, exactly as 20261218000150 refused to invent 'sound' for the rows that
-- predate the column. On a fresh database the count is zero; on a live one the
-- migration leaves every such row untouched and the trigger applies to what is
-- written from here.

ALTER TABLE return_items DROP CONSTRAINT IF EXISTS chk_return_items_stock_disposition;

ALTER TABLE return_items
    ADD CONSTRAINT chk_return_items_stock_disposition
        CHECK (
            (condition IS NULL AND stock_disposition IS NULL)
            OR (condition = 'sound' AND stock_disposition IN ('restocked', 'not_restocked_unbatched'))
            OR (condition = 'damaged' AND stock_disposition IN ('damaged_not_sellable', 'not_restocked_unbatched'))
            OR (condition = 'unrecorded' AND stock_disposition IN ('held_for_inspection', 'not_restocked_unbatched'))
        );

COMMENT ON COLUMN return_items.stock_disposition IS
    'restocked for a sound line, damaged_not_sellable for a damaged one, held_for_inspection for an unrecorded one, not_restocked_unbatched for a line that came from no batch (an acknowledged oversell) and therefore moved no stock row; constrained to agree with condition, and a disposition may not be written without one (20261222160000).';

-- The rule in words. ERRCODE 23514 (check_violation) so a caller that already
-- handles the CHECK keeps handling this, and the MESSAGE carries the sentence and
-- the row, which is what a person needs to find the pack.
CREATE OR REPLACE FUNCTION return_items_disposition_needs_condition()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    IF NEW.stock_disposition IS NOT NULL AND NEW.condition IS NULL THEN
        RAISE EXCEPTION USING
            ERRCODE = '23514',
            MESSAGE = format(
                'return_items line %s records a stock disposition (%s) with no condition: '
                'what the pharmacist said about the pack is what decides whether it can be '
                'sold again, so the condition must be recorded with the disposition',
                COALESCE(NEW.id::text, '(new)'),
                NEW.stock_disposition
            ),
            HINT = 'Write sound, damaged or unrecorded on the returned line. NULL is only '
                   'for a return recorded before 20261218000150, where nobody was asked.';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_return_items_disposition_needs_condition ON return_items;
CREATE TRIGGER trg_return_items_disposition_needs_condition
    BEFORE INSERT OR UPDATE OF condition, stock_disposition ON return_items
    FOR EACH ROW EXECUTE FUNCTION return_items_disposition_needs_condition();
