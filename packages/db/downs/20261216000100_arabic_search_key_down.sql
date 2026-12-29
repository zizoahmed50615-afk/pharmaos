-- 20261216000100_arabic_search_key_down.sql
-- Drop the ASCII search key function. It is the last thing to go: every generated
-- column and index built on it belongs to a later migration whose own down file
-- drops it first, and the reverse-order runner reaches them before this file.
--
-- Nothing is rewritten. The catalog rows were never changed by the up - the key was
-- a generated column elsewhere - so reverting this removes a function and no data.
DROP FUNCTION IF EXISTS pharmaos_search_key(text);
