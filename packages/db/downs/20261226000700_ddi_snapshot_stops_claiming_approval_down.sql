-- Manual inverse. Roll the application back before running this file.
--
-- There is nothing to restore. The value this migration replaced was 307 clinically approved pairs
-- with no reviewer behind them - a false record, not a lost one - and writing it back would restore
-- the claim this migration exists to remove. A down that cannot be taken without telling a lie is
-- allowed to be a no-op; what it must not be is silent, which is why it says so here.
SELECT 1;
