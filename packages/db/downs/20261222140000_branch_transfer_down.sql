-- 20261222140000_branch_transfer_down.sql
--
-- WHAT IS LOST BY REVERTING THIS. The document that says stock is between branches. After this runs
-- there is no transfer: a box that has left one branch and not yet arrived at the other is on
-- nobody's shelf in the product, and no screen can say where it is. The inventory report goes back to
-- printing transfer_in and transfer_out as permanent zeros, which under those labels reads as "no
-- transfers this period" - a measured-looking claim about a capability that no longer exists.
--
-- A TRANSFER IN TRANSIT STOPS THE ROLLBACK. Status 'sent' means the goods have physically left the
-- sending branch: the batches were decremented and the transfer_out movement was written. Dropping
-- the document would leave that stock with no record of where it went, and the two branches would
-- disagree about their own stocktake with nothing in the database to settle it. The file refuses
-- while any transfer is 'sent' and names them.
--
-- THE OTHER STATES DO NOT STOP IT, and the difference is deliberate. A 'draft' transfer is paperwork
-- for goods that never moved, so dropping it loses nothing but the draft. A 'received' transfer's
-- stock movements remain in stock_movements (both the transfer_out and the transfer_in), so the
-- physical fact survives even though the document explaining it does not - what is lost there is the
-- paperwork, not the stock.
--
-- The counter's closed list is restored without 'transfer'. Numbering continues from whatever the
-- counter reached; the constraint only decides which document types may ask for a number.

DO $$
DECLARE
    in_transit INTEGER;
    sample TEXT;
BEGIN
    SELECT count(*) INTO in_transit FROM branch_transfers WHERE status = 'sent';
    IF in_transit > 0 THEN
        SELECT string_agg(transfer_number, ', ' ORDER BY business_day)
          INTO sample
          FROM (SELECT transfer_number, business_day FROM branch_transfers
                 WHERE status = 'sent' ORDER BY business_day LIMIT 20) s;
        RAISE EXCEPTION
            '% transfer(s) are in transit: %. Their stock has already left the sending branch, so '
            'reverting this migration would leave it recorded nowhere. Receive or resolve them '
            'first.', in_transit, sample
            USING ERRCODE = 'check_violation';
    END IF;
END $$;

DROP TABLE IF EXISTS branch_transfer_lines;
DROP TABLE IF EXISTS branch_transfers;

ALTER TABLE document_number_counters DROP CONSTRAINT IF EXISTS document_number_counters_type_known;
ALTER TABLE document_number_counters ADD CONSTRAINT document_number_counters_type_known
    CHECK (doc_type IN ('invoice', 'return', 'purchase_order', 'prescription'));
