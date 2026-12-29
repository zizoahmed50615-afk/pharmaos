-- 20261212000500_catalog_review_queue.sql
-- طابور المراجعة البشرية: المسار الوحيد الذي يرفع التغطية بلا اختراع.
--
-- القرار (12 ديسمبر 7:09 مساءً): الطابور هو منتج، لا عمل إداري. لذلك:
--   * مرتب بأولوية الطلب (كمية × سعر من تصدير المخزون)، فالشغل يبدأ بما يُبيع.
--   * قابل للاستئناف: كل مهمة لها حالة، ومن أخذها ومتى.
--   * القرار لا يضيع: سجل القرارات **إضافي فقط** (append-only)، والتصحيح صف
--     جديد لا استبدال صامت لصف قديم.
--   * يكتب في ref.product_ingredient مباشرة، فالتغطية تتغير في نفس اللحظة.

CREATE TABLE public.catalog_review_task (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id    VARCHAR(120) NOT NULL REFERENCES ref.source(source_id),
    item_id      UUID         NOT NULL REFERENCES public.catalog_import_item(id) ON DELETE CASCADE,
    reason       VARCHAR(40)  NOT NULL,
    -- وزن الطلب: كمية × سعر من تصدير المخزون. ترتيب فقط، وليس مخزونًا:
    -- لا يُقرأ ككمية متاحة، ولا يُصدَّر كبيانات صنف.
    priority     NUMERIC(16, 2) NOT NULL DEFAULT 0,
    status       VARCHAR(20)  NOT NULL DEFAULT 'open',
    claimed_by   TEXT,
    claimed_at   TIMESTAMPTZ,
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_review_task_reason CHECK (
        reason IN ('no_ingredient', 'conflict', 'name_only')
    ),
    CONSTRAINT chk_review_task_status CHECK (
        status IN ('open', 'claimed', 'done', 'skipped')
    ),
    CONSTRAINT uq_review_task_item UNIQUE (item_id)
);

CREATE INDEX idx_review_task_next
    ON public.catalog_review_task (status, priority DESC);

COMMENT ON COLUMN public.catalog_review_task.priority IS
    'وزن الطلب للترتيب فقط (كمية × سعر). ليس عمود مخزون ولا يُعرض ككمية.';

CREATE TABLE public.catalog_review_decision (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id         UUID         NOT NULL REFERENCES public.catalog_review_task(id),
    item_id         UUID         NOT NULL REFERENCES public.catalog_import_item(id) ON DELETE CASCADE,
    decision        VARCHAR(30)  NOT NULL,
    ingredient_ids  TEXT[]       NOT NULL DEFAULT '{}',
    basis           TEXT         NOT NULL,
    evidence_url    TEXT,
    decided_by      TEXT         NOT NULL,
    decided_by_role VARCHAR(40),
    decided_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    note_ar         TEXT,

    CONSTRAINT chk_review_decision_kind CHECK (
        decision IN ('ingredient_assigned', 'no_ingredient', 'not_a_drug',
                     'conflict_confirmed', 'deferred')
    ),
    CONSTRAINT chk_review_decision_needs_ingredient CHECK (
        decision <> 'ingredient_assigned' OR cardinality(ingredient_ids) > 0
    ),
    CONSTRAINT chk_review_decision_needs_basis CHECK (length(btrim(basis)) > 0),
    CONSTRAINT chk_review_decision_needs_person CHECK (length(btrim(decided_by)) > 0)
);

CREATE INDEX idx_review_decision_task ON public.catalog_review_decision (task_id, decided_at DESC);

COMMENT ON TABLE public.catalog_review_decision IS
    'سجل إضافي فقط: لا تحديث ولا حذف. آخر قرار لكل مهمة هو الساري، والقرارات '
    'السابقة تبقى بتاريخها ومن اتخذها وعلى أي أساس.';

-- التغطية الحالية، بنفس تعريف القياس المستخدم في الإدخال
CREATE OR REPLACE VIEW public.catalog_coverage AS
SELECT
    count(*)                                                          AS total_rows,
    count(*) FILTER (WHERE item_kind = 'drug')                        AS drug_rows,
    count(*) FILTER (
        WHERE item_kind = 'drug' AND EXISTS (
            SELECT 1 FROM public.catalog_item_ingredient c
            WHERE c.item_id = i.id AND c.review_status <> 'rejected'
        )
    )                                                                 AS drug_rows_with_ingredient,
    round(
        100.0 * count(*) FILTER (
            WHERE item_kind = 'drug' AND EXISTS (
                SELECT 1 FROM public.catalog_item_ingredient c
                WHERE c.item_id = i.id AND c.review_status <> 'rejected'
            )
        ) / NULLIF(count(*) FILTER (WHERE item_kind = 'drug'), 0), 2
    )                                                                 AS coverage_of_drug_rows_pct
FROM public.catalog_import_item i;
