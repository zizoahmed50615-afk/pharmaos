-- 20270101000100 — an approved opening balance takes the family's guard (the second path forgot the rule)
--
-- THE STATE THIS FIXES, MEASURED ON THE MIGRATED DATABASE rather than read off a list:
--
--   SELECT tgname FROM pg_trigger
--    WHERE tgrelid = 'opening_balances'::regclass AND NOT tgisinternal;   -- nothing
--   SELECT privilege_type FROM information_schema.role_table_grants
--    WHERE grantee = 'app_user' AND table_name = 'opening_balances';      -- DELETE, INSERT, SELECT, UPDATE
--
-- The router exposes state, export, draft, approve and reverse, and no edit or delete route, so the
-- API path is closed. That is exactly why this table needed the guard: the rule lived in one path
-- and the database was open to every other one. An approved opening balance is the first term of
-- every statement that follows it, and the reversal is computed FROM its stored lines — so a direct
-- UPDATE of `total_amount` or `lines`, or a DELETE of the row, rewrites day one and leaves the
-- ledger entries it posted describing a claim nobody approved.
--
-- THE PATTERN IS `supplier_ledger_entries`' (20261230000100): a trigger pair that fires for every
-- role including the owner, plus a privilege the least-privilege application role no longer holds.
-- The delete half is the family's own `forbid_financial_delete()`; the update half needs its own
-- function because this table has a lifecycle the column-list families do not:
--
--   draft       a claim. The screen corrects it in place — version, the total, the lines, the day,
--               the currency, the note (20261218000200, `save_draft`).
--   approved    the fact. From here the money is frozen and the only way to change it is a
--               reversing entry (which is what `reverse` writes) — the row itself takes one
--               one-way step, approved -> superseded, with the reason.
--   superseded  history. Nothing on it moves again.
--
-- A per-table mutable column list cannot say "these columns while it is a draft, those columns on
-- the way out", so the rule reads OLD.status and NEW.status and then applies the family's own
-- comparison — `to_jsonb(NEW) - mutable` against `to_jsonb(OLD) - mutable` — so every column not
-- named is frozen by construction rather than by remembering to list it.
--
-- WHAT MAY STILL MOVE, and why each is a workflow rather than a loophole:
--   draft -> draft        the claim itself: version, total_amount, lines, switch_date,
--                         currency_code, note, plus bookkeeping
--   draft -> approved     status, approved_by, approved_at, self_approved, idempotency_key,
--                         idempotency_fingerprint, plus bookkeeping — and NOTHING of the claim,
--                         so a signature cannot ride along with a last-moment edit
--   approved -> superseded  status, reversed_at, reversal_reason, plus bookkeeping
-- Everything else — every amount, every line, the day, the branch, the side, `is_deleted` — is
-- frozen, and there is no way back from approved to draft.

CREATE OR REPLACE FUNCTION forbid_opening_balance_rewrite()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    bookkeeping TEXT[] := ARRAY['updated_at', 'updated_by', 'sync_version'];
    -- The claim, while it is a claim.
    claim TEXT[] := bookkeeping || ARRAY[
        'version', 'total_amount', 'lines', 'switch_date', 'currency_code', 'note'
    ];
    -- The signature. The claim is deliberately absent: approval is not an edit.
    signature TEXT[] := bookkeeping || ARRAY[
        'status', 'approved_by', 'approved_at', 'self_approved',
        'idempotency_key', 'idempotency_fingerprint'
    ];
    -- The way out of an approved row: one one-way transition, with the reason it was undone.
    reversal TEXT[] := bookkeeping || ARRAY['status', 'reversed_at', 'reversal_reason'];
    mutable TEXT[];
BEGIN
    IF OLD.status = 'draft' AND NEW.status = 'draft' THEN
        mutable := claim;
    ELSIF OLD.status = 'draft' AND NEW.status = 'approved' THEN
        mutable := signature;
    ELSIF OLD.status = 'approved' AND NEW.status = 'superseded' THEN
        mutable := reversal;
    ELSE
        RAISE EXCEPTION
            'financial rows are append-only: correct opening_balances by a reversing entry, not by '
            'UPDATE (status % -> %)', OLD.status, NEW.status;
    END IF;

    IF (to_jsonb(NEW) - mutable) = (to_jsonb(OLD) - mutable) THEN
        RETURN NEW;
    END IF;

    RAISE EXCEPTION
        'financial rows are append-only: correct opening_balances by a reversing entry, not by '
        'UPDATE';
END;
$$;

-- The pair, for every role including the owner.
DROP TRIGGER IF EXISTS trg_opening_balances_no_update ON opening_balances;
CREATE TRIGGER trg_opening_balances_no_update
    BEFORE UPDATE ON opening_balances
    FOR EACH ROW EXECUTE FUNCTION forbid_opening_balance_rewrite();

DROP TRIGGER IF EXISTS trg_opening_balances_no_delete ON opening_balances;
CREATE TRIGGER trg_opening_balances_no_delete
    BEFORE DELETE ON opening_balances
    FOR EACH ROW EXECUTE FUNCTION forbid_financial_delete();

-- THE PRIVILEGE HALF. 20261212000300 granted `app_user` DELETE on every table and only the ledgers
-- written by then got it revoked; this table was not one of them. UPDATE stays: the draft, the
-- approval and the reversal are all UPDATEs, and the trigger above is what bounds them.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        RETURN;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.tables
               WHERE table_schema = 'public' AND table_name = 'opening_balances') THEN
        REVOKE DELETE ON opening_balances FROM app_user;
    END IF;
END;
$$;
