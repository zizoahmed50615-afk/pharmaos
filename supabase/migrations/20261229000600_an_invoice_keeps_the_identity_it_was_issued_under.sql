-- 20261229000600 — an invoice keeps the identity its paper was issued under
--
-- The printed receipt read the branch's settings row at PRINT time, so a reprint months later was
-- not the document that was issued: a pharmacy that changed its name, moved, corrected its tax
-- number or rewrote its return policy reprinted old sales under the new identity. The customer's
-- copy and the till's copy of one sale then disagree, and the one that is evidence of what was
-- handed over is the customer's.
--
-- The snapshot is written by the sale, from the same settings row the sale already reads for its
-- e-receipt decision, and the print path prefers it field by field. NULL on every sale that
-- predates this column: those fall back to the live row, which is what they did before, and the
-- code says so rather than pretending a snapshot exists.
--
-- Not snapshotted, on purpose: paper size and the pharmacist-signature preference are how this
-- till prints, not who issued the document, and the e-receipt state is read live because the QR
-- itself is stored on the queue row rather than rebuilt from settings.

ALTER TABLE invoices
    ADD COLUMN IF NOT EXISTS issuer_snapshot JSONB;
