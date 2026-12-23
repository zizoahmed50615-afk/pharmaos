-- The fuzzy layer's candidate set, as a nearest-neighbour index scan instead of a
-- similarity filter that walks the whole posting list.
--
-- WHY, measured on the provider the installer builds (PostgreSQL 17.12, initdb
-- --locale-provider=builtin --builtin-locale=C.UTF-8, datlocprovider=b, datctype=C)
-- over 24,949 rows, with the similarity layer's candidate predicate as it stands after
-- 20261223001700:
--
--   `m.name_ar_key % :key` asks "is this row similar enough". To answer it the GIN
--   trigram index has to walk the full posting list of every trigram in the query -
--   12,255 rows for a ten-letter Arabic query's key, 24,314 for a mixed one - and that
--   walk, not the predicate shape, is the 73-166 ms the fuzzy layer costs. Every
--   predicate rewrite that keeps `%` pays it: the number is the index's posting lists,
--   not the number of rows that pass.
--
--   `m.name_ar_key <-> :key` asks "which rows are nearest". The GiST trigram index
--   answers that in index order and stops at LIMIT. Measured on the same cluster and
--   the same rows, 200 nearest: 6.2 ms for the ten-letter query's key and 5.9 ms for a
--   one-letter-slip query's key, both Index Scan, against 73-166 ms for `%`.
--
-- The candidate set is not merely smaller, it is the RIGHT one: the 200 rows nearest by
-- the same distance the ranking uses. What the pharmacist sees does not change - the
-- ranking and the 0.52 threshold are untouched - only how the candidates are found.
--
-- Why not the character layer, which the substring arm now uses: its vector is one token
-- per character, so an any-of query over it is "any of these letters appears", which
-- matches 24,974 of 24,975 rows. A phrase query over it is selective but is substring
-- semantics, and a slip breaks the phrase - which is the case the fuzzy layer exists for.
-- Measured, not assumed; the character layer stays where it belongs, on the substring arm.

-- THE HABIT THIS IS PART OF BREAKING, named once so the next arm does not repeat it:
-- every arm of this search was added for the case it answers, and none of them was priced
-- for the cases it cannot. An arm that cannot answer still costs. That is how one query
-- accumulated five of them - the similarity layer's OR with lower(trade_name), the
-- substring arm's OR with the same column, a typo layer comparing the wrong strings, the
-- same layer candidating on a column with no trigrams, and this layer's Latin arm running
-- a 32 ms scan for Arabic queries it could never match. Each arm here is now its own
-- statement, on its own index, with a stated reason to run; a new arm should arrive the
-- same way or not at all.

CREATE INDEX IF NOT EXISTS idx_medications_name_ar_key_gist
    ON medications USING gist (name_ar_key gist_trgm_ops)
    WHERE NOT is_deleted;

COMMENT ON INDEX idx_medications_name_ar_key_gist IS
  'Serves the similarity layer''s candidate set: ORDER BY name_ar_key <-> query_key LIMIT n. '
  'The GIN index on the same column cannot answer "nearest", only "similar enough", and that '
  'question walks the whole posting list.';
