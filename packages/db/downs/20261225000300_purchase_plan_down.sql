DROP TRIGGER IF EXISTS trg_purchase_plan_decisions_touch ON purchase_plan_decisions;
DROP TRIGGER IF EXISTS trg_purchase_plan_lines_touch ON purchase_plan_lines;

DROP INDEX IF EXISTS idx_purchase_plan_decisions_branch;
DROP INDEX IF EXISTS uq_purchase_plan_decision_line;
DROP INDEX IF EXISTS idx_purchase_plan_lines_as_of;
DROP INDEX IF EXISTS idx_purchase_plan_lines_run;

DROP TABLE IF EXISTS purchase_plan_decisions;
DROP TABLE IF EXISTS purchase_plan_lines;
