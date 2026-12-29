-- 20261219000200_oversell_shortfall_returned.sql
-- A return must not rewrite what the sale recorded. The first shape let a return DECREMENT
-- oversell_variances.shortfall, which broke the row's own invariant
-- (quantity_allocated + shortfall = quantity_sold: 126 + 314 is not 480) and, worse, edited the
-- record of what the sale had done into the record of what was left. A variance row is evidence
-- of a past sale; a return is a later event.
--
-- So shortfall stays frozen at what the sale recorded, and shortfall_returned accumulates what
-- has come back since. Outstanding = shortfall - shortfall_returned, and the report reads both:
-- how wrong the map was that day, and how much of it has since been handed back.
--
-- Nothing returns to a stock row. These units never came off a shelf, so a return decrements the
-- outstanding figure and nothing else - the stock row is untouched, which is what keeps a
-- customer returning 480 of a 126-shelf sale from leaving the branch claiming 354 phantom units.

ALTER TABLE oversell_variances
    ADD COLUMN shortfall_returned DECIMAL(12,3) NOT NULL DEFAULT 0;

ALTER TABLE oversell_variances
    ADD CONSTRAINT chk_oversell_returned_within_shortfall
    CHECK (shortfall_returned >= 0 AND shortfall_returned <= shortfall);

COMMENT ON COLUMN oversell_variances.shortfall_returned IS
    'Units of the unbatched shortfall since handed back by customers. Never touches a stock row: '
    'these units never came off a shelf. Outstanding = shortfall - shortfall_returned.';
