-- Down for 20261212001700_financial_update_guard.sql
DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'payments', 'stock_movements', 'customer_ledger_entries',
        'invoices', 'invoice_items', 'purchase_items'
    ]
    LOOP
        IF EXISTS (SELECT 1 FROM information_schema.tables
                   WHERE table_schema = 'public' AND table_name = t) THEN
            EXECUTE format('DROP TRIGGER IF EXISTS trg_%s_no_update ON %I', t, t);
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
                EXECUTE format('GRANT UPDATE ON %I TO app_user', t);
            END IF;
        END IF;
    END LOOP;
END;
$$;

DROP FUNCTION IF EXISTS forbid_financial_update();
