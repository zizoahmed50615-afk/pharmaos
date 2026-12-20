-- 20261212001100 — TOTP for the owner account (F-08c)
--
-- ASVS 2.2.4 / 4.3.1: the account that can create users, change prices and restore
-- a backup was protected by a password alone. A pharmacy owner's password is
-- typed on a shared counter machine, in front of staff and customers, so it is
-- the credential most likely to be seen. The owner now enrols a TOTP secret and
-- a password alone no longer signs that account in.
--
-- The secret is stored ENCRYPTED (AES-GCM through security/crypto, key in the
-- OS keystore) rather than in the clear: a stolen database file must not be
-- enough to mint codes. `last_used_step` is the replay guard — a TOTP code is
-- valid for its 30-second step, and without this a code seen over a shoulder
-- could be used twice inside that window.
--
-- Recovery codes are stored as argon2id hashes (same hasher as passwords), ten
-- per enrolment, single use. A lost phone is recovered with one of them instead
-- of disabling the second factor for everyone.

CREATE TABLE IF NOT EXISTS user_totp (
    user_id          UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    secret_encrypted BYTEA NOT NULL,
    confirmed_at     TIMESTAMPTZ,
    last_used_step   BIGINT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS user_recovery_codes (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code_hash  TEXT NOT NULL,
    used_at    TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_user_recovery_codes_user
    ON user_recovery_codes (user_id) WHERE used_at IS NULL;
