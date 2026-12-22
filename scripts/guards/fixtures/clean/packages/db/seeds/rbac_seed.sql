-- Fixture seed — the two value shapes packages/db/seeds uses:
--   INSERT INTO t (cols) SELECT ... FROM (VALUES ...) AS v(cols)
--   INSERT INTO t (cols) VALUES (...), (...)
BEGIN;

INSERT INTO roles (code, name_ar, is_system)
SELECT v.code, v.name_ar, TRUE
FROM (VALUES
    ('branch_manager', 'مدير الفرع'),
    ('cashier', 'كاشير'),
    ('viewer', 'مشاهدة فقط')
) AS v(code, name_ar)
ON CONFLICT (code) DO UPDATE
    SET name_ar = EXCLUDED.name_ar
    WHERE roles.name_ar IS DISTINCT FROM EXCLUDED.name_ar;

INSERT INTO branches (code, name_ar, name_en)
VALUES
    ('main', 'الفرع الرئيسي', 'Main Branch'),
    ('shelf', 'صيدلية الرف', 'Ref Shelf');

COMMIT;
