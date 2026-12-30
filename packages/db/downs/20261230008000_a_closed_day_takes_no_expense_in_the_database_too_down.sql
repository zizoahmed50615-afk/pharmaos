-- 20261230008000 down - the day rule goes back to being the service's alone.
--
-- WHAT IS LOST. The trigger and its function are the only thing this migration adds; dropping them
-- leaves every row where it is. What goes with them is the database half of plan ٣.٧: after this, a
-- write path that never loads expense_service can date an expense into a day whose drawer was
-- counted and whose totals were reported, which is exactly the hole the migration closed. Nothing
-- is refused by the down and nothing is deleted - there is no data to lose, only a guard to lose,
-- and a down that refused to run while some row existed would be inventing a condition the up never
-- had.
--
-- THE MONTH TWIN IS NOT TOUCHED. trg_expenses_respect_the_closed_period belongs to 20261230000400
-- and stays: this down takes back what this migration created and nothing else, because a down that
-- reaches into another migration's objects is a second migration in disguise.

DROP TRIGGER IF EXISTS trg_expenses_respect_the_closed_day ON expenses;
DROP FUNCTION IF EXISTS expenses_respect_the_closed_day();
