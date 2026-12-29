-- 20261219000400_till_lan_access_authority.sql
--
-- LAN admission is a database fact. The device file is a mirror of it.
--
-- What this closes: `till-gateway.json` WAS the authority, and read_lan_access
-- treated a missing, unreadable, truncated or garbage file as `enabled`. Five
-- kinds of damage, one answer: admit every till. `apply()` re-derives admission
-- from that file on every apply - including an ordinary till sync - so one bad
-- byte re-admitted every counter at the edge, and nothing in the audit said so:
-- `till.lan_access_changed` is written only by the administrator's own action.
-- The control moved and the product could not tell.
--
-- The fix is not "fail closed on damage" - that takes a pharmacy's tills off the
-- LAN over one bad byte, which is the same class of harm in the other direction.
-- It is that a DERIVED artefact does not get interpreted: the value lives here,
-- in the table device state already uses, and a damaged file is regenerated.
--
-- Why installation_state and not a settings column: LAN admission belongs to the
-- DEVICE, not to a branch. `settings` has one row per branch, so a chain would
-- have one switch per branch and no answer to which one the edge follows - a
-- second ambiguity of exactly the kind this migration exists to remove.
--
-- NO ROW IS SEEDED, deliberately. Absence is the honest state of an install that
-- predates this migration: the service reads the existing file once, writes what
-- it says here, and from then on the database is the authority. Seeding a default
-- would quietly re-admit a pharmacy that had turned LAN access off.

ALTER TABLE installation_state
    DROP CONSTRAINT IF EXISTS chk_installation_state_till_lan_access;

-- A value nobody writes is not a setting: the two words the product writes, or
-- no row at all. Everything else is refused here rather than recovered later.
ALTER TABLE installation_state
    ADD CONSTRAINT chk_installation_state_till_lan_access CHECK (
        key <> 'till_lan_access' OR value IN ('enabled', 'disabled')
    );
