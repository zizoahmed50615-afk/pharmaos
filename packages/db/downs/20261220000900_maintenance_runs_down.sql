-- Down for 20261220000900_maintenance_runs.sql.
-- The table holds job-run bookkeeping only: no product fact is lost by dropping it, and
-- the screens that read it fall back to "no record" rather than to a wrong date.
DROP TABLE IF EXISTS maintenance_runs;
