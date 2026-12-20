-- 20261219000500 — ONE OPEN DRAWER PER TILL, AND A CLOSE THAT CAN BE RETRIED
--
-- The drawer's uniqueness was per CASHIER: uq_cash_sessions_open_per_cashier is
-- (branch_id, cashier_id) WHERE status='open'. Nothing stopped two cashiers opening two
-- sessions on the SAME till, and the money consequence is not a duplicate row: a sale
-- resolves its drawer by the till the client stands at and takes the LATEST open session
-- there (cashier_service.resolve_sale_drawer, order by opened_at desc limit 1). So with two
-- sessions open on one physical drawer, every sale lands in the newer one and the older
-- closes against a summary that never saw the cash that went into the same drawer - a Z
-- report showing a variance that is not real, which is the one thing it must never do.
--
-- A till is a physical drawer. One open session per drawer, enforced by the database.
CREATE UNIQUE INDEX IF NOT EXISTS uq_cash_sessions_open_per_till
    ON cash_sessions (branch_id, till_id)
    WHERE status = 'open' AND NOT is_deleted AND till_id IS NOT NULL;

-- F-05 for the close. A close retried after a lost response used to answer 409
-- SESSION_NOT_OPEN - the screen showed an error for its own success, and the cashier could
-- not tell that from a manager having closed the drawer underneath them. The same key pair
-- the six movements carry, so a retry answers the frozen figures.
ALTER TABLE cash_sessions
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS idempotency_fingerprint VARCHAR(64);

CREATE UNIQUE INDEX IF NOT EXISTS uq_cash_sessions_idempotency_key
    ON cash_sessions (branch_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
