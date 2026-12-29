-- 20261224000200 — the EPTTS location code has a home, and a dispense cannot be reported without it.
--
-- WHAT WAS MISSING, MEASURED. Grepping the whole tree for `eptts`, `location_code` and
-- `eda_location` on 2026-12-24 returned one hit: the docstring of
-- docs/phase3b-execution-plan-compliance-launch.md. tt_events keys an event to branch_id and the
-- pack serial, and the payload tt_service builds carried gtin, serial, batch, expiry, invoice and
-- occurred_at. There was no field for the site a dispense happened at, because there was nowhere to
-- store one — so no validation could name it and no refusal could ask for it, and the product would
-- have reported dispenses to the national system with the location silently absent.
--
-- WHY IT IS REQUIRED. EDREX:GL.CIP/PPMA.001 §11 (Operational and Technical Obligations of Public and
-- Private Pharmacies) requires dispensing events to be uploaded "in real time, linked to the
-- dispensing location code, and accurately recording the date and time of the transaction", and §2
-- requires every entity to "obtain a unique location code for each logistics point (geographical
-- site)". The code is that site's GLN: the CSV template names its columns readPointGLN and
-- bizLocationGLN (EDREX:NP.CIP.004 §4), and the EPTTS user guide registers a branch with "its name,
-- location code (GLN), and address" (EDREX.NP.CIP.006 §5.5).
--
-- WHY `settings` AND NOT `branches`. `branches` carries identity and scope only — name, country,
-- currency, active (20260711000200_core_schema.sql:118). Every branch-scoped registration value in
-- this product already lives on `settings`, one row per branch (uq_settings_branch), and the ETA
-- analogue — the branch's own code at the authority — is `settings.eta_branch_code`
-- (20261217000100_eta_seller_block.sql). A location code is the same kind of fact, so it goes in
-- the same place: the row the settings route already writes (_SETTINGS_FIELDS) and reads back
-- (_settings()), and the screen that already exists to type registration data into.
--
-- NULLABLE, AND NULL MEANS "NOT REGISTERED YET". No default, no sentinel, no backfill: a pharmacy
-- whose site is not registered with EDA has no code, and a value invented here would be a document
-- the authority rejects. Nothing in this tree can derive it — the pharmacy obtains it for its site.
--
-- THE 13-DIGIT SHAPE IS A FLOOR, NOT A CHECK DIGIT. Both identifiers in EDA's own worked example
-- (6285555000009, and the GTIN 06285555100010 beside it, EDREX:NP.CIP.004 Appendix A) fail the GS1
-- mod-10 check digit. A validator that enforced that digit would refuse the authority's own sample
-- file, so it is deliberately not enforced anywhere in this change; what is certainly wrong is a
-- value that is not a 13-digit GLN, and that is what this constraint refuses.
--
-- TWO BRANCHES CANNOT SHARE ONE CODE. The code identifies one geographical site; two rows holding
-- the same value would mean two branches reporting as the same location. The index is partial so
-- the many NULLs — every install today — do not collide.

ALTER TABLE settings
    ADD COLUMN IF NOT EXISTS eda_location_code TEXT;

COMMENT ON COLUMN settings.eda_location_code IS
    'The branch''s EPTTS location code: the GLN of the site, obtained for the site and registered '
    'with EDA (EDREX:GL.CIP/PPMA.001 §2). Reported as readPointGLN and bizLocationGLN on a dispense '
    'event (EDREX:NP.CIP.004 §4). NULL means the site is not registered yet; '
    'compliance/tt_service.py refuses to report a dispense by name until it is set.';

ALTER TABLE settings
    DROP CONSTRAINT IF EXISTS chk_settings_eda_location_code;

ALTER TABLE settings
    ADD CONSTRAINT chk_settings_eda_location_code
    CHECK (eda_location_code IS NULL OR eda_location_code ~ '^[0-9]{13}$') NOT VALID;

DO $$
DECLARE
    bad BIGINT;
BEGIN
    SELECT count(*) INTO bad
    FROM settings
    WHERE eda_location_code IS NOT NULL AND eda_location_code !~ '^[0-9]{13}$';

    IF bad = 0 THEN
        ALTER TABLE settings VALIDATE CONSTRAINT chk_settings_eda_location_code;
    ELSE
        RAISE WARNING 'chk_settings_eda_location_code left NOT VALID: % settings row(s) carry a value that is not a 13-digit GLN. Reconcile them, then run ALTER TABLE settings VALIDATE CONSTRAINT chk_settings_eda_location_code;', bad;
    END IF;
END
$$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_settings_eda_location_code
    ON settings (eda_location_code)
    WHERE eda_location_code IS NOT NULL AND NOT is_deleted;
