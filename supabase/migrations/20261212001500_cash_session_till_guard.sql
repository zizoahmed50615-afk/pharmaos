-- 20261212001500 — a closed drawer cannot be moved to another counter (F-06b)
--
-- F-06 gave a cash session a till, which is what makes a per-counter Z report
-- possible. The column is mutable, though: an UPDATE could point a closed
-- session at a different till, and the two counters' reports would silently
-- re-shuffle — one counter's takings appearing in another's report after the
-- fact, with nothing on the row saying it moved.
--
-- Correcting the till of an OPEN session is legitimate: the gateway can place a
-- client a moment after the drawer opened, and a cashier can be handed the wrong
-- counter. Once the session is closed its numbers are frozen and the report it
-- produced has been printed and filed, so the counter it belongs to is frozen
-- with them.
--
-- The guard is a trigger, so it fires for every role (owner included) — the same
-- reasoning as the financial delete guards.
--
-- Why till_id stays nullable: sessions opened before the till registry existed,
-- and sessions opened by a client the gateway cannot place, are real. Making the
-- column NOT NULL would either refuse those drawers at the counter (a stock
-- problem turned into a queue) or force a guess about which counter they were on.
-- Instead the per-till report counts them as `unattributed` and the till status
-- screen lists them, so the gap is visible rather than papered over.

CREATE OR REPLACE FUNCTION forbid_closed_session_till_change()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF OLD.till_id IS DISTINCT FROM NEW.till_id
       AND (OLD.closed_at IS NOT NULL OR OLD.status = 'closed') THEN
        RAISE EXCEPTION
            'cash session % is closed: its counter cannot change (the Z report it produced was filed against till %)',
            OLD.id, COALESCE(OLD.till_id::text, 'none');
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_cash_session_till_immutable ON cash_sessions;
CREATE TRIGGER trg_cash_session_till_immutable
    BEFORE UPDATE ON cash_sessions
    FOR EACH ROW EXECUTE FUNCTION forbid_closed_session_till_change();
