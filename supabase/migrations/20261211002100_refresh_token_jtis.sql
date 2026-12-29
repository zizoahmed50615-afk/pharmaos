-- 20261211002100_refresh_token_jtis.sql
-- Refresh-token reuse detection.
--
-- The refresh token was stateless: rotating it issued a new pair and left the old
-- token valid for its whole lifetime, so a stolen copy kept working for up to
-- seven days and nothing could tell the theft from a legitimate retry. Recording
-- each issued jti and marking it used on first presentation makes the second use
-- a refusal (and, in the service, a revocation of the family).
--
-- A token issued before this migration has no row, so the first refresh after the
-- upgrade asks the user to sign in again. That is the safe direction: unknown is
-- refused, not trusted.

CREATE TABLE IF NOT EXISTS refresh_token_jtis (
    jti UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    issued_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_refresh_token_jtis_user ON refresh_token_jtis (user_id);
CREATE INDEX IF NOT EXISTS idx_refresh_token_jtis_expiry ON refresh_token_jtis (expires_at);
