-- 20261229000700 — an invoice records which tax system it was issued under
--
-- THE CREDIT NOTE THAT WAS NEVER FILED. return_service resolved the branch's tax profile at RETURN
-- time and passed its einvoice_system into enqueue_for_return, which returns immediately when the
-- value is not `eta_ereceipt` - no row, no reason, no log. The invoice carried no record of the
-- value the SALE was made under, so a profile changed in between (enrolment paused, system
-- switched, profile re-pointed) meant a returned sale stayed valid at the authority with no credit
-- note behind it, and nothing on the device said so. A pharmacy finds that in an audit.
--
-- The sale now records the value it resolved, the same way it records the identity it printed
-- (20261229000600): the return reads the invoice's value rather than today's profile.
--
-- NULL is "not recorded", NOT "not on ETA": every sale written before this column exists carries
-- NULL, and the return path treats that as unknown rather than as a decision - it names the fact in
-- the row it writes instead of skipping the document.

ALTER TABLE invoices
    ADD COLUMN IF NOT EXISTS einvoice_system VARCHAR(30);
