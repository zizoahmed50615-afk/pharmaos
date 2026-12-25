-- Manual inverse of 20261226001200_the_accent_is_one_of_ten.sql.
--
-- The column goes with the constraint, in that order: dropping the column would drop the constraint
-- anyway, but naming both is what makes the rollback read as the same decision in reverse. A person's
-- chosen accent is lost on a rollback, which is the honest cost of a schema that did not have the
-- column - keeping it would leave a database that no version of the application knows how to read.
ALTER TABLE user_preferences DROP CONSTRAINT IF EXISTS user_preferences_accent_check;
ALTER TABLE user_preferences DROP COLUMN IF EXISTS accent;
