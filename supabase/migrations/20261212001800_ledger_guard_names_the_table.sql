-- 20261212001800 — a guard should name the table it refused.
--
-- forbid_ledger_mutation() was written for customer_ledger_entries and its
-- message hard-codes that table's name. It is attached to three tables:
-- customer_ledger_entries, customer_store_credit and cash_movements. So a
-- refused UPDATE on cash_movements told the operator to look at the customer
-- ledger — the wrong table, in the one message a person reads at the moment
-- something is being refused. The catalog pipeline hit this and wrote its own
-- second function rather than fixing the message (20261210000600).
--
-- TG_TABLE_NAME is the honest source: the trigger knows which table it fired on.
-- Same sentence shape as the catalog guard, so the whole family reads alike.
--
-- A new migration rather than an edit to 20261208000500: that function is
-- already deployed, and replacing a body is a change a database can take in
-- place. Editing the old file would have forced every existing environment to
-- rebuild for a message.
CREATE OR REPLACE FUNCTION forbid_ledger_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: write a new row instead of changing history',
        TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;
