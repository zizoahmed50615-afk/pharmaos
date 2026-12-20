-- Down for 20261217000100_medication_name_key_collapses_whitespace.
--
-- Restores the body 20261210000400 installed: strip the 29-character set from
-- both ends, map the 15 fold pairs, lower(). Internal whitespace is left alone
-- again, which is what the key did before the collapse.
--
-- WHY THIS CANNOT FAIL ON THE UNIQUE INDEX. The restored rule is a SUBSET of the
-- one being rolled back: it collapses nothing, so it can only SPLIT keys, never
-- merge them. Two names that collide under the restored rule already collided
-- under the collapsing rule, and uq_medications_name_key forbade that while it
-- was in force. So the UPDATE below cannot produce a duplicate key on a database
-- this migration ran against, and the down does not need a guard of its own.
--
-- The consequence for anyone running the suite against a rolled-back database,
-- stated plainly: the collapse is gone, so a name with two spaces keys
-- differently from the same name with one, and the Python key still collapses.
-- tests/test_medication_name_key_collapse.py fails on the double-space cases
-- until the up migration is re-applied. That is inherent to rolling back this
-- change and is not something a down file can fix.
--
-- The function name, signature, volatility and strictness are unchanged, so
-- CREATE OR REPLACE keeps every grant and every dependent object intact. The
-- trigger, the column and the partial unique index belong to 20261208000800 and
-- are not touched here.

CREATE OR REPLACE FUNCTION public.medication_name_key_sql(raw text) RETURNS text
LANGUAGE plpgsql IMMUTABLE STRICT AS $$
DECLARE
    out_text text := btrim(
        raw,
        E' \t\n\r\f'
        -- VT is spelled chr(11), which is right on every major: before PostgreSQL
        -- 17, \v was not an escape and that element was the letter v; 17 added it.
        || chr(11) || chr(160) || chr(133)                       -- NBSP, NEL
        || chr(28) || chr(29) || chr(30) || chr(31)   -- INFORMATION SEPARATORs
        || chr(5760)                                  -- OGHAM SPACE MARK
        || chr(8192) || chr(8193) || chr(8194) || chr(8195)
        || chr(8196) || chr(8197) || chr(8198) || chr(8199)
        || chr(8200) || chr(8201) || chr(8202)        -- EN QUAD .. HAIR SPACE
        || chr(8232) || chr(8233)                     -- LINE / PARAGRAPH SEPARATOR
        || chr(8239) || chr(8287) || chr(12288)       -- NNBSP, MMSP, IDEOGRAPHIC SPACE
    );
    pair record;
BEGIN
    FOR pair IN
        SELECT * FROM (VALUES
            ('ß', 'ss'), ('ẞ', 'ss'),
            ('ﬀ', 'ff'), ('ﬁ', 'fi'), ('ﬂ', 'fl'),
            ('ﬃ', 'ffi'), ('ﬄ', 'ffl'), ('ﬅ', 'st'), ('ﬆ', 'st'),
            ('ſ', 's'),
            (chr(181), chr(956)),                         -- µ MICRO SIGN -> μ
            (chr(962), chr(963)),                         -- ς final sigma -> σ
            (chr(329), chr(700) || 'n'),                  -- ŉ -> ʼn
            (chr(496), 'j' || chr(780)),                  -- ǰ -> j + CARON
            ('İ', 'i' || chr(775))                        -- İ -> i + DOT ABOVE
        ) AS m(from_ch, to_ch)
    LOOP
        out_text := replace(out_text, pair.from_ch, pair.to_ch);
    END LOOP;
    RETURN lower(out_text);
END;
$$;

UPDATE medications SET name_key = medication_name_key_sql(trade_name);
