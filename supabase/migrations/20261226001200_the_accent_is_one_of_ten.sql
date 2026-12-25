-- 20261226001200_the_accent_is_one_of_ten.sql
-- The accent colour is a SET, and the ten that exist are written down here.
--
-- He decided on 25 Dec, after rejecting the colour wheel and then the free picker: ten named colour
-- sets and nothing else - "اعمل قائمة من 10 مجموعات الوان بدل ما المستخدم يختار الوان تخلي تجربة
-- المستخدم سيئة". A free picker lets a person paint white-on-pale in the drawer and a danger red that
-- reads as a brand; a set is measured once, in both themes, and then it is the only thing anyone can
-- choose. The measurement lives in the stylesheet and is re-run by src/lib/accent-sets.test.ts.
--
-- WHY THE CONSTRAINT IS HERE AS WELL AS IN THE API. The router validates the vocabulary so a wrong
-- value is a 422 with a field name; this constraint is what makes it true for a writer that never goes
-- through the router - a script, a migration, a support fix at 2am. The two lists must agree, and a
-- test reads BOTH back and compares them, because a vocabulary written twice is a vocabulary that
-- drifts.

ALTER TABLE user_preferences
    ADD COLUMN IF NOT EXISTS accent TEXT NOT NULL DEFAULT 'blue';

ALTER TABLE user_preferences
    DROP CONSTRAINT IF EXISTS user_preferences_accent_check;

ALTER TABLE user_preferences
    ADD CONSTRAINT user_preferences_accent_check CHECK (
        accent IN ('blue', 'teal', 'emerald', 'olive', 'amber', 'orange', 'rose', 'violet', 'indigo', 'slate')
    );

COMMENT ON COLUMN user_preferences.accent IS
    'One of the ten measured accent sets. A set is a complete token set - fill, hover fill, the ink '
    'that reads on it and the tint a badge sits on - not a hue, so every pair a person can reach has '
    'been measured in both themes.';
