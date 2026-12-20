-- Down for 20261212001400_audit_anchor_cadence.sql
DROP FUNCTION IF EXISTS audit_chain_anchor_gap();
DROP FUNCTION IF EXISTS audit_chain_anchor_if_due(VARCHAR, INT, BIGINT);
