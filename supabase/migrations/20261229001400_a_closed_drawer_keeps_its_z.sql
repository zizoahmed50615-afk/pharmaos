-- 20261229001400 — a closed drawer keeps the Z it printed
--
-- Part 5, row 5.11. The Z report was a LIVE recomputation with two frozen numbers bolted on:
-- expected_cash was frozen at close and post-close movements were shown beside it, but the payment
-- counts, the cash and card totals and the supplier-payment line were recomputed every time the
-- report was opened. So a Z reprinted a month later was not the sheet that was signed - it was the
-- same shift read through whatever had landed on it since.
--
-- cash_sessions.z_document stores the summary AS IT WAS COMPUTED at the moment of close. The report
-- reads it when it exists; a session still open, or one closed before this column, keeps the live
-- summary with the frozen expected it always had. The post-close figures stay live on purpose: they
-- are explicitly about what happened AFTER the sheet, and hiding them would be the opposite lie.

ALTER TABLE cash_sessions
    ADD COLUMN IF NOT EXISTS z_document JSONB;
