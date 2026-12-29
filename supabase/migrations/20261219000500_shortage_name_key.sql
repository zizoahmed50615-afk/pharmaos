-- 20261219000500_shortage_name_key.sql
-- The shortage list dedupes on LOWER(name_text), and LOWER does nothing to Arabic.
--
-- So two staff who take the same customer request and spell the medicine differently -
-- «أوجمنتين» and «اوجمنتين», a stray tatweel, Arabic-Indic digits where the other typed
-- Western ones - create two rows, and the second pharmacist is told nothing. Two tills in
-- one pharmacy is the normal case, so this is the normal case.
--
-- The fix is canonicalisation, not fuzzy matching: pharmaos_search_key() (20261216000100) is
-- an IMMUTABLE, injective ASCII key that folds what is the SAME letter written a different
-- way and never what is a different letter, already proven on the catalogue's 21,168 rows.
-- An injective key cannot merge two different medicines, so it needs no human in the loop.
--
-- A GENERATED COLUMN, because a key a writer must remember to recompute goes stale: the
-- ALTER is the backfill, and a raw INSERT cannot leave it wrong.
--
-- THIS REPLACES uq_shortage_open_name (20261031000300), IT DOES NOT SIT BESIDE IT.
-- Two unique indexes over nearly the same columns make every writer satisfy both, and which
-- one fires first decides which error a pharmacist reads - while both errors say the same
-- thing for two different reasons. One index, one refusal, one sentence:
--   uq_shortage_items_name_key refuses a second LIVE unlinked shortage in the same branch and
--   kind whose requested name folds to a name already on the list, whether it is spelled
--   identically or spelled differently. A LINKED shortage is refused by the catalogue's own
--   unique index instead; a RESOLVED one refuses nothing.
--
-- THE STATUS PREDICATE IS LOAD-BEARING AND MUST STAY. Without it, a shortage that was raised,
-- ordered, received and closed would block the same medicine being raised again for as long as
-- the row lives - the till would be told "already on the shortage list" about a medicine that
-- is visibly not on the list. The live set is exactly ('open', 'ordered'): the status check
-- constraint allows ('open', 'ordered', 'received', 'unavailable', 'cancelled'), and all three
-- of the last are resolved, so all three must be free to be raised again.
--
-- THE PRE-CHECK IS PART OF THE MIGRATION. A unique index cannot be created over live rows that
-- already collide, and the merge is a decision (which row keeps the customer's phone, the ask
-- count and the notes). So this raises with the groups it found rather than failing with a bare
-- "could not create unique index", and the operator gets the rows to look at.
--
-- EXPECT THIS TO RAISE ON A REAL PILOT DATABASE, AND READ IT AS THE MIGRATION DOING ITS JOB.
-- A pharmacy that ran on paper for years has duplicate spellings, so the pre-check will fire on a
-- first import. That is not a bug in the migration and the answer is not a weaker index: it is a
-- data-repair step before the install, with the rows in hand. The person reading the red needs to
-- know which of the two they are looking at, so the message names the groups rather than the index.

DO $$
DECLARE
  groups int;
  sample text;
BEGIN
  SELECT count(*), string_agg(label, ' || ')
    INTO groups, sample
    FROM (
      SELECT branch_id::text || '/' || kind || ': ' || string_agg(name_text, ' | ') AS label
        FROM shortage_items
       WHERE NOT is_deleted AND medication_id IS NULL
         AND status IN ('open', 'ordered')
       GROUP BY branch_id, kind, pharmaos_search_key(name_text)
      HAVING count(*) > 1
       LIMIT 5
    ) d;

  IF groups > 0 THEN
    RAISE EXCEPTION
      'shortage_items carries % live name-collision group(s) under pharmaos_search_key; merge them before this migration. Examples: %',
      groups, coalesce(sample, '(none listed)');
  END IF;
  -- A MIGRATION THAT SAYS NOTHING ON SUCCESS AND FAILS ON CONFLICT HAS A SILENCE THAT MEANS TWO
  -- THINGS. "0 live rows would collide" is a sentence a release can be signed against.
  RAISE NOTICE 'shortage_items: 0 live unlinked rows would collide under pharmaos_search_key (checked at migration time)';
END $$;

-- Dropped only after the pre-check has passed: if the raise fires, nothing on this table has moved.
DROP INDEX IF EXISTS uq_shortage_open_name;

ALTER TABLE shortage_items
  ADD COLUMN IF NOT EXISTS name_key TEXT
  GENERATED ALWAYS AS (pharmaos_search_key(name_text)) STORED;

-- The `medication_id IS NULL` half is the whole reason this is safe: a shortage LINKED to a catalogue
-- item is already deduped by the catalogue's identity through its own unique index, so a total index
-- here would be enforcing a rule about a field it does not read - and would refuse a name-keyed row
-- that is legitimately a different product because two medicines share a name. A deleted row is
-- nobody's. Do not make this index total.
CREATE UNIQUE INDEX IF NOT EXISTS uq_shortage_items_name_key
  ON shortage_items (branch_id, kind, name_key)
  WHERE NOT is_deleted AND medication_id IS NULL AND status IN ('open', 'ordered');

COMMENT ON COLUMN shortage_items.name_key IS
  'Canonical key for the requested name, from pharmaos_search_key(): hamza seats, tashkeel, tatweel and Arabic-Indic digits folded. The unique index on it is what makes «أوجمنتين» and «اوجمنتين» one shortage instead of two.';

COMMENT ON INDEX uq_shortage_items_name_key IS
  'One live unlinked shortage per (branch, kind, folded requested name). Refuses identical text and different spellings with the same E-SRT-001; a linked or resolved shortage is refused by nothing here.';
