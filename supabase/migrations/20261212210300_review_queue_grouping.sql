-- 20261212000600_review_queue_grouping.sql
-- تقليل الشغل بالقاعدة قبل اليد: تجميع بدائل العبوة، وتأكيد جماعي، وقياس الزمن.
--
-- القرار (12 ديسمبر 7:17 مساءً): كل صنف يُزال بقاعدة ظاهرة أفضل من صنف يُحسم
-- بيد. والقاعدة هنا قابلة للعكس: مفتاح التجميع محفوظ على المهمة، فإلغاء
-- التجميع إعادة حساب لا فقدان قرار.

ALTER TABLE public.catalog_review_task
    ADD COLUMN group_key TEXT;

CREATE INDEX idx_review_task_group
    ON public.catalog_review_task (group_key, status);

COMMENT ON COLUMN public.catalog_review_task.group_key IS
    'الاسم التجاري بعد حذف التركيز وعدد العبوة: «BRUFEN 400 MG 30 TAB» و«BRUFEN '
    '400 MG 20 TAB» مفتاح واحد، فقرار واحد يغطي بدائل العبوة.';

-- زمن الصنف: من لحظة الحجز إلى لحظة القرار. لا يحتاج عمودًا جديدًا، لأنه
-- مشتق من claimed_at و decided_at، وهو الرقم الذي يُقاس عليه في التشغيل الحقيقي.
CREATE OR REPLACE VIEW public.catalog_review_timing AS
SELECT
    count(*)                                        AS decided_items,
    round(avg(extract(epoch FROM (d.decided_at - t.claimed_at)))::numeric, 1)
                                                    AS avg_seconds_per_item,
    round((percentile_cont(0.5) WITHIN GROUP (
        ORDER BY extract(epoch FROM (d.decided_at - t.claimed_at))))::numeric, 1)
                                                    AS median_seconds_per_item,
    min(extract(epoch FROM (d.decided_at - t.claimed_at)))::numeric
                                                    AS fastest_seconds,
    max(extract(epoch FROM (d.decided_at - t.claimed_at)))::numeric
                                                    AS slowest_seconds
FROM public.catalog_review_task t
JOIN LATERAL (
    SELECT decided_at FROM public.catalog_review_decision
     WHERE task_id = t.id ORDER BY decided_at DESC LIMIT 1
) d ON TRUE
WHERE t.claimed_at IS NOT NULL AND t.status = 'done';
