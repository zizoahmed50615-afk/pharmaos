-- 20261219000500_user_permission_grants.sql
-- A permission granted to ONE PERSON on top of what their role gives them.
--
-- WHY THIS IS A TABLE AND NOT A WIDER ROLE. The owner's model for the roles screen is
-- person-first: pick a person, see what they can actually do, then add what they need
-- («١. اختيار المستخدم ٢. صلاحيته الفعلية ٣. إضافة صلاحيات»). Until this migration a
-- user's permissions were entirely derived from `users.role_id` - one role per person
-- (20260711000400_users_role.sql: "it defines NO user_roles junction") - so the only way
-- to let Sara also do returns was to give her a role she does not have. That widens
-- everything she can do in order to answer a question about one thing.
--
-- THE SECOND SOURCE OF TRUTH IS THE POINT, AND THE REASON COLUMN IS WHAT PAYS FOR IT.
-- A grant that widens authorisation must be explainable later, so `reason` is NOT NULL and
-- may not be blank: a row that cannot say why it exists is a row nobody can defend in an
-- audit. `granted_by` and `created_at` say who. Revocation is a pair of columns rather
-- than a delete, because a permission that was taken away is part of the record - an
-- absence cannot be listed.
--
-- EXPIRY IS OPTIONAL, DELIBERATELY. A permanent extra is legitimate (a trusted cashier who
-- also does returns should not be re-granted monthly), and forcing a date would make people
-- type a far future one, which is worse than no date at all. NULL means "no expiry", and it
-- is a different fact from "expired".
--
-- ONE ACTIVE GRANT PER (user, permission). The unique index is partial, so revoking and
-- re-granting the same permission is two rows and both stay in the history, while the
-- database refuses the state where one person holds the same extra twice.

CREATE TABLE IF NOT EXISTS user_permission_grants (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id),
    permission_id UUID NOT NULL REFERENCES permissions(id),
    reason TEXT NOT NULL,
    expires_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ,
    revoked_by UUID REFERENCES users(id),
    is_deleted BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version BIGINT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES users(id),
    updated_by UUID REFERENCES users(id),
    CONSTRAINT user_permission_grants_reason_not_blank CHECK (btrim(reason) <> ''),
    -- A revocation is a time AND a person, or neither. One without the other is a row that
    -- cannot answer who took the permission away.
    CONSTRAINT user_permission_grants_revoked_pair CHECK ((revoked_at IS NULL) = (revoked_by IS NULL))
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_user_permission_grant_active
    ON user_permission_grants (user_id, permission_id)
    WHERE revoked_at IS NULL AND is_deleted = FALSE;

-- The read the authorisation path makes on every guarded request: this person's live grants.
CREATE INDEX IF NOT EXISTS idx_user_permission_grants_live
    ON user_permission_grants (user_id)
    WHERE revoked_at IS NULL AND is_deleted = FALSE;

COMMENT ON TABLE user_permission_grants IS
    'A permission granted to one user on top of their role. reason is mandatory: a widening of authority that cannot say why it exists is a widening nobody can defend later.';
COMMENT ON COLUMN user_permission_grants.expires_at IS
    'NULL means no expiry. An expired grant stops authorising without being revoked - it is history, not an absence.';
COMMENT ON COLUMN user_permission_grants.revoked_at IS
    'When it was taken away, with revoked_by. Rows are never deleted: a permission that was removed is part of the record.';
