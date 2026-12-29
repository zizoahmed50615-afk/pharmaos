-- 20261217000500_medication_name_aliases_down.sql
-- Drop the alias table and its touch trigger. The indexes go with the table; the
-- trigger must be named because DROP TABLE removes it silently and the next up would
-- then find a trigger name already gone rather than a table to attach it to.
--
-- The spellings recorded here are the file's own text. Reverting drops them, so a
-- later import of the same file would see those spellings as new products again -
-- stated because that is the cost of reverting, not an accident of it.
DROP TRIGGER IF EXISTS trg_medication_name_aliases_touch ON medication_name_aliases;
DROP TABLE IF EXISTS medication_name_aliases;
