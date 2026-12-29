"""Egyptian compliance outbox tables (P2-M10 ETA e-receipt, P2-M11 EDA T&T).

Both are outbox queues drained by a background worker; the sale/dispense that
produces them never blocks on the network (rows are enqueued inside the local
transaction). See services/compliance/ for the port/adapter + local simulator.
"""

import datetime as dt
import uuid

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from pharmaos_api.models.base import Base, MandatoryColumnsMixin


class EReceiptQueue(MandatoryColumnsMixin, Base):
    """ETA e-receipt outbox: one row per invoice, drained to the ETA adapter."""

    __tablename__ = "ereceipt_queue"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=False
    )
    # "receipt" for a sale, "credit_note" for a return (P2-M10 / slice A). A
    # return is its own document against the ORIGINAL invoice, so invoice_id
    # repeats and the row is identified by the return it belongs to.
    document_type: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'receipt'")
    )
    return_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("returns.id"), nullable=True
    )
    # The ETA UUID of the original receipt a credit note refers back to. Null
    # when the original sale was never accepted (the credit note then says so
    # instead of inventing a reference).
    original_eta_uuid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Shape of `payload` (1 = the original sale-only document, 2 = document_type
    # + per-line item code). A queued row keeps the version it was built with.
    payload_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    # One of nine stored statuses, and the difference between the two that look alike is the whole
    # point: `accepted` is a 202 - the authority has the document and has NOT judged it - and
    # `validated` is the only status that means the authority accepted the receipt. A 202 is not an
    # acceptance, and the two are not synonyms; reading them as one is how a receipt can look
    # compliant at the till and be marked Invalid an hour later with nothing in the product
    # noticing. The states, and what writes each:
    #
    #   pending      queued, never left this device (enqueue_for_invoice)
    #   held         waiting on another document - a credit note waits for its receipt to be VALID,
    #                which is a stronger condition than accepted (enqueue_for_invoice)
    #   accepted     submitted, ETA answered 202, awaiting the authority's verdict (drain)
    #   validated    the authority accepted it; the ONLY status that means that (poll_validation)
    #   failed       the attempt did not land - network, credentials, a 5xx (drain, enqueue)
    #   rejected     ETA read the document and refused it; retrying cannot help (drain)
    #   invalid      ETA judged it Invalid; the authority's reasons are kept in invalid_reasons
    #   unconfirmed  the attempt went out and no answer came back; retried, bounded (drain)
    #   abandoned    attempts ran out; a human has to look (drain)
    #
    # Two further values never appear on a row, because they describe the ABSENCE of a usable one
    # and only a receipt can report them: "missing" (an enrolled branch with no tax reference for
    # the invoice) and "qr_unavailable" (a reference is stored and the QR cannot be derived from
    # it). Both are built by receipt_service.select_receipt_qr; the client vocabulary that carries
    # all eleven is apps/web/src/lib/ereceipt-state.ts.
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'pending'")
    )
    payload: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    signed_payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    eta_uuid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    qr_data: Mapped[str | None] = mapped_column(Text, nullable=True)
    submission_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # WHY THE ROW NEEDS A HUMAN, AS A CODE PLUS ITS FACTS (2026-12-27). The sentence in `last_error`
    # is English and the compliance screen is Arabic, so the screen renders its own sentence from
    # this code instead of printing prose: services/compliance/ereceipt_reasons.py holds the closed
    # set, and the web dictionary holds the Arabic for each code. `last_error` is now DERIVED from
    # these two by one function rather than authored at each call site; the API's own readers (the
    # repair entry, the audit metadata, the drain record) still copy it forward, which is why it
    # stays. A row written before this change has a null code and keeps its prose, and the screen
    # labels that text as a legacy reason rather than guessing a code for it.
    last_error_code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    last_error_params: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    # The device chain ETA requires: the till this receipt came from, its position in that
    # till's chain, and the uuid it follows. Allocated when the sale is issued, not when the
    # worker sends it - header.uuid and header.previousUUID are mandatory on the way in.
    # The installation, not the till: the licence hardware fingerprint. A till is a business
    # concept (which drawer, which shift) and is optional; the machine is always known.
    device_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    device_sequence: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    previous_uuid: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The document exactly as hashed when the uuid was issued, as JSON TEXT rather than JSONB:
    # ETA's canonical form concatenates in the document's own property order, and jsonb does not
    # preserve order, so a payload that round-trips through it hashes to a different string.
    document_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Why a queued document is waiting rather than pending: a credit note is held until the
    # receipt it refers to is VALID (accepted is not valid). Held is not failed - nothing was
    # attempted, and the drain promotes the row when the condition clears.
    held_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Set only on a re-issue of a receipt the authority marked Invalid.
    reference_old_uuid: Mapped[str | None] = mapped_column(Text, nullable=True)
    # accepted means submitted and not yet judged; validated means the authority accepted it.
    validated_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalid_reasons: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    submitted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    accepted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # A credential fault is a human problem: the row keeps retrying and stays visible, but not at
    # drain cadence. These two carry the growing gap between attempts (a minute to an hour), and
    # are cleared by any call that gets past the token endpoint or by new credentials.
    config_fault_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    next_attempt_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class TtEvent(MandatoryColumnsMixin, Base):
    """EDA track & trace outbox: receive/dispense/destroy/import events reported
    to the national system via the EDA adapter."""

    __tablename__ = "tt_events"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(20), nullable=False)
    pack_serial_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("pack_serials.id"), nullable=True
    )
    gtin: Mapped[str] = mapped_column(String(14), nullable=False)
    serial_number: Mapped[str] = mapped_column(String(64), nullable=False)
    batch_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    expiry_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'pending'")
    )
    report_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    reported_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    payload: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    # A `return` event points at the dispense event it undoes. One reversal per
    # dispense (partial unique index): a pack cannot be taken back twice.
    reverses_event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tt_events.id"), nullable=True
    )


class TtDispenseLog(MandatoryColumnsMixin, Base):
    """One dispensed invoice line, as the EDA dispense record needs it.

    The outbox (`tt_events`) can only hold what was SCANNED: a pack serial is
    the identity of a dispense event, so a line sold without a scan produced no
    row anywhere and could not be reported, counted or reconciled. This table is
    the other half — one row per dispensed line, carrying how much went out and
    how much of it carried a serial, so an unreportable dispense is a visible
    `partial`/`unscanned` row rather than an absence.

    Written inside the sale transaction (atomic with the invoice). `status`:
    `not_required` (the batch carries no captured serials), `complete` (every
    dispensed unit scanned), `partial` (some), `unscanned` (a serialized batch
    with nothing scanned), `review` (the line was sold at a level that is not
    the pack, so units and packs are not comparable — a human reconciles it).
    """

    __tablename__ = "tt_dispense_log"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=False
    )
    invoice_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoice_items.id"), nullable=False
    )
    medication_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medications.id"), nullable=False
    )
    batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_batches.id"), nullable=True
    )
    packaging_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_packaging.id"), nullable=True
    )
    quantity_dispensed: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity_scanned: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    requires_serial: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'not_required'")
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Reversal (a customer return of these units). `unreversible` is the case
    # that matters: units came back and no pack serial was named, so the
    # dispense event still stands and a human has to look.
    quantity_returned: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    reversal_status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'none'")
    )
    reversal_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
