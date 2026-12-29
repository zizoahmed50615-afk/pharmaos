-- Down for 20261212000900_audit_chain_anchors.sql
DROP FUNCTION IF EXISTS audit_chain_anchor_check();
DROP FUNCTION IF EXISTS audit_chain_anchor(UUID, UUID, VARCHAR, UUID);
DROP TABLE IF EXISTS audit_chain_anchors;
