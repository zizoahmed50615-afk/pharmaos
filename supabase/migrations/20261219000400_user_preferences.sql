-- 20261219000400_user_preferences.sql
-- Per-user preferences: the theme, the text size and the language.
--
-- WHY A TABLE WHEN THE APP ALREADY HAS THESE ON THE DEVICE. The settings screen now has two
-- scopes: the pharmacy's (branch data, tax, licence - the owner's) and the person's. The person's
-- three choices used to be device-local, which was right while the app ran on one pharmacy machine
-- and one person used it. On a shared counter two people sign in on the same machine, and the
-- device value then belongs to whoever was there first: the pharmacist reads at the cashier's text
-- size and the language is whatever the last login left. «لكل مستخدم» is a different promise, and
-- this table is the store that can keep it.
--
-- The device keeps its copy as a FIRST PAINT ONLY: the shell reads localStorage before the session
-- loads so the screen does not flash the wrong theme, then the server value wins. The local value
-- is migrated here on the first load after the update - not ignored, because ignoring it would
-- silently reset every existing user's text size and read as a bug.
--
-- One row per user, keyed by the user, so there is no way to have two answers for one person.
-- The CHECK constraints are the vocabulary the API validates against, written down where a later
-- writer cannot skip them: a theme of 'purple' in this column would be a value no screen can draw.

CREATE TABLE IF NOT EXISTS user_preferences (
    user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    theme TEXT NOT NULL DEFAULT 'system',
    font_size TEXT NOT NULL DEFAULT 'normal',
    locale TEXT NOT NULL DEFAULT 'ar',
    is_deleted BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version BIGINT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES users(id),
    updated_by UUID REFERENCES users(id),
    CONSTRAINT user_preferences_theme_check CHECK (theme IN ('light', 'dark', 'system')),
    CONSTRAINT user_preferences_font_size_check CHECK (font_size IN ('normal', 'large', 'larger')),
    CONSTRAINT user_preferences_locale_check CHECK (locale IN ('ar', 'en'))
);

-- ERASURE (PDPL), decided here so it is not a schema change after a pilot has live data: a
-- preference row is DELETED WITH THE PERSON. The foreign key is ON DELETE CASCADE, so removing the
-- user row removes this one; and an erasure request that keeps the user row for its audit trail
-- must DELETE this row explicitly, because a soft-deleted user still owns it. Nothing here is
-- retained for a reason - a theme choice has no audit value, no fiscal value and no operational
-- value once the person is gone - so there is no case where the row outlives the account.
COMMENT ON TABLE user_preferences IS
    'One row per person: the theme, text size and language they read at. The device keeps a copy '
    'for the first paint only; this row is the answer that follows the user between machines.';
COMMENT ON COLUMN user_preferences.theme IS
    'light | dark | system. system means "follow the operating system", resolved on the client.';
