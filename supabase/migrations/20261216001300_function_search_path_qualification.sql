-- NEXT_function_search_path_qualification.sql  (RENAME: the release agent owns the number)
-- Every function a migration creates must resolve its own dependencies.
--
-- The audit: each of the 59 functions the migrations create was called (or fired
-- through its trigger) on a freshly migrated cluster with SET LOCAL search_path = '',
-- which is the path pg_restore's preamble and an index build both pin. 22 of them
-- raised "relation ... does not exist" or "function ... does not exist"; the other
-- 37 either already qualify what they touch or pin their own search_path.
--
-- The fix is the one 20261216000100_arabic_search_key.sql already records: call the
-- object by its schema-qualified name, so the body resolves the same way whoever
-- runs it and whatever path they pinned. The bodies are otherwise unchanged; no
-- signature, volatility, security or return type moves, so CREATE OR REPLACE keeps
-- every existing grant and every dependent object intact.
--
-- Why it matters: a backup that restores into a cluster where half the functions
-- raise is a backup that cannot be trusted on the night it is needed. The trigger
-- bodies are the worst case - the failure lands on the INSERT, not on the function,
-- and reads as a schema problem in the middle of a restore.
--
-- Verified by apps/api/tests/test_function_search_path_resolution.py, one test per
-- function below, each of which fails against the previous bodies.

-- public.audit_chain_anchor: created by 20261212000900_audit_chain_anchors.sql.
--   Unqualified here before this migration: audit_chain_anchors, audit_logs.
CREATE OR REPLACE FUNCTION public.audit_chain_anchor(p_branch uuid, p_session uuid, p_reason character varying, p_actor uuid)
 RETURNS TABLE(chain_seq bigint, row_hash text)
 LANGUAGE plpgsql
AS $function$
DECLARE
    v_seq  BIGINT;
    v_hash TEXT;
BEGIN
    SELECT a.chain_seq, a.row_hash INTO v_seq, v_hash
      FROM public.audit_logs a
     ORDER BY a.chain_seq DESC
     LIMIT 1;
    IF v_seq IS NULL THEN
        RETURN;  -- nothing written yet: there is no head to seal
    END IF;
    INSERT INTO public.audit_chain_anchors
        (branch_id, cash_session_id, reason, chain_seq, row_hash, created_by)
    VALUES
        (p_branch, p_session, COALESCE(p_reason, 'session_close'), v_seq, v_hash, p_actor);
    chain_seq := v_seq;
    row_hash := v_hash;
    RETURN NEXT;
END;
$function$;

-- public.audit_chain_anchor_check: created by 20261212000900_audit_chain_anchors.sql.
--   Unqualified here before this migration: audit_chain_anchors, audit_logs.
CREATE OR REPLACE FUNCTION public.audit_chain_anchor_check()
 RETURNS TABLE(anchor_id uuid, chain_seq bigint, problem text)
 LANGUAGE plpgsql
 STABLE
AS $function$
DECLARE
    r      RECORD;
    v_head BIGINT;
    v_hash TEXT;
BEGIN
    SELECT COALESCE(MAX(a.chain_seq), 0) INTO v_head FROM public.audit_logs a;
    FOR r IN SELECT * FROM public.audit_chain_anchors ORDER BY chain_seq DESC LOOP
        IF v_head < r.chain_seq THEN
            anchor_id := r.id;
            chain_seq := r.chain_seq;
            problem := format(
                'tail truncated: the ledger ends at position %s, but position %s was sealed',
                v_head, r.chain_seq
            );
            RETURN NEXT;
            CONTINUE;
        END IF;
        SELECT a.row_hash INTO v_hash FROM public.audit_logs a WHERE a.chain_seq = r.chain_seq;
        IF v_hash IS NULL OR v_hash <> r.row_hash THEN
            anchor_id := r.id;
            chain_seq := r.chain_seq;
            problem := format(
                'sealed row changed: position %s no longer carries the hash that was sealed',
                r.chain_seq
            );
            RETURN NEXT;
        END IF;
    END LOOP;
END;
$function$;

-- public.audit_chain_anchor_gap: created by 20261212001400_audit_anchor_cadence.sql.
--   Unqualified here before this migration: audit_chain_anchors, audit_logs.
CREATE OR REPLACE FUNCTION public.audit_chain_anchor_gap()
 RETURNS TABLE(sealed_seq bigint, head_seq bigint, rows_unsealed bigint, seal_age_minutes bigint)
 LANGUAGE plpgsql
 STABLE
AS $function$
DECLARE
    v_head BIGINT;
    v_seq  BIGINT;
    v_at   TIMESTAMPTZ;
BEGIN
    SELECT COALESCE(MAX(a.chain_seq), 0) INTO v_head FROM public.audit_logs a;
    SELECT c.chain_seq, c.created_at INTO v_seq, v_at
      FROM public.audit_chain_anchors c ORDER BY c.chain_seq DESC, c.created_at DESC LIMIT 1;
    sealed_seq := v_seq;
    head_seq := v_head;
    rows_unsealed := v_head - COALESCE(v_seq, 0);
    seal_age_minutes := CASE
        WHEN v_at IS NULL THEN NULL
        ELSE (EXTRACT(EPOCH FROM (NOW() - v_at)) / 60)::BIGINT
    END;
    RETURN NEXT;
END;
$function$;

-- public.audit_chain_anchor_if_due: created by 20261212002000_anchor_verify_backoff.sql.
--   Unqualified here before this migration: audit_chain_anchor_state, audit_chain_anchors, audit_chain_verify, audit_logs.
CREATE OR REPLACE FUNCTION public.audit_chain_anchor_if_due(p_reason character varying DEFAULT 'cadence'::character varying, p_max_age_minutes integer DEFAULT 60, p_max_rows bigint DEFAULT 200, p_recheck_minutes integer DEFAULT 15)
 RETURNS TABLE(chain_seq bigint, row_hash text)
 LANGUAGE plpgsql
AS $function$
DECLARE
    v_head        BIGINT;
    v_head_hash   TEXT;
    v_last_seq    BIGINT;
    v_last_at     TIMESTAMPTZ;
    v_newer       BIGINT;
    v_problem     TEXT;
    v_refused_at  TIMESTAMPTZ;
BEGIN
    SELECT a.chain_seq, a.row_hash INTO v_head, v_head_hash
      FROM public.audit_logs a ORDER BY a.chain_seq DESC LIMIT 1;
    IF v_head IS NULL THEN
        RETURN;
    END IF;

    SELECT c.chain_seq, c.created_at INTO v_last_seq, v_last_at
      FROM public.audit_chain_anchors c ORDER BY c.chain_seq DESC, c.created_at DESC LIMIT 1;

    IF v_last_seq IS NOT NULL AND v_last_seq >= v_head THEN
        RETURN;  -- nothing new since the newest seal
    END IF;

    v_newer := v_head - COALESCE(v_last_seq, 0);

    IF v_last_seq IS NULL
       OR v_newer >= p_max_rows
       OR v_last_at IS NULL
       OR v_last_at <= NOW() - make_interval(mins => p_max_age_minutes) THEN
        -- A known-broken chain is not re-walked on every tick. The refusal stands;
        -- only the check that produced it is throttled.
        SELECT s.last_refusal_at INTO v_refused_at
          FROM public.audit_chain_anchor_state s WHERE s.singleton;
        IF v_refused_at IS NOT NULL
           AND v_refused_at > NOW() - make_interval(mins => p_recheck_minutes) THEN
            RETURN;
        END IF;

        SELECT v.problem INTO v_problem FROM public.audit_chain_verify() v LIMIT 1;
        IF v_problem IS NOT NULL THEN
            UPDATE public.audit_chain_anchor_state
               SET last_refusal_at = NOW(), last_problem = v_problem, updated_at = NOW()
             WHERE singleton;
            RAISE WARNING 'refusing to seal the audit chain: %', v_problem;
            RETURN;
        END IF;

        -- Verified clean: forget the refusal and seal on this same tick.
        UPDATE public.audit_chain_anchor_state
           SET last_refusal_at = NULL, last_problem = NULL, updated_at = NOW()
         WHERE singleton;

        INSERT INTO public.audit_chain_anchors (reason, chain_seq, row_hash)
        VALUES (COALESCE(p_reason, 'cadence'), v_head, v_head_hash);
        chain_seq := v_head;
        row_hash := v_head_hash;
        RETURN NEXT;
    END IF;
END;
$function$;

-- public.audit_chain_append: created by 20261212000500_audit_chain_dense_positions.sql.
--   Unqualified here before this migration: audit_logs, audit_row_hash.
CREATE OR REPLACE FUNCTION public.audit_chain_append()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    v_prev TEXT;
    v_seq BIGINT;
BEGIN
    -- One writer at a time: two concurrent inserts must not chain onto the same
    -- predecessor, and MAX+1 must be read under the same lock that writes it.
    PERFORM pg_advisory_xact_lock(hashtext('pharmaos.audit_chain'));
    SELECT COALESCE(MAX(chain_seq), 0) + 1 INTO v_seq FROM public.audit_logs;
    SELECT row_hash INTO v_prev FROM public.audit_logs ORDER BY chain_seq DESC LIMIT 1;
    NEW.chain_seq := v_seq;
    NEW.prev_hash := COALESCE(v_prev, repeat('0', 64));
    NEW.row_hash := public.audit_row_hash(NEW.chain_seq, NEW.id, NEW.action, NEW.actor_user_id,
                                   NEW.actor_username, NEW.branch_id, NEW.entity_type,
                                   NEW.entity_id, NEW.ip_address, NEW.metadata,
                                   NEW.created_at, NEW.prev_hash);
    RETURN NEW;
END;
$function$;

-- public.audit_chain_verify: created by 20261212000600_audit_chain_verify_findings.sql.
--   Unqualified here before this migration: audit_logs, audit_row_hash.
CREATE OR REPLACE FUNCTION public.audit_chain_verify()
 RETURNS TABLE(chain_seq bigint, id uuid, problem text)
 LANGUAGE plpgsql
 STABLE
AS $function$
DECLARE
    r          RECORD;
    v_prev     TEXT := repeat('0', 64);
    v_expected BIGINT := 0;
    v_hash     TEXT;
BEGIN
    FOR r IN SELECT * FROM public.audit_logs ORDER BY chain_seq LOOP
        v_expected := v_expected + 1;
        IF r.chain_seq <> v_expected THEN
            chain_seq := r.chain_seq; id := r.id;
            problem := format('gap: expected position %s', v_expected);
            RETURN NEXT;
            -- Judge the rest of the ledger from where it actually is: one
            -- missing row is one finding, not one finding per later row.
            v_expected := r.chain_seq;
        END IF;
        IF r.prev_hash <> v_prev THEN
            chain_seq := r.chain_seq; id := r.id;
            problem := 'broken link: prev_hash does not match the previous row';
            RETURN NEXT;
        END IF;
        v_hash := public.audit_row_hash(r.chain_seq, r.id, r.action, r.actor_user_id, r.actor_username,
                                 r.branch_id, r.entity_type, r.entity_id, r.ip_address,
                                 r.metadata, r.created_at, r.prev_hash);
        IF r.row_hash <> v_hash THEN
            chain_seq := r.chain_seq; id := r.id;
            problem := 'hash mismatch: the row content changed after it was written';
            RETURN NEXT;
        END IF;
        v_prev := r.row_hash;
    END LOOP;
END;
$function$;


-- pgcrypto is installed by 20260711000100_extensions.sql with no SCHEMA clause, so
-- it lands in the first schema of the migration session's path - public, on this
-- product's own install, and in every cluster restored from this product's dump
-- (the dump records the extension's schema). audit_row_hash() now names that
-- schema, so a cluster where pgcrypto lives somewhere else would build a function
-- that cannot resolve: say so here, once, instead of on the night of a restore.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
          FROM pg_extension e
          JOIN pg_namespace n ON n.oid = e.extnamespace
         WHERE e.extname = 'pgcrypto' AND n.nspname = 'public'
    ) THEN
        RAISE EXCEPTION
            'pgcrypto is not installed in schema public: audit_row_hash() calls '
            'public.digest(...). Qualify it to the schema pgcrypto actually uses.';
    END IF;
END
$$;

-- public.audit_row_hash: created by 20261212000200_audit_hash_chain.sql.
--   Unqualified here before this migration: digest.
CREATE OR REPLACE FUNCTION public.audit_row_hash(p_seq bigint, p_id uuid, p_action character varying, p_actor_user uuid, p_actor_name character varying, p_branch uuid, p_entity_type character varying, p_entity_id uuid, p_ip inet, p_metadata jsonb, p_created_at timestamp with time zone, p_prev_hash text)
 RETURNS text
 LANGUAGE sql
 IMMUTABLE
AS $function$
    SELECT encode(
        public.digest(
            concat_ws('|',
                p_seq::text,
                p_id::text,
                p_action,
                COALESCE(p_actor_user::text, ''),
                COALESCE(p_actor_name, ''),
                COALESCE(p_branch::text, ''),
                COALESCE(p_entity_type, ''),
                COALESCE(p_entity_id::text, ''),
                COALESCE(host(p_ip), ''),
                COALESCE(p_metadata::text, '{}'),
                to_char(p_created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US'),
                p_prev_hash
            ),
            'sha256'
        ),
        'hex'
    );
$function$;

-- public.catalog_demo_stock_purge: created by 20261210000700_catalog_workbook_import.sql.
--   Unqualified here before this migration: catalog_demo_stock.
CREATE OR REPLACE FUNCTION public.catalog_demo_stock_purge(p_batch_id uuid)
 RETURNS integer
 LANGUAGE plpgsql
AS $function$
DECLARE
    removed INTEGER;
BEGIN
    DELETE FROM public.catalog_demo_stock WHERE batch_id = p_batch_id;
    GET DIAGNOSTICS removed = ROW_COUNT;
    RETURN removed;
END;
$function$;

-- public.catalog_demo_stock_purge_all: created by 20261210000700_catalog_workbook_import.sql.
--   Unqualified here before this migration: catalog_demo_stock.
CREATE OR REPLACE FUNCTION public.catalog_demo_stock_purge_all()
 RETURNS integer
 LANGUAGE plpgsql
AS $function$
DECLARE
    removed INTEGER;
BEGIN
    DELETE FROM public.catalog_demo_stock;
    GET DIAGNOSTICS removed = ROW_COUNT;
    RETURN removed;
END;
$function$;

-- public.catalog_field_provenance_open: created by 20261210000600_catalog_identity_packaging_pipeline.sql.
--   Unqualified here before this migration: catalog_field_provenance.
CREATE OR REPLACE FUNCTION public.catalog_field_provenance_open()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
    UPDATE public.catalog_field_provenance
    SET superseded_at = NOW()
    WHERE entity_kind = NEW.entity_kind
      AND entity_id = NEW.entity_id
      AND field = NEW.field
      AND superseded_at IS NULL
      AND id <> NEW.id;
    RETURN NEW;
END;
$function$;

-- public.catalog_identity_mirror_guard: created by 20261210000600_catalog_identity_packaging_pipeline.sql.
--   Unqualified here before this migration: catalog_product_identities.
CREATE OR REPLACE FUNCTION public.catalog_identity_mirror_guard()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    ident RECORD;
BEGIN
    IF NEW.trade_name IS NOT DISTINCT FROM OLD.trade_name
       AND NEW.trade_name_ar IS NOT DISTINCT FROM OLD.trade_name_ar
       AND NEW.scientific_name IS NOT DISTINCT FROM OLD.scientific_name
       AND NEW.manufacturer IS NOT DISTINCT FROM OLD.manufacturer
       AND NEW.strength IS NOT DISTINCT FROM OLD.strength
       AND NEW.dosage_form IS NOT DISTINCT FROM OLD.dosage_form
       AND NEW.drug_class IS NOT DISTINCT FROM OLD.drug_class
       AND NEW.route IS NOT DISTINCT FROM OLD.route THEN
        RETURN NEW;
    END IF;

    SELECT trade_name_en, trade_name_ar, scientific_name, manufacturer,
           strength_text, dosage_form, classification, route
    INTO ident
    FROM public.catalog_product_identities
    WHERE medication_id = NEW.id AND NOT is_deleted;

    IF NOT FOUND THEN
        -- No definition record yet (a row created outside the catalog
        -- services, or before the backfill): the mirror is still the only
        -- copy, so there is nothing to disagree with.
        RETURN NEW;
    END IF;

    IF ident.trade_name_en IS DISTINCT FROM NEW.trade_name
       OR ident.trade_name_ar IS DISTINCT FROM NEW.trade_name_ar
       OR ident.scientific_name IS DISTINCT FROM NEW.scientific_name
       OR ident.manufacturer IS DISTINCT FROM NEW.manufacturer
       OR ident.strength_text IS DISTINCT FROM NEW.strength
       OR ident.dosage_form IS DISTINCT FROM NEW.dosage_form
       OR ident.classification IS DISTINCT FROM NEW.drug_class
       OR ident.route IS DISTINCT FROM NEW.route THEN
        RAISE EXCEPTION
            'E-CAT-005: medication % has a product identity record; change the definition there, not on medications',
            NEW.id
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$function$;

-- public.catalog_price_mirror_guard: created by 20261210000600_catalog_identity_packaging_pipeline.sql.
--   Unqualified here before this migration: catalog_price_versions.
CREATE OR REPLACE FUNCTION public.catalog_price_mirror_guard()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    open_price NUMERIC(12,2);
    managed    BOOLEAN;
BEGIN
    IF NEW.selling_price IS NOT DISTINCT FROM OLD.selling_price THEN
        RETURN NEW;
    END IF;

    SELECT EXISTS (
        SELECT 1 FROM public.catalog_price_versions WHERE packaging_id = NEW.id
    ) INTO managed;

    IF NOT managed THEN
        -- No commercial record yet: the column is still the only price, and
        -- the legacy paths (purchase receiving, catalog editor) own it.
        RETURN NEW;
    END IF;

    SELECT selling_price INTO open_price
    FROM public.catalog_price_versions
    WHERE packaging_id = NEW.id AND branch_id IS NULL AND superseded_at IS NULL;

    IF open_price IS NULL THEN
        RAISE EXCEPTION
            'E-CAT-006: packaging % is price-managed but has no open catalog price version',
            NEW.id
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.selling_price <> open_price THEN
        RAISE EXCEPTION
            'E-CAT-006: selling price of packaging % must be changed by recording a new price version (open version: %)',
            NEW.id, open_price
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$function$;

-- public.catalog_price_mirror_sync: created by 20261210000600_catalog_identity_packaging_pipeline.sql.
--   Unqualified here before this migration: medication_packaging.
CREATE OR REPLACE FUNCTION public.catalog_price_mirror_sync()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
    IF NEW.branch_id IS NULL THEN
        UPDATE public.medication_packaging
        SET selling_price = NEW.selling_price,
            price_source = CASE
                WHEN NEW.price_source IN ('manual', 'import', 'provider') THEN NEW.price_source
                ELSE 'manual'
            END,
            price_updated_at = NOW()
        WHERE id = NEW.packaging_id;
    END IF;
    RETURN NULL;
END;
$function$;

-- public.catalog_price_version_open: created by 20261210000600_catalog_identity_packaging_pipeline.sql.
--   Unqualified here before this migration: catalog_price_versions.
CREATE OR REPLACE FUNCTION public.catalog_price_version_open()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    previous RECORD;
    next_no  INTEGER;
BEGIN
    SELECT * INTO previous
    FROM public.catalog_price_versions
    WHERE packaging_id = NEW.packaging_id
      AND COALESCE(branch_id, '00000000-0000-0000-0000-000000000000'::uuid)
          = COALESCE(NEW.branch_id, '00000000-0000-0000-0000-000000000000'::uuid)
      AND superseded_at IS NULL
    FOR UPDATE;

    IF FOUND THEN
        IF NEW.version_no IS NULL OR NEW.version_no = 0 THEN
            next_no := previous.version_no + 1;
        ELSE
            next_no := NEW.version_no;
        END IF;
        IF NEW.previous_selling_price IS NULL THEN
            NEW.previous_selling_price := previous.selling_price;
        END IF;
        UPDATE public.catalog_price_versions
        SET superseded_at = NOW(), superseded_by = NEW.id
        WHERE id = previous.id;
    ELSE
        -- 0 and NULL both mean "this is the first version, number it yourself".
        next_no := CASE
                       WHEN NEW.version_no IS NULL OR NEW.version_no = 0 THEN 1
                       ELSE NEW.version_no
                   END;
    END IF;

    NEW.version_no := next_no;

    RETURN NEW;
END;
$function$;

-- public.check_invoice_subtotal: created by 20261208000300_ledger_subtotal_invariant.sql.
--   Unqualified here before this migration: invoice_items, invoices.
CREATE OR REPLACE FUNCTION public.check_invoice_subtotal(p_id uuid)
 RETURNS void
 LANGUAGE plpgsql
AS $function$
DECLARE
    declared NUMERIC(12, 2);
    computed NUMERIC(12, 2);
BEGIN
    SELECT subtotal INTO declared FROM public.invoices WHERE id = p_id;
    IF declared IS NULL THEN
        RETURN;  -- the invoice is gone in this transaction; nothing to check
    END IF;
    SELECT COALESCE(SUM(line_total - tax_amount), 0) INTO computed
      FROM public.invoice_items WHERE invoice_id = p_id AND is_deleted = FALSE;
    IF declared <> computed THEN
        RAISE EXCEPTION 'invoice % subtotal % does not equal the net of its lines %',
            p_id, declared, computed USING ERRCODE = 'check_violation';
    END IF;
END;
$function$;

-- public.check_return_subtotal: created by 20261208000300_ledger_subtotal_invariant.sql.
--   Unqualified here before this migration: return_items, returns.
CREATE OR REPLACE FUNCTION public.check_return_subtotal(p_id uuid)
 RETURNS void
 LANGUAGE plpgsql
AS $function$
DECLARE
    declared NUMERIC(12, 2);
    computed NUMERIC(12, 2);
BEGIN
    SELECT subtotal INTO declared FROM public.returns WHERE id = p_id;
    IF declared IS NULL THEN
        RETURN;
    END IF;
    SELECT COALESCE(SUM(line_total - tax_amount), 0) INTO computed
      FROM public.return_items WHERE return_id = p_id AND is_deleted = FALSE;
    IF declared <> computed THEN
        RAISE EXCEPTION 'return % subtotal % does not equal the net of its lines %',
            p_id, declared, computed USING ERRCODE = 'check_violation';
    END IF;
END;
$function$;

-- public.forbid_completed_invoice_line_change: created by 20261212000400_invoice_amount_immutability_hardening.sql.
--   Unqualified here before this migration: invoices.
CREATE OR REPLACE FUNCTION public.forbid_completed_invoice_line_change()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    v_invoice UUID;
    v_status  VARCHAR(20);
BEGIN
    v_invoice := COALESCE(NEW.invoice_id, OLD.invoice_id);
    SELECT status INTO v_status FROM public.invoices WHERE id = v_invoice;
    IF v_status IN ('completed', 'cancelled') THEN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION
                'invoice % is %: its lines are final, issue a credit note',
                v_invoice, v_status
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.line_total IS DISTINCT FROM OLD.line_total
           OR NEW.unit_price IS DISTINCT FROM OLD.unit_price
           OR NEW.quantity IS DISTINCT FROM OLD.quantity
           OR NEW.qty_smallest IS DISTINCT FROM OLD.qty_smallest
           OR NEW.tax_amount IS DISTINCT FROM OLD.tax_amount
           OR NEW.is_deleted IS DISTINCT FROM OLD.is_deleted THEN
            RAISE EXCEPTION
                'invoice % is %: its lines are final, issue a credit note',
                v_invoice, v_status
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN COALESCE(NEW, OLD);
END;
$function$;

-- public.ledger_subtotal_mismatches: created by 20261208000300_ledger_subtotal_invariant.sql.
--   Unqualified here before this migration: invoice_items, invoices, return_items, returns.
CREATE OR REPLACE FUNCTION public.ledger_subtotal_mismatches()
 RETURNS TABLE(kind text, id uuid, declared numeric, computed numeric)
 LANGUAGE sql
 STABLE
AS $function$
    SELECT 'invoice', i.id, i.subtotal,
           COALESCE((SELECT SUM(ii.line_total - ii.tax_amount) FROM public.invoice_items ii
                      WHERE ii.invoice_id = i.id AND ii.is_deleted = FALSE), 0)
      FROM public.invoices i
     WHERE i.subtotal <> COALESCE((SELECT SUM(ii.line_total - ii.tax_amount)
                                     FROM public.invoice_items ii
                                    WHERE ii.invoice_id = i.id AND ii.is_deleted = FALSE), 0)
    UNION ALL
    SELECT 'return', r.id, r.subtotal,
           COALESCE((SELECT SUM(ri.line_total - ri.tax_amount) FROM public.return_items ri
                      WHERE ri.return_id = r.id AND ri.is_deleted = FALSE), 0)
      FROM public.returns r
     WHERE r.subtotal <> COALESCE((SELECT SUM(ri.line_total - ri.tax_amount)
                                     FROM public.return_items ri
                                    WHERE ri.return_id = r.id AND ri.is_deleted = FALSE), 0);
$function$;

-- public.ref_attestation_validate: created by 20261213000200_ddi_attestation_binding.sql.
--   Unqualified here before this migration: roles, users.
CREATE OR REPLACE FUNCTION public.ref_attestation_validate()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    v_role_code VARCHAR(50);
    v_full_name VARCHAR(255);
BEGIN
    IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION
            'ref.attestation is append-only: attestation % cannot be edited. '
            'Withdraw it by attesting a new dataset version.', OLD.id
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.reviewer_user_id IS NULL THEN
        RAISE EXCEPTION
            'ref.attestation for dataset_version=% has no reviewer_user_id: a '
            'signature must name a user row, not a typed string', NEW.dataset_version
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT r.code, u.full_name
      INTO v_role_code, v_full_name
      FROM public.users u
      JOIN public.roles r ON r.id = u.role_id
     WHERE u.id = NEW.reviewer_user_id
       AND NOT u.is_deleted
       AND NOT r.is_deleted;

    IF v_role_code IS NULL THEN
        RAISE EXCEPTION
            'ref.attestation reviewer % is not an active user with an active role',
            NEW.reviewer_user_id
            USING ERRCODE = 'check_violation';
    END IF;

    IF v_role_code NOT IN ('pharmacist', 'super_admin') THEN
        RAISE EXCEPTION
            'ref.attestation reviewer % holds role %, which may not attest a '
            'clinical dataset (pharmacist or super_admin required)',
            NEW.reviewer_user_id, v_role_code
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.reviewer_licence IS NULL OR length(btrim(NEW.reviewer_licence)) = 0 THEN
        RAISE EXCEPTION
            'ref.attestation for dataset_version=% has no reviewer_licence: the '
            'licence number held at signing is part of the signature', NEW.dataset_version
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.signed_at > NOW() + INTERVAL '5 minutes' THEN
        RAISE EXCEPTION
            'ref.attestation for dataset_version=% is signed in the future (%)',
            NEW.dataset_version, NEW.signed_at
            USING ERRCODE = 'check_violation';
    END IF;

    -- Snapshots: what the person held at this moment, from the user record, not
    -- from whatever the caller typed into the free-text columns.
    NEW.reviewer_role_code := v_role_code;
    NEW.reviewer_role := v_role_code;
    NEW.reviewer_name := v_full_name;

    RETURN NEW;
END;
$function$;

-- public.return_branch_guard: created by 20261210001100_return_scope_guards.sql.
--   Unqualified here before this migration: invoices.
CREATE OR REPLACE FUNCTION public.return_branch_guard()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    invoice_branch UUID;
BEGIN
    SELECT branch_id INTO invoice_branch
      FROM public.invoices
     WHERE id = NEW.original_invoice_id;

    IF invoice_branch IS NULL THEN
        RAISE EXCEPTION 'E-RET-010: the invoice a return credits does not exist'
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.branch_id <> invoice_branch THEN
        RAISE EXCEPTION 'E-RET-011: a return must be booked in the branch that sold the invoice'
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$function$;

-- public.return_item_scope_guard: created by 20261210001100_return_scope_guards.sql.
--   Unqualified here before this migration: invoice_items, return_items, returns.
CREATE OR REPLACE FUNCTION public.return_item_scope_guard()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    return_branch UUID;
    invoice_id UUID;
    sold_qty DECIMAL(10,3);
    item_invoice UUID;
    already_returned DECIMAL(12,3);
BEGIN
    SELECT r.branch_id, r.original_invoice_id
      INTO return_branch, invoice_id
      FROM public.returns r
     WHERE r.id = NEW.return_id;

    IF return_branch IS NULL THEN
        RAISE EXCEPTION 'E-RET-012: the return a line belongs to does not exist'
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.branch_id <> return_branch THEN
        RAISE EXCEPTION 'E-RET-013: a return line must belong to its return''s branch'
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.invoice_item_id IS NULL THEN
        RETURN NEW;
    END IF;

    SELECT ii.invoice_id, ii.quantity
      INTO item_invoice, sold_qty
      FROM public.invoice_items ii
     WHERE ii.id = NEW.invoice_item_id;

    IF item_invoice IS NULL THEN
        RAISE EXCEPTION 'E-RET-014: the invoice line a return line credits does not exist'
            USING ERRCODE = 'check_violation';
    END IF;

    IF item_invoice <> invoice_id THEN
        RAISE EXCEPTION
            'E-RET-015: a return line must credit a line of the invoice the return names'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT COALESCE(SUM(ri.quantity), 0)
      INTO already_returned
      FROM public.return_items ri
     WHERE ri.invoice_item_id = NEW.invoice_item_id
       AND ri.is_deleted = FALSE
       AND ri.id <> NEW.id;

    IF already_returned + NEW.quantity > sold_qty THEN
        RAISE EXCEPTION
            'E-RET-016: returning % would exceed the % sold on that invoice line (already returned: %)',
            NEW.quantity, sold_qty, already_returned
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$function$;

-- public.validate_license_clock_chain: created by 20260711002900_license_state.sql.
--   Unqualified here before this migration: license_clock_events.
CREATE OR REPLACE FUNCTION public.validate_license_clock_chain()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    last_seq        BIGINT;
    last_entry_hash VARCHAR(64);
BEGIN
    PERFORM pg_advisory_xact_lock(740029001);

    IF NEW.seq IS NULL OR NEW.seq <= 0 THEN
        RAISE EXCEPTION 'license_clock_events.seq must be a positive integer';
    END IF;

    SELECT seq, entry_hash INTO last_seq, last_entry_hash
    FROM public.license_clock_events ORDER BY seq DESC LIMIT 1;

    IF last_seq IS NULL THEN
        IF NEW.seq <> 1 THEN
            RAISE EXCEPTION 'license_clock_events: genesis row must have seq = 1 (got %)', NEW.seq;
        END IF;
        IF NEW.prev_hash IS NOT NULL THEN
            RAISE EXCEPTION 'license_clock_events: genesis row must have NULL prev_hash';
        END IF;
    ELSE
        IF NEW.seq <> last_seq + 1 THEN
            RAISE EXCEPTION 'license_clock_events: seq must be % (got %)', last_seq + 1, NEW.seq;
        END IF;
        IF NEW.prev_hash IS NULL OR NEW.prev_hash <> last_entry_hash THEN
            RAISE EXCEPTION 'license_clock_events: prev_hash must reference the last entry (% )', last_entry_hash;
        END IF;
    END IF;

    RETURN NEW;
END;
$function$;
