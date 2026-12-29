-- The reason a receipt needs a human is a code and its facts, not an English sentence.
--
-- `ereceipt_queue.last_error` was written as prose at fourteen call sites, in English, and the
-- compliance screen printed it verbatim inside an Arabic page. Measured on the 1440 frame of
-- 2026-12-27: a pharmacist reading Arabic saw "the receipt payload could not be built from the
-- sale: KeyError: 'seller'". A stored sentence cannot be rendered in another language, and the
-- screen is the one place a person reads when the authority has refused a document.
--
-- The two new columns are the source of truth: the code names what happened, the parameters carry
-- the facts that vary (the authority's message, an attempt count, the technical detail). The web
-- renders the sentence from its dictionary, in the language the screen is in.
--
-- `last_error` STAYS, AND IT IS NOW DERIVED. It is written by one function that renders the code
-- (ereceipt_reasons.english), not authored per call site, because three readers inside the API
-- still copy it forward: the repair entry keeps the refused attempt's reason, the audit metadata
-- quotes it, and the drain's own record carries it. Dropping the column in the same migration
-- would break those readers for a column whose replacement is not yet everywhere.
--
-- Rows written before this migration have a code of NULL and keep their prose. The screen shows
-- that text as a legacy reason, labelled as English, rather than guessing at a code for it: a
-- guessed code would render a confident Arabic sentence about something the row does not say.
--
-- Idempotent: each column is added only when absent.
ALTER TABLE ereceipt_queue
    ADD COLUMN IF NOT EXISTS last_error_code varchar(48),
    ADD COLUMN IF NOT EXISTS last_error_params jsonb;

-- The queue is read by status, and a row with a code is one a person has to act on; this index
-- serves the screen's "which reasons are piling up" reading without scanning the table.
CREATE INDEX IF NOT EXISTS ix_ereceipt_queue_last_error_code
    ON ereceipt_queue (last_error_code)
    WHERE last_error_code IS NOT NULL;

COMMENT ON COLUMN ereceipt_queue.last_error_code IS
    'Why the row needs a human: a code from services/compliance/ereceipt_reasons.SENTENCES. NULL on rows written before 2026-12-27, which carry prose in last_error.';
COMMENT ON COLUMN ereceipt_queue.last_error_params IS
    'The facts the code''s sentence interpolates: {"detail": ...} for our own technical text, {"authority_message": ...} or {"reasons": [...]} for the authority''s own words, which the screen quotes and never translates.';
