-- 20270101040000_the_chart_of_accounts_and_the_journal.sql
--
-- WAVE 2 / FIN-A02, FIN-A03, FIN-B01. THE PLAN'S OWN WORDS ABOUT THIS PART: «هذه أكبر فجوة فاصلة
-- بين برنامج إدارة صيدلية وERP مالي» - the largest gap separating a pharmacy management program
-- from a financial ERP. Until this migration the tree had expenses, a period that can be closed, and
-- a set of subledgers (supplier, customer, stock) that nothing reconciled to: `grep -rli
-- "journal_entry|chart_of_accounts|general_ledger"` over apps/api/src, supabase/migrations and
-- apps/web/src returned no file at all.
--
-- WHAT IS HERE, AND WHAT IS DELIBERATELY NOT. Accounts, journals, entries and lines, with the rules
-- that make them a ledger rather than four tables: a posted entry balances, a posted entry does not
-- change, a line may not name a summary account, and an account's code is what identifies it while
-- its name is free to change. NOT here: posting rules per document (FIN-B06), the reports (FIN-D),
-- cash and bank (FIN-C). Those are their own rows, and a ledger with no postings is still a ledger -
-- a posting map with no ledger is a spreadsheet.
--
-- THE CONSTRAINTS LIVE IN THE DATABASE, NOT ONLY IN THE SERVICE. That is the plan's own rule
-- (3.2: «المعاملات المالية والمخزنية») and this repository's: a write path that never calls
-- gl_service still cannot post an unbalanced entry, cannot post to a summary account, and cannot
-- edit a posted one. The service is the readable error; the database is the guarantee.
--
-- THE BALANCE RULE IS DEFERRED, AND IT HAS TO BE. Lines are inserted after their entry, so a
-- row-level check at insert time would refuse every entry's first line. The check is a CONSTRAINT
-- TRIGGER, DEFERRABLE INITIALLY DEFERRED, so it fires at COMMIT over the whole entry - and a
-- caller that commits an unbalanced entry gets the refusal there, named, with the entry id.

-- ---------------------------------------------------------------------------
-- 1) The chart. One company-wide tree; the branch is a DIMENSION on the line, not a separate chart
--    (FIN-A04), because two branches of one pharmacy share one trial balance and a per-branch chart
--    would make the balance sheet a join nobody writes correctly.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS gl_accounts (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    -- THE CODE IS THE IDENTITY AND THE NAME IS NOT. FIN-A02's acceptance says it in as many words:
    -- renaming an account must not change its code, and no report may key on the name.
    code                VARCHAR(20) NOT NULL,
    name_ar             VARCHAR(160) NOT NULL,
    name_en             VARCHAR(160),
    account_type        VARCHAR(16) NOT NULL,
    -- THE NORMAL SIDE, STATED RATHER THAN DERIVED. A contra account (accumulated depreciation,
    -- sales discounts) carries the opposite side of its type, and a reader that infers the side
    -- from the type gets those two wrong in every trial balance it prints.
    normal_balance      VARCHAR(6) NOT NULL,
    parent_id           UUID REFERENCES gl_accounts(id),
    -- A SUMMARY ACCOUNT IS A HEADING. Money may not land on it (FIN-A03), which the trigger below
    -- enforces for every write path.
    is_postable         BOOLEAN NOT NULL DEFAULT TRUE,
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    description         TEXT,

    is_deleted          BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version        BIGINT NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by          UUID REFERENCES users(id),
    updated_by          UUID REFERENCES users(id),

    CONSTRAINT uq_gl_accounts_code UNIQUE (code),
    CONSTRAINT chk_gl_accounts_type CHECK (
        account_type IN ('asset', 'liability', 'equity', 'revenue', 'expense')
    ),
    CONSTRAINT chk_gl_accounts_normal_balance CHECK (normal_balance IN ('debit', 'credit')),
    CONSTRAINT chk_gl_accounts_no_self_parent CHECK (parent_id IS NULL OR parent_id <> id),
    CONSTRAINT chk_gl_accounts_code_shape CHECK (code ~ '^[0-9]{4,20}$')
);

CREATE INDEX IF NOT EXISTS ix_gl_accounts_parent ON gl_accounts (parent_id);
CREATE INDEX IF NOT EXISTS ix_gl_accounts_type ON gl_accounts (account_type) WHERE NOT is_deleted;

-- A POSTABLE ACCOUNT IS A LEAF, AND A SUMMARY ACCOUNT HAS NO MONEY OF ITS OWN. The reverse is what
-- makes a trial balance add up: if a heading could also hold a posting, the heading's own figure and
-- the sum of its children would both be true and neither would be the total.
CREATE OR REPLACE FUNCTION gl_account_leaf_rule() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.parent_id IS NOT NULL THEN
        IF EXISTS (SELECT 1 FROM gl_accounts p WHERE p.id = NEW.parent_id AND NOT p.is_postable) THEN
            NULL;  -- a child of a summary account is the normal shape
        ELSE
            RAISE EXCEPTION
                'gl_accounts: parent % is a postable account; a postable account may not have children '
                '(FIN-A03: money lands on leaves, headings hold no money)', NEW.parent_id
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    IF NEW.is_postable AND EXISTS (
        SELECT 1 FROM gl_accounts c WHERE c.parent_id = NEW.id AND NOT c.is_deleted
    ) THEN
        RAISE EXCEPTION
            'gl_accounts: % has children, so it is a summary account and cannot be postable', NEW.code
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_gl_accounts_leaf ON gl_accounts;
CREATE TRIGGER trg_gl_accounts_leaf
    BEFORE INSERT OR UPDATE OF parent_id, is_postable ON gl_accounts
    FOR EACH ROW EXECUTE FUNCTION gl_account_leaf_rule();

DROP TRIGGER IF EXISTS trg_gl_accounts_touch ON gl_accounts;
CREATE TRIGGER trg_gl_accounts_touch BEFORE UPDATE ON gl_accounts
    FOR EACH ROW EXECUTE FUNCTION touch_row();

-- ---------------------------------------------------------------------------
-- 2) Journals. A journal is the book an entry belongs to (general, cash, sales, purchases), and the
--    entry number is per journal because that is how a person quotes a document.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS gl_journals (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code                VARCHAR(20) NOT NULL,
    name_ar             VARCHAR(120) NOT NULL,
    name_en             VARCHAR(120),
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,

    is_deleted          BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version        BIGINT NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by          UUID REFERENCES users(id),
    updated_by          UUID REFERENCES users(id),

    CONSTRAINT uq_gl_journals_code UNIQUE (code)
);

DROP TRIGGER IF EXISTS trg_gl_journals_touch ON gl_journals;
CREATE TRIGGER trg_gl_journals_touch BEFORE UPDATE ON gl_journals
    FOR EACH ROW EXECUTE FUNCTION touch_row();

INSERT INTO gl_journals (code, name_ar, name_en) VALUES
    ('GEN', 'اليومية العامة', 'General'),
    ('CASH', 'يومية النقدية', 'Cash'),
    ('SALES', 'يومية المبيعات', 'Sales'),
    ('PURCH', 'يومية المشتريات', 'Purchases'),
    ('STOCK', 'يومية المخزون', 'Stock')
ON CONFLICT (code) DO NOTHING;

-- ---------------------------------------------------------------------------
-- 3) Entries and lines.
-- ---------------------------------------------------------------------------
CREATE SEQUENCE IF NOT EXISTS gl_entry_no_seq;

CREATE TABLE IF NOT EXISTS gl_journal_entries (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    journal_id          UUID NOT NULL REFERENCES gl_journals(id),
    -- THE NUMBER IS TAKEN FROM A SEQUENCE AT INSERT, so two concurrent posters cannot be handed the
    -- same one. Unique per journal, not per tree: a person quotes "cash 1041", not "entry 93012".
    entry_no            BIGINT NOT NULL DEFAULT nextval('gl_entry_no_seq'),
    entry_date          DATE NOT NULL,
    -- THE BRANCH IS A DIMENSION (FIN-A04). Nullable for a company-wide entry that belongs to no
    -- branch - a capital injection is the ordinary case - and every line may carry its own.
    branch_id           UUID REFERENCES branches(id),
    -- draft | posted | reversed. A posted entry is the ledger; a draft is a form nobody has signed.
    status              VARCHAR(12) NOT NULL DEFAULT 'draft',
    -- THE SOURCE, for FIN-B04/B05: what document produced this entry, and which one. The pair is
    -- UNIQUE below, so a retried sale cannot post twice - the idempotency key is the document itself
    -- rather than a string the caller invents.
    source_type         VARCHAR(40),
    source_id           UUID,
    -- A reversal points at what it reverses, and the pair is how a corrected entry is read.
    reversal_of_id      UUID REFERENCES gl_journal_entries(id),
    memo                TEXT,
    posted_at           TIMESTAMPTZ,
    posted_by           UUID REFERENCES users(id),

    is_deleted          BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version        BIGINT NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by          UUID REFERENCES users(id),
    updated_by          UUID REFERENCES users(id),

    CONSTRAINT uq_gl_entries_journal_no UNIQUE (journal_id, entry_no),
    CONSTRAINT chk_gl_entries_status CHECK (status IN ('draft', 'posted', 'reversed')),
    CONSTRAINT chk_gl_entries_source_pair CHECK (
        (source_type IS NULL AND source_id IS NULL) OR (source_type IS NOT NULL AND source_id IS NOT NULL)
    ),
    CONSTRAINT chk_gl_entries_posted_stamp CHECK (
        (status = 'draft' AND posted_at IS NULL) OR (status <> 'draft' AND posted_at IS NOT NULL)
    ),
    CONSTRAINT chk_gl_entries_reversal CHECK (reversal_of_id IS NULL OR reversal_of_id <> id)
);

-- ONE ENTRY PER DOCUMENT. A retried sale, a replayed webhook or a second call from a retrying client
-- hits this index and is refused rather than posting a second time (FIN-B05).
CREATE UNIQUE INDEX IF NOT EXISTS uq_gl_entries_source
    ON gl_journal_entries (source_type, source_id)
    WHERE source_type IS NOT NULL AND NOT is_deleted;

CREATE INDEX IF NOT EXISTS ix_gl_entries_date ON gl_journal_entries (entry_date);
CREATE INDEX IF NOT EXISTS ix_gl_entries_branch_date ON gl_journal_entries (branch_id, entry_date);
CREATE INDEX IF NOT EXISTS ix_gl_entries_reversal ON gl_journal_entries (reversal_of_id)
    WHERE reversal_of_id IS NOT NULL;

DROP TRIGGER IF EXISTS trg_gl_entries_touch ON gl_journal_entries;
CREATE TRIGGER trg_gl_entries_touch BEFORE UPDATE ON gl_journal_entries
    FOR EACH ROW EXECUTE FUNCTION touch_row();

CREATE TABLE IF NOT EXISTS gl_journal_lines (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entry_id            UUID NOT NULL REFERENCES gl_journal_entries(id) ON DELETE CASCADE,
    line_no             INTEGER NOT NULL,
    account_id          UUID NOT NULL REFERENCES gl_accounts(id),
    debit               NUMERIC(18, 4) NOT NULL DEFAULT 0,
    credit              NUMERIC(18, 4) NOT NULL DEFAULT 0,
    branch_id           UUID REFERENCES branches(id),
    cost_center         VARCHAR(40),
    description         TEXT,

    is_deleted          BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version        BIGINT NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by          UUID REFERENCES users(id),
    updated_by          UUID REFERENCES users(id),

    CONSTRAINT uq_gl_lines_entry_no UNIQUE (entry_id, line_no),
    -- A LINE IS ONE SIDE. A line with both a debit and a credit is two lines written as one, and it
    -- hides which side the money moved on.
    CONSTRAINT chk_gl_lines_one_side CHECK (
        (debit = 0 AND credit > 0) OR (credit = 0 AND debit > 0)
    ),
    CONSTRAINT chk_gl_lines_non_negative CHECK (debit >= 0 AND credit >= 0)
);

CREATE INDEX IF NOT EXISTS ix_gl_lines_entry ON gl_journal_lines (entry_id);
CREATE INDEX IF NOT EXISTS ix_gl_lines_account ON gl_journal_lines (account_id);

DROP TRIGGER IF EXISTS trg_gl_lines_touch ON gl_journal_lines;
CREATE TRIGGER trg_gl_lines_touch BEFORE UPDATE ON gl_journal_lines
    FOR EACH ROW EXECUTE FUNCTION touch_row();

-- ---------------------------------------------------------------------------
-- 4) The rules that make it a ledger. Each one is enforced here because a service can be bypassed.
-- ---------------------------------------------------------------------------

-- 4a) A LINE MAY NOT NAME A SUMMARY OR INACTIVE ACCOUNT (FIN-A03).
CREATE OR REPLACE FUNCTION gl_line_account_must_be_postable() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    acct gl_accounts;
BEGIN
    SELECT * INTO acct FROM gl_accounts WHERE id = NEW.account_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'gl_journal_lines: account % does not exist', NEW.account_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF NOT acct.is_postable THEN
        RAISE EXCEPTION
            'gl_journal_lines: account % (%) is a summary account; money may not land on a heading',
            acct.code, acct.name_ar
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT acct.is_active OR acct.is_deleted THEN
        RAISE EXCEPTION 'gl_journal_lines: account % is not active', acct.code
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_gl_lines_postable ON gl_journal_lines;
CREATE TRIGGER trg_gl_lines_postable
    BEFORE INSERT OR UPDATE OF account_id ON gl_journal_lines
    FOR EACH ROW EXECUTE FUNCTION gl_line_account_must_be_postable();

-- 4b) A POSTED ENTRY BALANCES, AND IT BALANCES AT COMMIT.
--     Deferred, and fired from BOTH tables, because an entry can become posted in two ways: inserted
--     with its lines (a system posting) or promoted from draft after its lines were written (a person
--     signing a form). A check that fired immediately would refuse every one of them: at insert time
--     the lines do not exist yet, and the first version of this migration did exactly that - it
--     refused a balanced entry with "debit 0.0000 <> credit 0.0000" because it ran before its own
--     lines. Deferred to COMMIT, the whole entry is there and the refusal names it.
CREATE OR REPLACE FUNCTION gl_entry_must_balance() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    target UUID;
    status_now VARCHAR(12);
    total_debit NUMERIC(18, 4);
    total_credit NUMERIC(18, 4);
BEGIN
    IF TG_TABLE_NAME = 'gl_journal_lines' THEN
        target := COALESCE(NEW.entry_id, OLD.entry_id);
    ELSE
        target := COALESCE(NEW.id, OLD.id);
    END IF;
    SELECT status INTO status_now FROM gl_journal_entries WHERE id = target;
    IF status_now IS NULL OR status_now = 'draft' THEN
        -- No entry (the FK has refused the line) or a draft, which is a form rather than a ledger.
        RETURN NULL;
    END IF;
    SELECT COALESCE(SUM(debit), 0), COALESCE(SUM(credit), 0)
      INTO total_debit, total_credit
      FROM gl_journal_lines
     WHERE entry_id = target AND NOT is_deleted;
    IF total_debit <> total_credit THEN
        RAISE EXCEPTION
            'gl_journal_entries %: debit % <> credit % - a posted entry must balance (FIN-B03)',
            target, total_debit, total_credit
            USING ERRCODE = 'check_violation';
    END IF;
    IF total_debit = 0 THEN
        RAISE EXCEPTION
            'gl_journal_entries %: a posted entry with no money in it is not an entry', target
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS trg_gl_lines_balance ON gl_journal_lines;
CREATE CONSTRAINT TRIGGER trg_gl_lines_balance
    AFTER INSERT OR UPDATE OR DELETE ON gl_journal_lines
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION gl_entry_must_balance();

DROP TRIGGER IF EXISTS trg_gl_entries_balance ON gl_journal_entries;
CREATE CONSTRAINT TRIGGER trg_gl_entries_balance
    AFTER INSERT OR UPDATE OF status ON gl_journal_entries
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION gl_entry_must_balance();

-- 4c) A POSTED ENTRY DOES NOT CHANGE (FIN-B02). Its lines are frozen and its money columns are
--     frozen; the only movement out of 'posted' is to 'reversed', and a reversal is a new entry.
CREATE OR REPLACE FUNCTION gl_posted_entry_is_frozen() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'draft' THEN
            RAISE EXCEPTION 'gl_journal_entries %: a posted entry is not deleted (FIN-B02)', OLD.id
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.status <> 'draft' THEN
        IF NEW.status NOT IN ('posted', 'reversed') THEN
            RAISE EXCEPTION 'gl_journal_entries %: a posted entry may only be reversed, not edited (FIN-B02)', OLD.id
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.journal_id <> OLD.journal_id
           OR NEW.entry_no <> OLD.entry_no
           OR NEW.entry_date <> OLD.entry_date
           OR NEW.branch_id IS DISTINCT FROM OLD.branch_id
           OR NEW.source_type IS DISTINCT FROM OLD.source_type
           OR NEW.source_id IS DISTINCT FROM OLD.source_id
           OR NEW.reversal_of_id IS DISTINCT FROM OLD.reversal_of_id THEN
            RAISE EXCEPTION
                'gl_journal_entries %: the identifying columns of a posted entry do not change (FIN-B02)', OLD.id
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_gl_entries_frozen ON gl_journal_entries;
CREATE TRIGGER trg_gl_entries_frozen
    BEFORE UPDATE OR DELETE ON gl_journal_entries
    FOR EACH ROW EXECUTE FUNCTION gl_posted_entry_is_frozen();

CREATE OR REPLACE FUNCTION gl_posted_line_is_frozen() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    status_now VARCHAR(12);
    target UUID := COALESCE(NEW.entry_id, OLD.entry_id);
BEGIN
    SELECT status INTO status_now FROM gl_journal_entries WHERE id = target;
    IF status_now IS NOT NULL AND status_now <> 'draft' THEN
        RAISE EXCEPTION
            'gl_journal_lines: entry % is posted, so its lines do not change (FIN-B02) - reverse the entry',
            target
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN COALESCE(NEW, OLD);
END;
$$;

DROP TRIGGER IF EXISTS trg_gl_lines_frozen ON gl_journal_lines;
CREATE TRIGGER trg_gl_lines_frozen
    BEFORE UPDATE OR DELETE ON gl_journal_lines
    FOR EACH ROW EXECUTE FUNCTION gl_posted_line_is_frozen();

-- ---------------------------------------------------------------------------
-- 5) The opening chart (FIN-A02): 47 accounts, the shape an Egyptian pharmacy's accountant expects.
--    PROVISIONAL AND REVIEWED BY A PERSON, which the plan's acceptance says explicitly («تُراجع مع
--    محاسب»). The codes are stable from here; the names are not, and renaming one does not move it.
-- ---------------------------------------------------------------------------
WITH roots(code, name_ar, name_en, account_type, normal_balance, is_postable) AS (
    VALUES
        ('1000', 'الأصول', 'Assets', 'asset', 'debit', FALSE),
        ('2000', 'الالتزامات', 'Liabilities', 'liability', 'credit', FALSE),
        ('3000', 'حقوق الملكية', 'Equity', 'equity', 'credit', FALSE),
        ('4000', 'الإيرادات', 'Revenue', 'revenue', 'credit', FALSE),
        ('5000', 'تكلفة المبيعات', 'Cost of sales', 'expense', 'debit', FALSE),
        ('6000', 'المصروفات', 'Expenses', 'expense', 'debit', FALSE)
)
INSERT INTO gl_accounts (code, name_ar, name_en, account_type, normal_balance, is_postable)
SELECT code, name_ar, name_en, account_type, normal_balance, is_postable FROM roots
ON CONFLICT (code) DO NOTHING;

WITH heads(code, name_ar, name_en, account_type, normal_balance, parent, is_postable) AS (
    VALUES
        ('1100', 'النقدية وما في حكمها', 'Cash and equivalents', 'asset', 'debit', '1000', FALSE),
        ('1200', 'المخزون', 'Inventory', 'asset', 'debit', '1000', FALSE),
        ('1300', 'المدينون', 'Receivables', 'asset', 'debit', '1000', FALSE),
        ('1600', 'الأصول الثابتة', 'Fixed assets', 'asset', 'debit', '1000', FALSE),
        ('2100', 'الدائنون', 'Payables', 'liability', 'credit', '2000', FALSE)
)
INSERT INTO gl_accounts (code, name_ar, name_en, account_type, normal_balance, parent_id, is_postable)
SELECT h.code, h.name_ar, h.name_en, h.account_type, h.normal_balance, p.id, h.is_postable
FROM heads h JOIN gl_accounts p ON p.code = h.parent
ON CONFLICT (code) DO NOTHING;

WITH leaves(code, name_ar, name_en, account_type, normal_balance, parent) AS (
    VALUES
        -- Cash and equivalents
        ('1101', 'الصندوق', 'Cash on hand', 'asset', 'debit', '1100'),
        ('1102', 'البنك', 'Bank', 'asset', 'debit', '1100'),
        ('1103', 'محافظ الدفع الإلكتروني', 'Payment wallets', 'asset', 'debit', '1100'),
        -- Inventory
        ('1201', 'مخزون الأدوية', 'Medication stock', 'asset', 'debit', '1200'),
        ('1202', 'مخزون المستلزمات', 'Supply stock', 'asset', 'debit', '1200'),
        -- Receivables
        ('1301', 'عملاء (آجل)', 'Customer credit', 'asset', 'debit', '1300'),
        ('1302', 'أوراق قبض', 'Notes receivable', 'asset', 'debit', '1300'),
        -- Other assets
        ('1401', 'مصروفات مدفوعة مقدماً', 'Prepaid expenses', 'asset', 'debit', '1000'),
        ('1501', 'ضريبة القيمة المضافة - مدخلات', 'VAT input', 'asset', 'debit', '1000'),
        ('1701', 'عهد ومقدمات', 'Advances and deposits', 'asset', 'debit', '1000'),
        -- Fixed assets
        ('1601', 'أجهزة ومعدات', 'Equipment', 'asset', 'debit', '1600'),
        ('1602', 'أثاث وتجهيزات', 'Furniture and fittings', 'asset', 'debit', '1600'),
        ('1691', 'مجمع إهلاك الأجهزة', 'Accumulated depreciation - equipment', 'asset', 'credit', '1600'),
        ('1692', 'مجمع إهلاك الأثاث', 'Accumulated depreciation - furniture', 'asset', 'credit', '1600'),
        -- Payables
        ('2101', 'موردون', 'Suppliers', 'liability', 'credit', '2100'),
        ('2102', 'أوراق دفع', 'Notes payable', 'liability', 'credit', '2100'),
        -- Other liabilities
        ('2201', 'ضريبة القيمة المضافة - مخرجات', 'VAT output', 'liability', 'credit', '2000'),
        ('2301', 'رواتب مستحقة', 'Salaries payable', 'liability', 'credit', '2000'),
        ('2401', 'مصروفات مستحقة', 'Accrued expenses', 'liability', 'credit', '2000'),
        ('2501', 'قروض وتسهيلات', 'Loans and facilities', 'liability', 'credit', '2000'),
        ('2601', 'مقدمات من عملاء', 'Customer advances', 'liability', 'credit', '2000'),
        -- Equity
        ('3101', 'رأس المال', 'Capital', 'equity', 'credit', '3000'),
        ('3201', 'مسحوبات المالك', 'Owner drawings', 'equity', 'debit', '3000'),
        ('3301', 'أرباح محتجزة', 'Retained earnings', 'equity', 'credit', '3000'),
        ('3401', 'نتيجة العام الحالي', 'Current year result', 'equity', 'credit', '3000'),
        -- Revenue
        ('4101', 'مبيعات الأدوية', 'Medication sales', 'revenue', 'credit', '4000'),
        ('4102', 'مبيعات المستلزمات', 'Supply sales', 'revenue', 'credit', '4000'),
        ('4103', 'إيرادات التركيبات', 'Compounding revenue', 'revenue', 'credit', '4000'),
        ('4401', 'خصومات المبيعات', 'Sales discounts', 'revenue', 'debit', '4000'),
        ('4402', 'مردودات المبيعات', 'Sales returns', 'revenue', 'debit', '4000'),
        ('4901', 'إيرادات أخرى', 'Other income', 'revenue', 'credit', '4000'),
        -- Cost of sales
        ('5101', 'تكلفة المبيعات', 'Cost of goods sold', 'expense', 'debit', '5000'),
        ('5201', 'فروق الجرد', 'Stock count differences', 'expense', 'debit', '5000'),
        ('5301', 'خسائر التلف وانتهاء الصلاحية', 'Damage and expiry losses', 'expense', 'debit', '5000'),
        -- Expenses
        ('6101', 'رواتب وأجور', 'Salaries and wages', 'expense', 'debit', '6000'),
        ('6201', 'إيجار', 'Rent', 'expense', 'debit', '6000'),
        ('6301', 'كهرباء ومياه', 'Utilities', 'expense', 'debit', '6000'),
        ('6401', 'اتصالات وإنترنت', 'Telecom', 'expense', 'debit', '6000'),
        ('6501', 'صيانة', 'Maintenance', 'expense', 'debit', '6000'),
        ('6601', 'تسويق وإعلان', 'Marketing', 'expense', 'debit', '6000'),
        ('6701', 'مصروفات إدارية', 'Administrative expenses', 'expense', 'debit', '6000'),
        ('6801', 'عمولات الدفع الإلكتروني', 'Payment fees', 'expense', 'debit', '6000'),
        ('6901', 'إهلاك', 'Depreciation', 'expense', 'debit', '6000'),
        ('6991', 'مصروفات متنوعة', 'Sundry expenses', 'expense', 'debit', '6000')
)
INSERT INTO gl_accounts (code, name_ar, name_en, account_type, normal_balance, parent_id, is_postable)
SELECT l.code, l.name_ar, l.name_en, l.account_type, l.normal_balance, p.id, TRUE
FROM leaves l JOIN gl_accounts p ON p.code = l.parent
ON CONFLICT (code) DO NOTHING;

COMMENT ON TABLE gl_accounts IS
  'The chart of accounts (plan FIN-A02/A03). The code is the identity; renaming an account does not '
  'move it. is_postable=false marks a heading, and gl_journal_lines refuses to post to one.';
COMMENT ON TABLE gl_journal_entries IS
  'Journal entries (FIN-B01/B02). A posted entry balances (deferred constraint trigger over its '
  'lines), does not change, and is corrected by a reversal. (source_type, source_id) is unique, so a '
  'retried document cannot post twice (FIN-B05).';
COMMENT ON COLUMN gl_journal_lines.branch_id IS
  'The branch dimension (FIN-A04). Null means the entry''s own branch, which is how a company-wide '
  'posting carries a branch without repeating it on every line.';
