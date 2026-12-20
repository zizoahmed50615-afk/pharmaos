-- 20261217000500_medication_name_aliases.sql
-- The other spellings of one medicine.
--
-- His workbook spells 25 products two ways: ة against ه, ى against ي, أ against
-- ا, Latin case, and the spaces between them. The search fold hides that from
-- search, which is what it is for, but the catalogue does not: where the
-- importer kept both rows, one medicine exists twice and a pharmacist has to
-- choose between two rows that read the same.
--
-- The importer now links the second spelling to the medicine it already has.
-- Linking is not enough on its own: the spelling the file used is a fact about
-- his data (it is what the label or the old supplier list said), and dropping it
-- would make the next import of the same file look like a new product again.
-- So the spelling is kept here, against the medicine it belongs to.
--
-- This is not a search table. The folded key on medications already makes either
-- spelling find the product; this records which spellings the file actually
-- used, so the next import recognises them without re-deriving anything.
CREATE TABLE IF NOT EXISTS medication_name_aliases (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    medication_id  UUID NOT NULL REFERENCES medications(id),
    -- The spelling as the source wrote it. Never rewritten: the point of the
    -- row is the exact text somebody typed, not its folded form.
    alias          VARCHAR(255) NOT NULL,
    -- arabic_search_squash(alias), stored so a lookup is one indexed equality
    -- and so two spellings of the same alias cannot both be recorded.
    alias_squash   TEXT NOT NULL,
    source_kind    VARCHAR(20) NOT NULL DEFAULT 'import',
    source_ref     VARCHAR(255),
    source_row     INTEGER,
    is_deleted     BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version   BIGINT NOT NULL DEFAULT 0,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by     UUID REFERENCES users(id),
    updated_by     UUID REFERENCES users(id)
);

COMMENT ON TABLE medication_name_aliases IS
    'Another spelling of an existing medicine, as a source file wrote it. '
    'One row per spelling; the medicine itself stays single.';

CREATE UNIQUE INDEX IF NOT EXISTS uq_medication_name_alias
    ON medication_name_aliases (medication_id, alias_squash)
    WHERE NOT is_deleted;

CREATE INDEX IF NOT EXISTS idx_medication_name_alias_squash
    ON medication_name_aliases (alias_squash)
    WHERE NOT is_deleted;

CREATE TRIGGER trg_medication_name_aliases_touch
    BEFORE UPDATE ON medication_name_aliases
    FOR EACH ROW EXECUTE FUNCTION touch_row();
