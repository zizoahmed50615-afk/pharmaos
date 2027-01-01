-- 20270101040000_the_chart_of_accounts_and_the_journal_down.sql
--
-- The reverse of the GL's first migration, in dependency order. It drops what the up created and
-- nothing else: the chart, the journals, the entries and their lines, the three rule triggers and
-- the two rule functions, and the entry-number sequence.
--
-- WHAT IT DOES NOT DO. It does not preserve posted entries. A down migration that archived them
-- would be a second ledger with its own rules, and a rollback is a decision to stop keeping books in
-- this tree rather than a move to keep them elsewhere.

DROP TRIGGER IF EXISTS trg_gl_lines_frozen ON gl_journal_lines;
DROP TRIGGER IF EXISTS trg_gl_lines_postable ON gl_journal_lines;
DROP TRIGGER IF EXISTS trg_gl_lines_balance ON gl_journal_lines;
DROP TRIGGER IF EXISTS trg_gl_lines_touch ON gl_journal_lines;
DROP TRIGGER IF EXISTS trg_gl_entries_frozen ON gl_journal_entries;
DROP TRIGGER IF EXISTS trg_gl_entries_posting_balance ON gl_journal_entries;
DROP TRIGGER IF EXISTS trg_gl_entries_touch ON gl_journal_entries;
DROP TRIGGER IF EXISTS trg_gl_accounts_leaf ON gl_accounts;
DROP TRIGGER IF EXISTS trg_gl_accounts_touch ON gl_accounts;
DROP TRIGGER IF EXISTS trg_gl_journals_touch ON gl_journals;

DROP TABLE IF EXISTS gl_journal_lines;
DROP TABLE IF EXISTS gl_journal_entries;
DROP SEQUENCE IF EXISTS gl_entry_no_seq;
DROP TABLE IF EXISTS gl_journals;
DROP TABLE IF EXISTS gl_accounts;

DROP FUNCTION IF EXISTS gl_posted_line_is_frozen();
DROP FUNCTION IF EXISTS gl_posted_entry_is_frozen();
DROP FUNCTION IF EXISTS gl_posting_must_balance();
DROP FUNCTION IF EXISTS gl_entry_must_balance();
DROP FUNCTION IF EXISTS gl_line_account_must_be_postable();
DROP FUNCTION IF EXISTS gl_account_leaf_rule();
