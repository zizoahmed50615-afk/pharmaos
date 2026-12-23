-- 20261223000600 — who approved a return, when somebody else had to
--
-- WHY. A return is performed under `sales.return` (super_admin, branch_manager, pharmacist), and
-- the credit note has always carried `created_by` — who did it. What the product could not say is
-- who AUTHORIZED it, and those are different questions the moment a second person is involved:
-- a cashier's mistake corrected by the pharmacist, a refund above what the person at the counter
-- is trusted with, a manager signing off on a colleague's return.
--
-- THE RULE, and it is deliberately not "every return needs an approval": a pharmacist taking back
-- a pack from a customer is the normal case, and their own `sales.return` is the pharmacy's
-- delegation of it. `approved_by` therefore records a SEPARATE approval when one was used, and
-- stays NULL when the performer's own permission was the authority. The employee page reads both
-- facts: "performed under their own permission" and "approved by X" are different sentences and
-- the row has to be able to say either.
--
-- A SEPARATE APPROVAL CANNOT BE THE SAME PERSON. `approved_by = created_by` would be a row that
-- claims a separation of duties that did not happen, so the database refuses it.
--
-- The approval is also linked into the ledger (`services/event_log`): the approver's own timeline
-- shows the return as something they authorized, which is the question the employee phase asks.

ALTER TABLE returns
    ADD COLUMN IF NOT EXISTS approved_by UUID REFERENCES users(id),
    ADD COLUMN IF NOT EXISTS approved_at TIMESTAMPTZ;

COMMENT ON COLUMN returns.approved_by IS
    'Who authorized this return when a second person did. NULL when the performer acted under '
    'their own sales.return - the normal case, not a missing approval.';

ALTER TABLE returns DROP CONSTRAINT IF EXISTS ck_return_approval_complete;
ALTER TABLE returns
    ADD CONSTRAINT ck_return_approval_complete CHECK (
        (approved_by IS NULL AND approved_at IS NULL)
        OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)
    );

ALTER TABLE returns DROP CONSTRAINT IF EXISTS ck_return_approval_is_separate;
ALTER TABLE returns
    ADD CONSTRAINT ck_return_approval_is_separate CHECK (
        approved_by IS NULL OR created_by IS NULL OR approved_by <> created_by
    );

-- The employee page reads "the returns this person approved".
CREATE INDEX IF NOT EXISTS ix_returns_approved_by
    ON returns (approved_by, created_at DESC)
    WHERE approved_by IS NOT NULL;
