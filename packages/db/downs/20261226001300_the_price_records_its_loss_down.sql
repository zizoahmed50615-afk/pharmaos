-- Manual inverse of 20261226001300_the_price_records_its_loss.sql.
--
-- The view goes first, then the table it reads: dropping the table first would leave a view that
-- cannot be planned, and the down must leave a state the migrations before this one can run against.
--
-- What is lost on a rollback is the record of prices SET below cost. That is the honest cost of a
-- schema that did not have the table: keeping the rows would leave data no version of the
-- application can read or explain, and a loss ledger with one of its two halves missing is worse
-- than none, because it would answer "who caused this" with silence.
DROP VIEW IF EXISTS below_cost_ledger;
DROP TABLE IF EXISTS price_below_cost_acknowledgements;
