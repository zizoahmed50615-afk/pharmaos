-- 20261222140000_branch_transfer.sql
-- Stock moving between branches of the same pharmacy, as a document with a state.
--
-- Why this exists: `stock_movements` has accepted transfer_in and transfer_out since the
-- vocabulary was written, and nothing in the tree ever wrote one. The inventory report printed
-- both buckets as permanent zero, which under the label "transfer_in" reads as "no transfers this
-- period" - a measured-looking claim about a capability the product did not have. A pharmacy with
-- two branches could not move a box between them and could not tell, from the product, that it
-- could not.
--
-- Why a DOCUMENT and not two movements in one transaction: the goods spend time in a car. An
-- atomic both-sides transfer would make stock vanish from one branch and appear in the other the
-- same instant, so a stocktake taken while the box is in transit would be wrong in both places,
-- and neither branch could say where it was. The document carries the state instead:
--
--   draft     written down, nothing has moved. Editable, cancellable.
--   sent      the stock has LEFT the sending branch (transfer_out movement written, the source
--             batches decremented). It is now IN TRANSIT: nobody's shelf, the pharmacy's goods.
--   received  the stock has ARRIVED at the receiving branch (a batch created there, transfer_in
--             movement written). The document is finished.
--   cancelled only from draft: nothing has moved, so nothing has to be put back. A sent transfer
--             is completed by receiving it, not by cancelling it - the goods are already out of
--             the building, and "cancel" would have to invent a return.
--
-- The in-transit figure is therefore DERIVED, never stored: a transfer is in transit exactly while
-- it is sent and not received, and storing a second copy of that fact is how the two records
-- disagree later. The report asks the document.

-- The counter table only knows the document kinds that existed when it was written; a transfer
-- number is allocated from the same counter, so the closed list has to learn the new kind. Same
-- shape as 20261221110000 did for prescriptions.
ALTER TABLE document_number_counters
    DROP CONSTRAINT document_number_counters_type_known;
ALTER TABLE document_number_counters
    ADD CONSTRAINT document_number_counters_type_known
    CHECK (doc_type IN ('invoice', 'return', 'purchase_order', 'prescription', 'transfer'));

CREATE TABLE branch_transfers (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    -- The sending branch. `branch_id` rather than `from_branch_id` because document numbering,
    -- the branch guard and every list endpoint in this tree key on branch_id, and a second name
    -- for the same idea is a second rule about which one to filter on.
    branch_id           UUID NOT NULL REFERENCES branches(id),
    to_branch_id        UUID NOT NULL REFERENCES branches(id),
    transfer_number     VARCHAR(32) NOT NULL,
    status              VARCHAR(12) NOT NULL DEFAULT 'draft',
    note                TEXT,

    -- The day the document belongs to, recorded at issue like every other document (21 Dec).
    business_day        DATE NOT NULL,

    sent_at             TIMESTAMPTZ,
    sent_by             UUID REFERENCES users(id),
    received_at         TIMESTAMPTZ,
    received_by         UUID REFERENCES users(id),
    cancelled_at        TIMESTAMPTZ,
    cancelled_by        UUID REFERENCES users(id),

    is_deleted          BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version        BIGINT NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by          UUID REFERENCES users(id),
    updated_by          UUID REFERENCES users(id),

    CONSTRAINT chk_branch_transfers_status CHECK (
        status IN ('draft', 'sent', 'received', 'cancelled')
    ),
    -- A transfer to yourself is not a transfer; it is a stock adjustment wearing a document.
    CONSTRAINT chk_branch_transfers_branches CHECK (branch_id <> to_branch_id),
    -- Each state carries the stamp that proves it, and a state without its stamp is a document
    -- that claims something nobody signed for.
    CONSTRAINT chk_branch_transfers_stamps CHECK (
        (status = 'draft' AND sent_at IS NULL AND received_at IS NULL AND cancelled_at IS NULL)
        OR (status = 'sent' AND sent_at IS NOT NULL AND received_at IS NULL
            AND cancelled_at IS NULL)
        OR (status = 'received' AND sent_at IS NOT NULL AND received_at IS NOT NULL
            AND cancelled_at IS NULL)
        OR (status = 'cancelled' AND sent_at IS NULL AND received_at IS NULL
            AND cancelled_at IS NOT NULL)
    )
);

-- Numbered per branch and local day like every other document (services/numbering.py).
CREATE UNIQUE INDEX uq_branch_transfers_number ON branch_transfers (branch_id, transfer_number);

-- The two questions the product asks: "what have I sent that has not arrived" and "what is
-- coming to me".
CREATE INDEX idx_branch_transfers_out
    ON branch_transfers (branch_id, status, sent_at) WHERE NOT is_deleted;
CREATE INDEX idx_branch_transfers_in
    ON branch_transfers (to_branch_id, status, sent_at) WHERE NOT is_deleted;

CREATE TRIGGER trg_branch_transfers_touch BEFORE UPDATE ON branch_transfers
    FOR EACH ROW EXECUTE FUNCTION touch_row();

COMMENT ON TABLE branch_transfers IS
    'Stock moved between two branches of the same pharmacy: draft (nothing moved) -> sent (out of '
    'the sending branch, in transit) -> received (arrived at the receiving branch). Cancellable '
    'only from draft. The in-transit figure is derived from status, never stored.';

CREATE TABLE branch_transfer_lines (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    transfer_id         UUID NOT NULL REFERENCES branch_transfers(id),
    medication_id       UUID NOT NULL REFERENCES medications(id),
    -- The batch the units leave from. Kept as the line's identity: the same medicine from two
    -- batches with different expiries is two lines, because the receiving branch must get both
    -- expiries, not an average of them.
    source_batch_id     UUID NOT NULL REFERENCES medication_batches(id),
    -- The batch created at the receiving branch when the transfer is received. NULL while the
    -- goods are in transit, which is exactly when there is no such batch yet.
    receiving_batch_id  UUID REFERENCES medication_batches(id),

    -- Smallest units, like every other stock quantity in this tree.
    quantity            DECIMAL(12,3) NOT NULL,
    -- The source batch's cost per smallest unit, frozen at send: the receiving branch's new batch
    -- is created at THIS cost, so moving stock between branches does not silently revalue it.
    unit_cost           DECIMAL(14,4) NOT NULL,

    is_deleted          BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version        BIGINT NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by          UUID REFERENCES users(id),
    updated_by          UUID REFERENCES users(id),

    CONSTRAINT chk_branch_transfer_lines_quantity CHECK (quantity > 0 AND unit_cost >= 0),
    CONSTRAINT uq_branch_transfer_lines_batch UNIQUE (transfer_id, source_batch_id)
);

CREATE INDEX idx_branch_transfer_lines_transfer
    ON branch_transfer_lines (transfer_id) WHERE NOT is_deleted;

CREATE TRIGGER trg_branch_transfer_lines_touch BEFORE UPDATE ON branch_transfer_lines
    FOR EACH ROW EXECUTE FUNCTION touch_row();

COMMENT ON TABLE branch_transfer_lines IS
    'One batch of one medicine moving between branches. receiving_batch_id is NULL until the '
    'transfer is received; the receiving batch is created at the unit_cost frozen here.';
