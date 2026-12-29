-- 20261212210300_review_queue_grouping_down.sql
DROP VIEW IF EXISTS public.catalog_review_timing;
DROP INDEX IF EXISTS public.idx_review_task_group;
ALTER TABLE public.catalog_review_task DROP COLUMN IF EXISTS group_key;
