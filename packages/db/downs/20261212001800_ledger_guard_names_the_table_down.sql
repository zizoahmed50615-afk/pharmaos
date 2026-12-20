-- Down for 20261212001800_ledger_guard_names_the_table.sql
--
-- Restores the old hard-coded message, which names customer_ledger_entries even
-- on the two other tables the trigger is attached to. That is what the previous
-- state said, so that is what a rollback has to say again.
CREATE OR REPLACE FUNCTION forbid_ledger_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'customer_ledger_entries is append-only';
END;
$$ LANGUAGE plpgsql;
