"""ETA e-receipt outbox service (P2-M10, slice A of the legal-receipt wave).

`enqueue_for_invoice` runs INSIDE the sale transaction (no network, no commit) so
the sale never blocks; `enqueue_for_return` does the same inside the return
transaction. A worker (drain, triggered on demand / CLI / the scheduled task)
builds the document, signs + submits it through the ETA port/adapter (local
simulator by default), and records the returned UUID + QR. Submission is audited
(`ereceipt.submitted` on success; `ereceipt.failed` independently on failure).
 Two document types share this queue:
  * `receipt`     — a sale. One row per invoice.
  * `credit_note` — a return, against the ORIGINAL invoice, carrying that
                    receipt's ETA UUID when it has one. One row per return.

Payload shapes are versioned (`payload_version`): 1 is the original sale-only
document (description/quantity/price/tax, no item code), 2 adds the document
type and the per-line item code the authority's receipt schema needs. A queued
row keeps the version it was built with, so an old row is still readable.
"""

import datetime as dt
import json
import logging
import uuid
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.licensing import runtime as license_runtime
from pharmaos_api.models import (
    Branch,
    EReceiptQueue,
    Invoice,
    InvoiceItem,
    Medication,
    MedicationBarcode,
    MedicationPackaging,
    Return,
    ReturnItem,
    Settings,
    User,
)
from pharmaos_api.services import audit_service
from pharmaos_api.services.compliance import (
    ereceipt_reasons,
    eta_adapter,
    eta_canonical,
    fail_closed,
)

logger = logging.getLogger(__name__)

ETA_SYSTEM = "eta_ereceipt"
MAX_PAGE_SIZE = 100

#: The one status that means the authority accepted the document. `accepted` is a 202 - the
#: authority has it and has not judged it - so it is NOT this.
VALIDATED_STATUS = "validated"

#: A filter value, not a stored status: everything the authority has not accepted yet. The list
#: endpoint answers it as `status != validated` rather than as a list of bad states, so a status
#: added later can never default to looking accepted.
NOT_ACCEPTED_FILTER = "not_accepted"


def _record_reason(row: EReceiptQueue, code: str, **params: object) -> None:
    """Record why this row needs a human: the code, its facts, and the English rendering.

    ONE PLACE WRITES THE THREE COLUMNS. Fourteen call sites used to author their own sentence, in
    English, and the Arabic compliance screen printed it verbatim - measured on the 1440 frame of
    2026-12-27. A site now names what happened and the facts that vary, and the sentence in
    `last_error` is derived from the code by ereceipt_reasons.english: a new site cannot invent
    wording, and every row can be rendered in the language the screen is being read in. The closed
    set, and which codes carry the authority's own words, are in
    services/compliance/ereceipt_reasons.py.
    """
    reason = ereceipt_reasons.say(code, **params)
    row.last_error_code = reason.code
    row.last_error_params = reason.params
    row.last_error = ereceipt_reasons.english(reason)


def _clear_reason(row: EReceiptQueue) -> None:
    """The row no longer needs a human: clear the code and its facts with the sentence.

    Clearing one and leaving the others is the defect this exists to prevent - a row that says
    "validated" beside the reason it was once refused, or a code with no sentence to render.
    """
    row.last_error_code = None
    row.last_error_params = None
    row.last_error = None


def _reason_columns(code: str, **params: object) -> dict[str, object]:
    """The three column values, for a row built in one EReceiptQueue(...) call."""
    reason = ereceipt_reasons.say(code, **params)
    return {
        "last_error_code": reason.code,
        "last_error_params": reason.params,
        "last_error": ereceipt_reasons.english(reason),
    }


#: Payload shape this build writes. Bump when the document changes shape, and
#: keep the reader tolerant: a row carries the version it was built with.
PAYLOAD_SCHEMA_VERSION = 2

DOCUMENT_RECEIPT = "receipt"
DOCUMENT_CREDIT_NOTE = "credit_note"
DOCUMENT_TYPES = (DOCUMENT_RECEIPT, DOCUMENT_CREDIT_NOTE)

#: Code types the payload may name for a line. GS1 is the pack's GTIN (what the
#: authority wants); the barcode types are what the pack actually carries; the
#: internal code is the last resort when the catalog has neither, and it is
#: labelled as such so a reviewer can see which lines still need an EGS code.
CODE_GS1 = "GS1"
CODE_INTERNAL = "INTERNAL"

#: A row is finished when the authority has judged it, or when it was rejected at submission.
#: `accepted` is NOT terminal: it means submitted and answered 202, and the verdict is still to
#: come from Get Receipt Details. Treating it as the good terminal state was how a receipt could
#: be printed as compliant and be marked Invalid an hour later with nothing finding out.
_TERMINAL = ("validated", "invalid", "rejected")
# "held" is in the set so the drain sees the row and can promote it once its original is
# valid; the loop skips it while the condition still holds.
#: Rows the drain submits. `accepted` is deliberately absent: it has been submitted already and
#: is waiting on a verdict, so re-sending it would submit the same receipt twice.
#: `unconfirmed` IS retried, and safely: the uuid is deterministic, so the adapter asks the
#: authority whether the receipt exists before it sends, which turns a retry into a lookup.
#: `abandoned` is not retried: it is a retryable failure that ran out of attempts.
_NEEDS_WORK = (
    "pending",
    "building",
    "signed",
    "submitting",
    "submitted",
    "failed",
    "held",
    "unconfirmed",
)

#: How many times a retryable failure may be retried before the row is parked as `abandoned`.
#: Without a cap a throttled or misconfigured device resubmits the same document every drain
#: forever, and a queue that never empties looks like work in progress.
MAX_SUBMISSION_ATTEMPTS = 8


def _is_receipt_uuid(value: object) -> bool:
    """ETA's shape for a receipt uuid: a 64-character lowercase hexadecimal hash (rule 22).

    Checked rather than assumed wherever a uuid arrives from outside this module, because the
    failure it prevents - an unverifiable reference stored as though the product had computed it -
    is invisible until the authority refuses the document.
    """
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(char in "0123456789abcdef" for char in value)
    )


def _authentication_worked(row: EReceiptQueue) -> None:
    """Clear the credential-fault schedule: this attempt got past the token endpoint.

    Called on every outcome that means the device authenticated (accepted, rejected, retryable,
    unknown outcome). Without it a row that once hit a bad key would keep a stale fault count and
    jump straight to the longest backoff the next time the credential breaks.
    """
    row.config_fault_attempts = 0
    row.next_attempt_at = None


def _item_code(
    *,
    gtin: str | None,
    barcodes: list[tuple[str, str]],
    medication_id: uuid.UUID,
) -> tuple[str, str]:
    """The line's item code and the type we are naming it by.

    Precedence: the product's GTIN (a GS1 code, what the authority's schema
    expects) -> a barcode recorded for the pack (its own type) -> the internal
    id, explicitly labelled INTERNAL so nobody mistakes it for a registered code.
    """
    if gtin:
        return gtin, CODE_GS1
    for barcode, barcode_type in barcodes:
        if barcode:
            return barcode, (CODE_GS1 if barcode_type == "GS1_DATAMATRIX" else barcode_type)
    return str(medication_id), CODE_INTERNAL


async def _barcodes_for(
    session: AsyncSession, medication_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[tuple[str, str]]]:
    """Every recorded barcode per medication, primary first."""
    if not medication_ids:
        return {}
    rows = (
        await session.execute(
            select(
                MedicationBarcode.medication_id,
                MedicationBarcode.barcode,
                MedicationBarcode.barcode_type,
            )
            .where(
                MedicationBarcode.medication_id.in_(medication_ids),
                MedicationBarcode.is_deleted.is_(False),
            )
            .order_by(
                MedicationBarcode.is_primary.desc(),
                MedicationBarcode.created_at,
                MedicationBarcode.id,
            )
        )
    ).all()
    out: dict[uuid.UUID, list[tuple[str, str]]] = {}
    for medication_id, barcode, barcode_type in rows:
        out.setdefault(medication_id, []).append((str(barcode), str(barcode_type)))
    return out


def _vat_split(*, line_total: object, tax_rate: object) -> tuple[Decimal, Decimal]:
    """The net and the tax of one line, split so that net + tax is EXACTLY the retail price.

    ETA's line carries the amount before tax (`netSale`), the amount after it (`total`) and the tax
    itself (`taxableItems[].amount`), and `unitPrice` is net of tax: documents/receipt-v1-2 says
    unitPrice is the "cost per quantity of the product", netSale is the line "after applying
    discount" and total is the line "after adding all pricing items, taxes". The price this product
    stores on the invoice is what the customer paid, tax included, so the document has to split it.

    THE TAX IS THE REMAINDER, NOT A SECOND ROUNDING. Net is the retail price divided by one plus the
    rate and rounded to the piaster; the tax is then whatever is left. Rounding the tax separately
    from the rate gives a line that does not add up for some amounts - 99.99 at 14% is 87.71 net and
    12.28 tax, while 14% of 87.71 rounds to 12.28 only by luck and 50.00 at 14% needs 6.14 exactly -
    and a document whose own lines do not add up is a VAT declaration that does not add up. Deriving
    the remainder makes the identity hold for every amount instead of for the ones in the fixture.

    An exempt line (rate 0, which is most of a pharmacy's catalogue in Egypt) returns the retail
    price as net and a zero tax: the split must be a no-op there, not a rounding exercise.
    """
    total = Decimal(str(line_total))
    rate = Decimal(str(tax_rate or 0))
    if rate <= 0:
        return total, Decimal("0.00")
    net = (total / (Decimal(1) + rate / Decimal(100))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return net, total - net


def _net_unit_price(*, net_total: Decimal, quantity: object) -> Decimal:
    """The net price of one unit, to four decimals.

    ETA's schema gives `unitPrice` as a Decimal and its own examples carry five decimals, but the
    relationship between unitPrice, quantity and netSale is not stated: three units at a net of
    100.00 is 33.3333... per unit, and no finite decimal makes quantity x unitPrice land exactly on
    100.00. So the line's money fields are the truth (netSale and total are exact) and unitPrice is
    the per-unit figure at four decimals, which is what the printed price would show anyway.
    """
    count = Decimal(str(quantity))
    if count <= 0:
        return net_total
    return (net_total / count).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _line(
    *,
    item_code: tuple[str, str],
    description: str,
    unit: str,
    unit_level: int,
    quantity: object,
    unit_price: object,
    tax_rate: object,
    tax_amount: object,
    line_total: object,
) -> dict[str, object]:
    """One document line. Amounts stay strings: they are money, not floats.

    The net side is derived here rather than in the adapter, so the adapter's check that a line adds
    up stays a real check: it receives a net from this function and a retail total from the invoice
    and compares them, instead of computing one from the other and agreeing with itself.
    """
    code, code_type = item_code
    net_total, net_tax = _vat_split(line_total=line_total, tax_rate=tax_rate)
    return {
        "item_code": code,
        "code_type": code_type,
        "description": description,
        "unit": unit,
        "unit_level": unit_level,
        "quantity": str(quantity),
        "unit_price": str(unit_price),
        "unit_price_net": str(_net_unit_price(net_total=net_total, quantity=quantity)),
        "net_total": str(net_total),
        "tax_rate": str(tax_rate),
        # The tax on the document is the remainder of the split, so the line adds up by
        # construction. The invoice's own tax_amount is kept beside it under its own name, and the
        # two agree wherever the sale split the price the same way.
        "tax_amount": str(net_tax),
        "invoice_tax_amount": str(tax_amount),
        "line_total": str(line_total),
    }


async def _seller(session: AsyncSession, branch_id: uuid.UUID) -> dict[str, object]:
    """The seller block for this branch: the pharmacy's own registration data, from its settings.

    Read, never defaulted (see eta_adapter.seller_from_settings): a branch that has not filled in
    its branch code, activity code or split address gets a document refused by name at build time,
    which is a checklist item, not a receipt sent with a guessed address.
    """
    settings = (
        await session.execute(
            select(Settings).where(Settings.branch_id == branch_id, Settings.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    return eta_adapter.seller_from_settings(settings, device_serial=installation_device_id())


def installation_device_id() -> str | None:
    """The device in ETA's chain is the installation, not the till.

    The licence is already bound to the hardware fingerprint and ETA's own credential list
    carries a serial per device rather than per drawer, so the machine is what the authority
    means by a POS device. A till is a business concept - which drawer, which shift - and is
    optional in this product; the machine running the code is always known.
    """
    state = license_runtime.get_state()
    return state.hwid if state is not None else None


async def _next_chain_slot(session: AsyncSession, device_id: str) -> tuple[str, int]:
    """The previous receipt's uuid and this receipt's position in the device's chain.

    The device's newest row is locked so two sales on one installation cannot take the same
    slot; the unique index on (device_id, device_sequence) is the backstop that turns a race
    into an error instead of two receipts claiming one position. The first receipt a device
    ever issues has no row to lock, gets sequence 1 and an empty previousUUID - the only case
    in which ETA accepts an empty one.
    """
    last = (
        await session.execute(
            select(EReceiptQueue.device_sequence, EReceiptQueue.eta_uuid)
            .where(
                EReceiptQueue.device_id == device_id,
                # A row whose document could not be built has no chain position. It must not be
                # read as "the last document", or the next receipt would name an empty previous
                # uuid and break the chain for every receipt after it.
                EReceiptQueue.device_sequence.isnot(None),
            )
            .order_by(EReceiptQueue.device_sequence.desc())
            .limit(1)
            .with_for_update()
        )
    ).first()
    if last is None:
        return "", 1
    return (last.eta_uuid or ""), (last.device_sequence or 0) + 1


async def enqueue_for_invoice(
    session: AsyncSession, *, invoice: Invoice, einvoice_system: str | None
) -> None:
    """Outbox-enqueue an e-receipt for a completed sale — NO commit (atomic with
    the sale). Only when the branch's tax profile uses the ETA e-receipt system;
    otherwise a no-op. The UNIQUE(invoice_id) guard makes a re-enqueue harmless.

    The document is built and its uuid computed HERE, inside the sale transaction, because
    ETA makes header.uuid and header.previousUUID mandatory on the way in and the uuid is a
    hash of the receipt with its own uuid emptied: it cannot be computed at send time from a
    receipt whose chain has moved on. Building it once and storing it is also what makes the
    bytes hashed at issue and the bytes hashed at send the same bytes - the worker re-reads
    this payload rather than rebuilding it, and refuses to send if the two disagree.

    NOTHING HERE RAISES INTO THE SALE. The money is taken and the medicine has left the shelf by
    the time this runs, so a tax-document problem is recorded on the row - status failed, the
    reason in last_error, no chain position taken - and the drain builds the document again once
    the cause is fixed. A builder that raises is a builder that can stop a sale.
    """
    if einvoice_system != ETA_SYSTEM:
        return
    from pharmaos_api.services import config_service

    branch_settings = await config_service.get_settings(session, invoice.branch_id)
    branch = await session.get(Branch, invoice.branch_id)
    if branch_settings is None or not branch_settings.eta_enrolled:
        return
    # The issue timestamp is the invoice's own created_at, which the database fills on insert.
    # Without this the payload would carry a null dateTimeIssued and the hash would be over a
    # document that never says when it was issued.
    await session.flush()
    await session.refresh(invoice, ["created_at"])
    row = EReceiptQueue(
        branch_id=invoice.branch_id,
        invoice_id=invoice.id,
        document_type=DOCUMENT_RECEIPT,
        payload_version=PAYLOAD_SCHEMA_VERSION,
        status="pending",
        created_by=invoice.created_by,
    )
    # Enrolment is a precondition of ISSUING, not of selling. A branch that is enrolled but whose
    # provisioning or seller block is incomplete gets a failed row with the reason on it: patch 10's
    # rule is that nothing in this function raises into the sale, and these checks would otherwise
    # raise ApiError at the till. The sale stands; the document waits for the fix.
    try:
        # The QR is NOT part of issuance: it is rendered from the accepted document at print time
        # (receipt_service.select_receipt_qr), so making the submission depend on a print
        # preference inverts the dependency. It did: with the QR switched off the document was
        # never built, nothing was filed, and the paper said "not sent" for a reason that had
        # nothing to do with the authority. The enrollment save still requires a QR
        # (upsert_settings -> require_eta_enrollment_fields with require_qr left on): that is a
        # configuration mistake to refuse at the form, not a receipt to refuse at the till.
        config_service.require_eta_enrollment_fields(
            tax_registration_no=branch_settings.tax_registration_no,
            show_qr_code=branch_settings.show_qr_code,
            require_qr=False,
        )
        if branch is None:
            raise eta_adapter.EtaAdapterError("branch missing for enrolled ETA receipt")
        config_service.require_eta_submission_available(
            branch_settings, country_code=branch.country_code, branch_name=branch.name
        )
    except Exception as exc:  # noqa: BLE001 - the sale is already paid for
        logger.warning("the branch is enrolled but cannot issue for invoice %s", invoice.id)
        row.status = "failed"
        _record_reason(row, "branch_cannot_issue", detail=f"{type(exc).__name__}: {exc}")
        session.add(row)
        return
    try:
        payload = await build_payload(session, invoice)
    except Exception as exc:  # noqa: BLE001 - see below: the sale is already paid for
        # Not even the payload could be read back from the sale. The medicine has gone out and the
        # customer holds the paper, so the row is queued with the reason on it and nothing is
        # raised at the till; whoever looks at the queue sees exactly what stopped it.
        logger.exception("the e-receipt payload could not be built for invoice %s", invoice.id)
        row.status = "failed"
        _record_reason(row, "payload_build_failed", detail=f"{type(exc).__name__}: {exc}")
        session.add(row)
        return
    row.payload = payload
    device_id = installation_device_id()
    if not device_id:
        # A receipt with no device has no chain and ETA will not take one - but the sale is done
        # and the customer holds the paper, so this is recorded on the row, not raised at the till.
        row.status = "failed"
        _record_reason(row, "no_device")
        session.add(row)
        return
    previous_uuid, sequence = await _next_chain_slot(session, device_id)
    # Never raises: a document that cannot be built is a receipt marked unsubmittable, with the
    # reason on the row, and the drain builds it again once the cause is fixed.
    document, reason = eta_adapter.build_or_reason(payload, uuid="", previous_uuid=previous_uuid)
    row.device_id = device_id
    if document is None:
        # No chain position yet: a slot is taken when the document exists, so a row that waited
        # cannot make every later receipt name a previous uuid that was never submitted.
        row.status = "failed"
        _record_reason(row, "document_unbuildable", detail=reason)
        session.add(row)
        return
    row.previous_uuid = previous_uuid
    row.device_sequence = sequence
    row.eta_uuid = eta_canonical.receipt_uuid(document)
    # JSON text, not the jsonb payload: the canonical form concatenates in the document's own
    # property order, and jsonb reorders keys, so a rebuild from jsonb hashes to a different
    # string. The worker submits these bytes rather than reconstructing them.
    row.document_json = eta_canonical.dumps_document(document)
    session.add(row)


async def original_is_valid(session: AsyncSession, invoice_id: uuid.UUID) -> bool:
    """Whether the receipt for this invoice has been judged VALID by the authority.

    `validated_at` is the only evidence of validity. `accepted` means submitted and answered 202,
    which is accepted-for-processing: a receipt can be accepted and later invalidated, so a
    return that references it would point at something the authority does not consider a receipt.
    """
    row = (
        await session.execute(
            select(EReceiptQueue.validated_at).where(
                EReceiptQueue.invoice_id == invoice_id,
                EReceiptQueue.document_type == DOCUMENT_RECEIPT,
                EReceiptQueue.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    return row is not None


async def _prepare_credit_note_document(
    session: AsyncSession, *, row: EReceiptQueue, credit_note: Return
) -> None:
    """Build the credit note's own document and uuid, once its reference is known.

    A return receipt is a document in its own right: its uuid is the hash of ITS canonical form,
    not the original's uuid reused, and it takes the next position in the same device chain. It
    cannot be computed while the note is held, because the reference it carries is part of the
    bytes, so it is computed here - at promotion - while the chain slot stays the one it was
    given when the goods came back.
    """
    payload = await build_credit_note_payload(session, row=row, credit_note=credit_note)
    document, reason = eta_adapter.build_or_reason(
        payload, uuid="", previous_uuid=row.previous_uuid or ""
    )
    row.payload = payload
    if document is None:
        # Held for a reason a person can act on, rather than an exception out of the drain.
        row.status = "failed"
        _record_reason(row, "document_unbuildable", detail=reason)
        return
    row.document_json = eta_canonical.dumps_document(document)
    row.eta_uuid = eta_canonical.receipt_uuid(document)


async def enqueue_for_return(
    session: AsyncSession,
    *,
    credit_note: Return,
    einvoice_system: str | None,
    original_eta_uuid: str | None,
    branch_einvoice_system: str | None = None,
) -> None:
    """Outbox-enqueue a CREDIT NOTE for a return — NO commit (atomic with the
    return), same rules as the sale: a local insert, never a network call.

    The row repeats the original invoice id (the credit is against that sale) and
    is keyed by `return_id`, so a second partial return gets its own document.
    `original_eta_uuid` is the original receipt's ETA UUID when it has been
    accepted, and None when it has not: the payload then says so instead of inventing a reference.
    """
    # THREE ARMS, AND THE MIDDLE ONE IS THE DEFECT THIS CLOSES (20261229000700). This used to be
    # `if einvoice_system != ETA_SYSTEM: return` with that value read from the branch's profile at
    # RETURN time: a profile changed between the sale and the return skipped the credit note with no
    # row, no reason and no log, and a returned sale stayed valid at the authority with nothing
    # behind it.
    #
    #   * the sale says ETA - file the note, whatever today's profile says.
    #   * the sale says another system - it was not an ETA document; nothing to file.
    #   * the sale says NOTHING (written before the column) - UNKNOWN, not "not ETA". If the branch
    #     is on ETA now the receipt was probably issued under it, so the safe action is to file; if
    #     it is not, nothing can be filed and the row says so instead of leaving an audit a gap.
    if einvoice_system is not None and einvoice_system != ETA_SYSTEM:
        return
    if einvoice_system is None and branch_einvoice_system != ETA_SYSTEM:
        session.add(
            EReceiptQueue(
                branch_id=credit_note.branch_id,
                invoice_id=credit_note.original_invoice_id,
                document_type=DOCUMENT_CREDIT_NOTE,
                return_id=credit_note.id,
                payload_version=PAYLOAD_SCHEMA_VERSION,
                status="failed",
                **_reason_columns(
                    "sale_tax_system_unknown", system=branch_einvoice_system or "none"
                ),
                created_by=credit_note.created_by,
            )
        )
        return
    # A return may be taken minutes after a sale, long before the authority has judged the
    # receipt. The goods go back - that is the pharmacy's obligation - but the credit note is
    # held rather than built against a receipt that may still turn out invalid: a reference to
    # an unvalidated receipt can silently become wrong, and a note that points at something ETA
    # never accepted is worse than one that waits, because it looks like it worked.
    valid = await original_is_valid(session, credit_note.original_invoice_id)
    # The chain slot is taken NOW, while the goods are going back, not when the note is finally
    # submitted: the chain is a chain of issuance, and a return held for a day must keep the
    # position it was given. Nothing in the specification requires transmission in chain order.
    device_id = installation_device_id()
    if not device_id:
        # Same rule as the sale: the return is done and the goods are back on the shelf, so an
        # unchained credit note is recorded on the row rather than raised at the counter.
        session.add(
            EReceiptQueue(
                branch_id=credit_note.branch_id,
                invoice_id=credit_note.original_invoice_id,
                document_type=DOCUMENT_CREDIT_NOTE,
                return_id=credit_note.id,
                original_eta_uuid=original_eta_uuid if valid else None,
                payload_version=PAYLOAD_SCHEMA_VERSION,
                status="failed",
                **_reason_columns("no_device_credit_note"),
                created_by=credit_note.created_by,
            )
        )
        return
    previous_uuid, sequence = await _next_chain_slot(session, device_id)
    session.add(
        EReceiptQueue(
            branch_id=credit_note.branch_id,
            invoice_id=credit_note.original_invoice_id,
            document_type=DOCUMENT_CREDIT_NOTE,
            return_id=credit_note.id,
            device_id=device_id,
            device_sequence=sequence,
            previous_uuid=previous_uuid,
            original_eta_uuid=original_eta_uuid if valid else None,
            payload_version=PAYLOAD_SCHEMA_VERSION,
            status="pending" if valid else "held",
            held_reason=(
                None
                if valid
                else (
                    "the receipt this return refers to has not been judged valid by the authority "
                    "yet "
                    "(accepted is not valid); the credit note is held and submits once it is"
                )
            ),
            created_by=credit_note.created_by,
        )
    )
    if valid:
        # The reference is already known, so the document and its uuid are computed now rather
        # than at promotion - the same code path, called at the moment it can be.
        await session.flush()
        row = (
            await session.execute(
                select(EReceiptQueue).where(EReceiptQueue.return_id == credit_note.id)
            )
        ).scalar_one()
        await _prepare_credit_note_document(session, row=row, credit_note=credit_note)


async def build_payload(session: AsyncSession, invoice: Invoice) -> dict[str, object]:
    """The ETA-style receipt document (payload version 2) from the persisted sale."""
    rows = (
        await session.execute(
            select(InvoiceItem, Medication, MedicationPackaging)
            .join(Medication, Medication.id == InvoiceItem.medication_id)
            .join(MedicationPackaging, MedicationPackaging.id == InvoiceItem.packaging_id)
            .where(InvoiceItem.invoice_id == invoice.id, InvoiceItem.is_deleted.is_(False))
            .order_by(InvoiceItem.line_no, InvoiceItem.created_at, InvoiceItem.id)
        )
    ).all()
    barcodes = await _barcodes_for(session, [item.medication_id for item, _, _ in rows])
    return {
        "schema_version": PAYLOAD_SCHEMA_VERSION,
        "document_type": DOCUMENT_RECEIPT,
        "invoice_id": str(invoice.id),
        "invoice_number": invoice.invoice_number,
        "issued_at": invoice.created_at.isoformat(),
        "currency_code": invoice.currency_code,
        "seller": await _seller(session, invoice.branch_id),
        "totals": {
            "net": str(invoice.subtotal),
            "tax": str(invoice.tax_amount),
            "discount": str(invoice.discount_amount),
            "total": str(invoice.total),
        },
        "lines": [
            _line(
                item_code=_item_code(
                    gtin=med.gtin,
                    barcodes=barcodes.get(item.medication_id, []),
                    medication_id=item.medication_id,
                ),
                description=med.trade_name_ar or med.trade_name,
                unit=packaging.name_ar,
                unit_level=int(packaging.level),
                quantity=item.quantity,
                unit_price=item.unit_price,
                tax_rate=item.tax_rate,
                tax_amount=item.tax_amount,
                line_total=item.line_total,
            )
            for item, med, packaging in rows
        ],
    }


async def build_credit_note_payload(
    session: AsyncSession, *, row: EReceiptQueue, credit_note: Return
) -> dict[str, object]:
    """The credit-note document for a return, referencing the original receipt."""
    original = (
        await session.execute(select(Invoice).where(Invoice.id == credit_note.original_invoice_id))
    ).scalar_one()
    rows = (
        await session.execute(
            select(ReturnItem, Medication, MedicationPackaging)
            .join(Medication, Medication.id == ReturnItem.medication_id)
            .join(MedicationPackaging, MedicationPackaging.id == ReturnItem.packaging_id)
            .where(ReturnItem.return_id == credit_note.id, ReturnItem.is_deleted.is_(False))
            .order_by(ReturnItem.line_no, ReturnItem.created_at, ReturnItem.id)
        )
    ).all()
    barcodes = await _barcodes_for(session, [item.medication_id for item, _, _ in rows])
    return {
        "schema_version": PAYLOAD_SCHEMA_VERSION,
        "document_type": DOCUMENT_CREDIT_NOTE,
        "credit_note_id": str(credit_note.id),
        "credit_note_number": credit_note.return_number,
        "issued_at": credit_note.created_at.isoformat(),
        "currency_code": credit_note.currency_code,
        "seller": await _seller(session, credit_note.branch_id),
        "original": {
            "invoice_id": str(original.id),
            "invoice_number": original.invoice_number,
            # None when the original sale was never accepted by the authority:
            # the credit note states the truth rather than a fake reference.
            "eta_uuid": row.original_eta_uuid,
        },
        "totals": {
            "net": str(credit_note.subtotal),
            "tax": str(credit_note.tax_amount),
            "total": str(credit_note.total),
        },
        "lines": [
            _line(
                item_code=_item_code(
                    gtin=med.gtin,
                    barcodes=barcodes.get(item.medication_id, []),
                    medication_id=item.medication_id,
                ),
                # The name the SALE rang it up under (20261229000500). A held note is built
                # at promotion, so the catalogue at build time is not the catalogue the
                # customer bought from; reading it here would rename the goods on the note
                # and change the eta_uuid, which is a hash of these bytes.
                description=item.sold_name or med.trade_name_ar or med.trade_name,
                unit=packaging.name_ar,
                unit_level=int(packaging.level),
                quantity=item.quantity,
                unit_price=item.unit_price,
                tax_rate=item.tax_rate,
                tax_amount=item.tax_amount,
                line_total=item.line_total,
            )
            for item, med, packaging in rows
        ],
    }


async def _ensure_chain_position(session: AsyncSession, row: EReceiptQueue) -> None:
    """Give a row the installation's device and the next free place, when it has neither.

    WHY THIS EXISTS (patch 21). The guard below tells the reader that a row without a device "keeps
    its place in the queue and is retried". That was only true for rows that reached the rebuild
    branch in process_one, which assigns both; a row that arrived on any other path was refused
    with a promise nothing on that path implemented, so a pharmacy could fix its seller block and
    watch the row refuse for ever with the same sentence.

    It cannot be true for every row, and the difference matters: a row that already carries a
    document has its previousUUID inside the bytes that were hashed, so moving it to a new place
    would submit a document built for a different place in the chain. That one's repair is a
    re-issue, not a retry, and the guard says so now instead of promising a retry.

    A row with a payload and no document is the case this fixes: it takes its place at the moment
    the document exists, which is the same rule the rebuild branch already follows.
    """
    if row.device_id and row.device_sequence is not None:
        return
    if row.document_json or row.eta_uuid:
        # Hashed bytes already carry their place. Not ours to move.
        return
    device_id = row.device_id or installation_device_id()
    if not device_id:
        # No installation identity: the guard's message is accurate, and activation is the fix.
        return
    previous_uuid, sequence = await _next_chain_slot(session, device_id)
    row.device_id = device_id
    row.device_sequence = sequence
    row.previous_uuid = previous_uuid


async def assert_chain_link(session: AsyncSession, row: EReceiptQueue) -> None:
    """The previousUUID we send must be the last document this device issued.

    The authority's only documented check on previousUUID is a format rule, so a chain broken by
    our own bug would be accepted and only surface later, if at all. This is our check: the row
    at sequence - 1 on the same device must be the one whose uuid we named, and an empty
    previousUUID is allowed only for the device's first document.
    """
    if not row.device_id or row.device_sequence is None:
        # A null position is a real state, not a bug: a row whose document could not be built at
        # issue takes its position when the document exists, and _ensure_chain_position gives it
        # one on the way here. So reaching this point means one of two different things, and the
        # message must not blur them (patch 21): either there is no installation identity yet, in
        # which case a retry after activation really does fix it, or the row already carries a
        # hashed document, in which case no retry can ever give it a place and only a re-issue can.
        missing = "device" if not row.device_id else "chain position"
        if row.document_json or row.eta_uuid:
            raise eta_adapter.EtaAdapterError(
                f"this document has no {missing} but already carries a document, whose "
                f"previousUUID "
                "is inside the bytes that were hashed: it cannot be given a place in the chain "
                "now, "
                "and retrying will refuse it for ever. Nothing was sent; this one needs a re-issue."
            )
        raise eta_adapter.EtaAdapterError(
            f"this document has no {missing}: a receipt without one cannot be verified against the "
            "last document issued, and the authority will not check for us. It keeps its place in "
            "the queue and is retried once this device has an identity; nothing was sent."
        )
    if row.device_sequence == 1:
        if row.previous_uuid:
            raise eta_adapter.EtaAdapterError(
                f"the first document on device {row.device_id} must have an empty previousUUID, "
                f"but names {row.previous_uuid}"
            )
        return
    previous = (
        await session.execute(
            select(EReceiptQueue.eta_uuid, EReceiptQueue.document_type).where(
                EReceiptQueue.device_id == row.device_id,
                EReceiptQueue.device_sequence == row.device_sequence - 1,
            )
        )
    ).first()
    if previous is None:
        raise eta_adapter.EtaAdapterError(
            f"device {row.device_id} has no document at sequence {row.device_sequence - 1}: the "
            "chain has a hole where this document's predecessor should be"
        )
    if (previous.eta_uuid or "") != (row.previous_uuid or ""):
        raise eta_adapter.EtaAdapterError(
            f"the previousUUID does not match the last document issued on device {row.device_id}: "
            f"named {row.previous_uuid!r}, the document at sequence {row.device_sequence - 1} is "
            f"{previous.eta_uuid!r}. Sending it would break the chain silently."
        )


async def process_one(
    session: AsyncSession, *, row: EReceiptQueue, actor: User | None = None
) -> EReceiptQueue:
    """Build → sign → submit ONE queued document via the adapter; commits the
    row. Terminal rows are left untouched. Failure marks the row 'failed' with
    the error and audits independently (so the failure persists)."""
    if row.status in _TERMINAL:
        return row
    invoice = (
        await session.execute(select(Invoice).where(Invoice.id == row.invoice_id))
    ).scalar_one()
    adapter = eta_adapter.get_adapter()
    # Fail-closed (installer decision 8): production + simulator raises BEFORE
    # the row is touched — a scheduled drain can never mark simulated rows as
    # accepted. drain() catches this per row and leaves it pending.
    fail_closed.ensure_allowed(simulator=adapter.is_simulator)
    row.submission_attempts = row.submission_attempts + 1
    try:
        document = None
        if row.document_json and row.eta_uuid:
            # The document as it was hashed at issue, re-read in its own property order. This
            # applies to both document types: a credit note has its own uuid and its own place in
            # the chain, computed when its reference became known.
            document = eta_canonical.load_json(row.document_json)
            document.setdefault("header", {})["uuid"] = row.eta_uuid
            recomputed = eta_canonical.receipt_uuid(document)
            if recomputed != row.eta_uuid:
                raise eta_adapter.EtaAdapterError(
                    "the stored document no longer hashes to its own uuid: "
                    f"stored {row.eta_uuid}, recomputed {recomputed}. Sending it would submit a "
                    "document the authority rejects as tampered, so it is refused here instead."
                )
            payload = document
        elif row.document_type == DOCUMENT_CREDIT_NOTE:
            credit_note = (
                await session.execute(select(Return).where(Return.id == row.return_id))
            ).scalar_one()
            payload = await build_credit_note_payload(session, row=row, credit_note=credit_note)
        elif row.payload is not None and not row.eta_uuid:
            # The document could not be built when the sale was made (a code ETA cannot name, an
            # incomplete seller block, an unactivated device). Build it now from the same payload
            # and take the chain position at the moment the document exists: the chain is a chain
            # of submitted documents, and a row that waited must not claim a slot that later
            # receipts already used.
            device_id = row.device_id or installation_device_id()
            if not device_id:
                # Mark the row and carry on. Raising here would abort the whole drain run, so every
                # receipt behind this one would wait for a device that is not there - the same
                # fault, one layer out, and harder to see. This is a drain, not a request: one
                # row's problem must not become every row's.
                row.status = "failed"
                _record_reason(row, "no_device_drain")
                await session.flush()
                await audit_service.record_independent(
                    AuditAction.ERECEIPT_FAILED,
                    actor=actor,
                    branch_id=row.branch_id,
                    entity_type="ereceipt_queue",
                    entity_id=row.id,
                    metadata={
                        "invoice_id": str(row.invoice_id),
                        "document_type": row.document_type,
                        "outcome": "no_device",
                        "error": row.last_error,
                    },
                )
                await session.refresh(row)
                return row
            previous_uuid, sequence = await _next_chain_slot(session, device_id)
            row.device_id = device_id
            row.previous_uuid = previous_uuid
            row.device_sequence = sequence
            # The seller block is CONFIGURATION, not part of the sale, and it is the usual reason a
            # row got here: the branch had not filled its registration data in. Re-reading it now
            # is what makes the row heal once it is filled in - rebuilding from the frozen payload
            # would reproduce the very block that failed.
            payload = dict(row.payload)
            payload["seller"] = await _seller(session, row.branch_id)
            document = eta_adapter.build_receipt(payload, uuid="", previous_uuid=previous_uuid)
            row.payload = payload
            row.eta_uuid = eta_canonical.receipt_uuid(document)
            # The uuid goes INTO the document before it is stored or sent. Leaving the field empty
            # is what let the simulator invent one for this row: it echoes the document's uuid when
            # there is one and invents a uuid5 when there is not, and the drain then refused the
            # answer as "a different uuid than the one issued".
            document = eta_canonical.with_uuid(document)
            row.document_json = eta_canonical.dumps_document(document)
        elif row.payload is not None and row.eta_uuid:
            payload = row.payload
            document = eta_adapter.build_receipt(
                payload, uuid=row.eta_uuid, previous_uuid=row.previous_uuid or ""
            )
            recomputed = eta_canonical.receipt_uuid(document)
            if recomputed != row.eta_uuid:
                raise eta_adapter.EtaAdapterError(
                    "the receipt's uuid no longer matches its own content: "
                    f"stored {row.eta_uuid}, recomputed {recomputed}."
                )
        else:
            payload = await build_payload(session, invoice)
        # Inside the try, and AFTER the branch above: a row that could not be built at issue has no
        # chain position until this call gives it one, so asserting first would fail every such row
        # for the one reason it was about to fix. A broken chain still marks the row failed with
        # the reason beside it rather than escaping the drain.
        await _ensure_chain_position(session, row)
        if document is None:
            # A row can arrive here with a payload and no document: an older row queued before the
            # document was stored, a sale whose document could not be built, or a credit note built
            # at send time. The uuid IS the hash of the document, so it cannot exist before the
            # document does. Handing the bare payload to the adapter is how this product came to
            # store a uuid it never computed: the simulator invented a uuid5 for it (36 characters,
            # SHA-1) and the real adapter refuses to sign a payload at all, so the row never filed
            # while looking filed. Build it here, from the payload and the chain position the row
            # just took, exactly as the rebuild branch above does.
            document = eta_adapter.build_receipt(
                eta_canonical.load_json(eta_canonical.dumps_document(payload)),
                uuid="",
                previous_uuid=row.previous_uuid or "",
            )
            row.eta_uuid = eta_canonical.receipt_uuid(document)
            document = eta_canonical.with_uuid(document)
            row.document_json = eta_canonical.dumps_document(document)
            if row.payload is None:
                row.payload = payload
        await assert_chain_link(session, row)
        # Send the document when we have one: it is the bytes whose hash is the uuid, and a
        # rebuild is exactly what the storage format makes unsafe.
        if document is not None:
            # Sign the STORED form, not the in-memory build. build_receipt carries an exchangeRate
            # Decimal, which the simulator's json.dumps cannot serialise - so a document built and
            # signed in one process raised TypeError, and the row failed for a reason that had
            # nothing to do with the authority. Normalising here fixes it for every branch above,
            # instead of each branch remembering to round-trip.
            document = eta_canonical.load_json(eta_canonical.dumps_document(document))
        outgoing = document if document is not None else payload
        signed = adapter.sign(outgoing)
        result = adapter.submit(signed_payload=signed, payload=outgoing)
        if row.eta_uuid and result.eta_uuid != row.eta_uuid:
            raise eta_adapter.EtaAdapterError(
                f"the authority answered with a different uuid than the one issued "
                f"({result.eta_uuid} != {row.eta_uuid})"
            )
        # The stored payload stays the payload: the document is a different shape (header,
        # seller, invoice) and overwriting the readable payload with it would change what the
        # screens read for a row that has already been sent.
        if row.payload is None:
            row.payload = payload
        row.signed_payload = signed
        if row.eta_uuid is None:
            # The uuid is the hash of the document this product built, and an adapter may not name
            # it. The real adapter refuses to sign a payload at all, but a permissive double can
            # invent a number, and storing one would put an unverifiable reference in the queue.
            if not _is_receipt_uuid(result.eta_uuid):
                raise eta_adapter.EtaAdapterError(
                    "the adapter answered with a uuid this product did not compute "
                    f"({result.eta_uuid!r}); a receipt uuid is the SHA-256 of the document, 64 "
                    "lowercase hexadecimal characters"
                )
            row.eta_uuid = result.eta_uuid
        row.qr_data = result.qr_data
        row.submitted_at = dt.datetime.now(dt.UTC)
        row.status = "accepted" if result.accepted else "rejected"
        if result.accepted:
            row.accepted_at = dt.datetime.now(dt.UTC)
        _authentication_worked(row)
        _clear_reason(row)
        await audit_service.record(
            session,
            AuditAction.ERECEIPT_SUBMITTED,
            actor=actor,
            branch_id=row.branch_id,
            entity_type="ereceipt_queue",
            entity_id=row.id,
            metadata={
                "invoice_id": str(row.invoice_id),
                "document_type": row.document_type,
                "return_id": str(row.return_id) if row.return_id else None,
                "payload_version": row.payload_version,
                "eta_uuid": row.eta_uuid,
                "status": row.status,
                "simulated": adapter.is_simulator,
            },
        )
        await session.flush()
        await session.refresh(row)
        return row
    except eta_adapter.EtaUnknownOutcomeError as exc:
        # Its own state, not a failure: the document may be at the authority already. The next
        # drain retries it, and the adapter looks the receipt up by its deterministic uuid
        # before sending, so the retry resolves the question instead of duplicating a document.
        # Bounded like every other retry: unconfirmed is retried because a deterministic uuid
        # makes the retry a lookup, but a device that can never confirm (the authority answering
        # 202 without listing the receipt, again and again) must still stop. Without this it is
        # the one state with no terminal condition, which is a quieter kind of forever.
        _authentication_worked(row)
        exhausted = row.submission_attempts >= MAX_SUBMISSION_ATTEMPTS
        row.status = "abandoned" if exhausted else "unconfirmed"
        if exhausted:
            _record_reason(
                row,
                "unconfirmed_exhausted",
                detail=str(exc),
                attempts=row.submission_attempts,
            )
        else:
            _record_reason(row, "unconfirmed", detail=str(exc))
        await session.flush()
        await audit_service.record_independent(
            AuditAction.ERECEIPT_FAILED,
            actor=actor,
            branch_id=row.branch_id,
            entity_type="ereceipt_queue",
            entity_id=row.id,
            metadata={
                "invoice_id": str(row.invoice_id),
                "document_type": row.document_type,
                "outcome": "unknown",
                "error": str(exc),
            },
        )
        await session.refresh(row)
        return row
    except eta_adapter.EtaRejectedError as exc:
        # Permanent: the authority read the document and refused it. Retrying the same bytes
        # cannot succeed, so the row parks where a human can find it and says why.
        _authentication_worked(row)
        row.status = "rejected"
        _record_reason(row, "authority_refused", authority_message=str(exc))
        await session.flush()
        await audit_service.record_independent(
            AuditAction.ERECEIPT_FAILED,
            actor=actor,
            branch_id=row.branch_id,
            entity_type="ereceipt_queue",
            entity_id=row.id,
            metadata={
                "invoice_id": str(row.invoice_id),
                "document_type": row.document_type,
                "outcome": "rejected",
                "error": str(exc),
            },
        )
        await session.refresh(row)
        return row
    except eta_adapter.EtaRetryableError as exc:
        # Worth another attempt, but not an unlimited number of them.
        _authentication_worked(row)
        exhausted = row.submission_attempts >= MAX_SUBMISSION_ATTEMPTS
        row.status = "abandoned" if exhausted else "failed"
        if exhausted:
            _record_reason(
                row,
                "retryable_exhausted",
                detail=str(exc),
                attempts=row.submission_attempts,
            )
        else:
            _record_reason(row, "adapter_error", detail=str(exc))
        await session.flush()
        await audit_service.record_independent(
            AuditAction.ERECEIPT_FAILED,
            actor=actor,
            branch_id=row.branch_id,
            entity_type="ereceipt_queue",
            entity_id=row.id,
            metadata={
                "invoice_id": str(row.invoice_id),
                "document_type": row.document_type,
                "outcome": "abandoned" if exhausted else "retryable",
                "attempts": row.submission_attempts,
                "error": str(exc),
            },
        )
        await session.refresh(row)
        return row
    except eta_adapter.EtaAdapterError as exc:
        # Imported here rather than at module level: the service depends on the PORT, and this one
        # subclass is the transport's way of saying "the device could not authenticate at all".
        from pharmaos_api.services.compliance.eta_http_adapter import EtaConfigError

        if isinstance(exc, EtaConfigError):
            # Retrying is right - a human fixes the key and the queue heals itself - but not at
            # drain cadence: a machine sending bad credentials to a government endpoint every 15
            # minutes gets the account or the IP flagged, and that looks like an outage rather than
            # the mistake it is. So the row waits, visibly, on a schedule that grows to an hour.
            row.config_fault_attempts = (row.config_fault_attempts or 0) + 1
            delay = eta_adapter.config_fault_backoff_seconds(row.config_fault_attempts)
            row.next_attempt_at = dt.datetime.now(dt.UTC) + dt.timedelta(seconds=delay)
            row.status = "failed"
            _record_reason(row, "config_fault", detail=str(exc), delay_seconds=delay)
            await session.flush()
            await audit_service.record_independent(
                AuditAction.ERECEIPT_FAILED,
                actor=actor,
                branch_id=row.branch_id,
                entity_type="ereceipt_queue",
                entity_id=row.id,
                metadata={
                    "invoice_id": str(row.invoice_id),
                    "document_type": row.document_type,
                    "outcome": "config_fault",
                    "config_fault_attempts": row.config_fault_attempts,
                    "next_attempt_at": row.next_attempt_at.isoformat(),
                    "error": str(exc),
                },
            )
            await session.refresh(row)
            return row
        row.status = "failed"
        _record_reason(row, "adapter_error", detail=str(exc))
        await session.flush()
        await audit_service.record_independent(
            AuditAction.ERECEIPT_FAILED,
            actor=actor,
            branch_id=row.branch_id,
            entity_type="ereceipt_queue",
            entity_id=row.id,
            metadata={
                "invoice_id": str(row.invoice_id),
                "document_type": row.document_type,
                "error": str(exc),
            },
        )
        await session.refresh(row)
        return row


async def reissue(
    session: AsyncSession,
    *,
    row: EReceiptQueue,
    actor: User | None = None,
    reason: str | None = None,
) -> EReceiptQueue:
    """Re-issue a receipt the authority marked Invalid: a NEW uuid, naming the document it replaces.

    This is the documented repair for an Invalid receipt and it is not the same as fixing a
    rejected one: a rejection at submission is answered by correcting the payload, while an
    Invalid verdict means the document was accepted and then judged wrong, so it is replaced by a
    new document with a new uuid and `referenceOldUUID` naming the rejected one.

    The re-issue is a new document, so it takes a NEW position in the device chain - the chain is
    issuance order - and the old row is left exactly as it is: it is the evidence of what the
    authority rejected, and a repair that overwrote it would erase the reason.
    """
    if row.status != "invalid":
        raise eta_adapter.EtaAdapterError(
            f"only an Invalid receipt is re-issued; this one is {row.status!r}. A receipt rejected "
            "at submission is repaired by correcting its payload, which is a different repair."
        )
    if not row.eta_uuid:
        raise eta_adapter.EtaAdapterError("an Invalid receipt with no uuid cannot be referenced")
    if row.payload is None:
        raise eta_adapter.EtaAdapterError("the receipt has no stored payload to re-issue from")
    device_id = row.device_id or installation_device_id()
    if not device_id:
        raise eta_adapter.EtaAdapterError(
            "no installation identity: a re-issue takes a new position in the device chain"
        )
    previous_uuid, sequence = await _next_chain_slot(session, device_id)
    document = eta_adapter.build_receipt(
        row.payload,
        uuid="",
        previous_uuid=previous_uuid,
        reference_old_uuid=row.eta_uuid,
    )
    reissued = EReceiptQueue(
        branch_id=row.branch_id,
        invoice_id=row.invoice_id,
        document_type=DOCUMENT_RECEIPT,
        payload_version=row.payload_version,
        status="pending",
        payload=row.payload,
        document_json=eta_canonical.dumps_document(document),
        eta_uuid=eta_canonical.receipt_uuid(document),
        device_id=device_id,
        device_sequence=sequence,
        previous_uuid=previous_uuid,
        reference_old_uuid=row.eta_uuid,
        created_by=row.created_by,
    )
    session.add(reissued)
    await session.flush()
    await audit_service.record(
        session,
        AuditAction.ERECEIPT_SUBMITTED,
        actor=actor,
        branch_id=row.branch_id,
        entity_type="ereceipt_queue",
        entity_id=reissued.id,
        metadata={
            "invoice_id": str(row.invoice_id),
            "document_type": DOCUMENT_RECEIPT,
            "reissued_from": row.eta_uuid,
            "eta_uuid": reissued.eta_uuid,
            "device_sequence": sequence,
            # Why the person re-issued it, in their words. An audit that names the actor and
            # the instant but not the reason records that something happened, not why anyone
            # decided it should.
            "reason": reason or "",
        },
    )
    await session.flush()
    await session.refresh(reissued)
    return reissued


def _payload_fingerprint(payload: dict[str, object]) -> str:
    """A document payload's CONTENT, independent of key order and of where it has been stored.

    `dumps_document` is the storage form and it keeps the document's own property order, which is
    right for a hash and wrong for a comparison: the payload comes back from jsonb with its keys
    reordered, so two identical documents serialise differently and a comparison of the stored
    text would say "changed" about a payload nobody touched. The values are the same either way -
    amounts are stored as the text they were built with - so re-reading both sides and sorting the
    keys compares what the document SAYS.
    """
    return json.dumps(
        json.loads(eta_canonical.dumps_document(payload)), sort_keys=True, ensure_ascii=False
    )


async def repair_rejected(
    session: AsyncSession,
    *,
    row: EReceiptQueue,
    actor: User | None = None,
    reason: str | None = None,
) -> EReceiptQueue:
    """Correct a receipt the authority refused at submission, and queue it again.

    This is the OTHER repair, and it is not the re-issue above. A refusal at submission is not a
    verdict on a document the authority holds: it read the document and refused it, so nothing
    there refers to it and there is nothing there to name. What has to change is the document
    itself, and the row's payload is frozen at the moment of the sale - so the repair rebuilds the
    payload from the invoice, which is how a corrected item code in the catalog, a corrected
    seller RIN or a corrected tax number reaches the authority at all.

    WHY THE ROW IS REBUILT IN PLACE RATHER THAN ADDED. The device chain is the order the
    authority's documents were issued in, and every document names the uuid before it. A refused
    document never entered that chain, so the corrected one takes the refused one's position: same
    row, same `device_sequence`, same `previous_uuid`, new uuid - because the uuid is the hash of
    the document, and a corrected document hashes differently. Adding a second row instead would
    either claim a `referenceOldUUID` the authority has no record of, or leave the chain with a
    hole.

    WHICH IS WHY A LATER RECEIPT STOPS THE REPAIR. Once a document after this one has taken a
    chain position, its `previousUUID` is this row's uuid; changing it here would leave every
    later document naming a receipt the authority never saw. The refusal says so rather than
    doing it quietly - the receipts after it have to be dealt with first, and that is not a
    button, it is a decision about a chain.

    The refusal itself is not lost: it is in the audit chain (`ereceipt.failed`, outcome
    `rejected`) and the repair entry below copies its reason, because the row's own `last_error`
    is what the next attempt rewrites.
    """
    if row.status != "rejected":
        raise eta_adapter.EtaAdapterError(
            f"only a receipt the authority refused at submission is resubmitted this way; this "
            f"one is {row.status!r}. A receipt marked Invalid is re-issued, and one the "
            "authority accepted is not repaired at all."
        )
    if row.document_type != DOCUMENT_RECEIPT:
        raise eta_adapter.EtaAdapterError(
            "a refused credit note is not resubmitted from here: it refers to the original "
            "receipt, so the reversal has to be issued again from the return it belongs to."
        )
    device_id = row.device_id or installation_device_id()
    if not device_id or row.device_sequence is None:
        raise eta_adapter.EtaAdapterError(
            "this receipt has no position in the device chain, so there is no position to keep"
        )
    later = (
        await session.execute(
            select(EReceiptQueue.id)
            .where(
                EReceiptQueue.device_id == device_id,
                EReceiptQueue.device_sequence.isnot(None),
                EReceiptQueue.device_sequence > row.device_sequence,
                EReceiptQueue.id != row.id,
            )
            .limit(1)
        )
    ).first()
    if later is not None:
        raise eta_adapter.EtaAdapterError(
            "a later receipt is already in this device's chain, and it names this one as the "
            "receipt before it. Correcting this receipt here would leave that receipt pointing at "
            "a document the authority never saw, so the receipts issued after it have to be dealt "
            "with first."
        )
    invoice = (
        await session.execute(select(Invoice).where(Invoice.id == row.invoice_id))
    ).scalar_one_or_none()
    if invoice is None:
        raise eta_adapter.EtaAdapterError(
            "the invoice this receipt belongs to is not on this device, so the document cannot "
            "be built again"
        )
    payload = await build_payload(session, invoice)
    if row.payload is not None and _payload_fingerprint(payload) == _payload_fingerprint(
        row.payload
    ):
        raise eta_adapter.EtaAdapterError(
            "nothing in this document has changed since the authority refused it, so sending it "
            "again would be refused again. Correct what the refusal names - the item code in the "
            "catalog, or the branch's tax registration - and try again."
        )
    # No `referenceOldUUID` in the document: the authority has no record of the refused document,
    # so a document naming it would claim a relationship the authority does not have.
    document = eta_adapter.build_receipt(payload, uuid="", previous_uuid=row.previous_uuid or "")
    refused_uuid, refused_error = row.eta_uuid, row.last_error
    row.payload = payload
    row.payload_version = PAYLOAD_SCHEMA_VERSION
    row.document_json = eta_canonical.dumps_document(document)
    row.eta_uuid = eta_canonical.receipt_uuid(document)
    row.status = "pending"
    # A corrected document is a new attempt: the refusal's attempts do not count against it, or a
    # receipt refused once could run out of attempts before the correction ever goes out.
    row.submission_attempts = 0
    row.config_fault_attempts = 0
    row.next_attempt_at = None
    _clear_reason(row)
    row.signed_payload = None
    row.qr_data = None
    row.submitted_at = None
    row.accepted_at = None
    row.reference_old_uuid = None
    await session.flush()
    await audit_service.record(
        session,
        AuditAction.ERECEIPT_SUBMITTED,
        actor=actor,
        branch_id=row.branch_id,
        entity_type="ereceipt_queue",
        entity_id=row.id,
        metadata={
            "invoice_id": str(row.invoice_id),
            "document_type": DOCUMENT_RECEIPT,
            "repaired_from_uuid": refused_uuid,
            "eta_uuid": row.eta_uuid,
            "device_sequence": row.device_sequence,
            # The refusal this repair answers, kept where the next attempt cannot overwrite it.
            "refused_error": refused_error,
            "reason": reason or "",
        },
    )
    await session.flush()
    await session.refresh(row)
    return row


async def poll_validation(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID | None = None,
    actor: User | None = None,
    limit: int = 50,
) -> dict[str, int]:
    """Ask the authority what it decided about the receipts it accepted but has not judged.

    A submission answers 202 - accepted for processing - and the verdict comes later. This is the
    only path that may set `validated_at`: it comes from a real Get Receipt Details answer, never
    from the fact that a submission was accepted, and never from a caller who decides a receipt
    looks fine.

    Valid moves the row to `validated`, the one state that means the Tax Authority accepted it.
    Invalid moves it to `invalid` and keeps the per-field reasons, because "invalid" on its own
    tells a pharmacist nothing they can act on.
    """
    query = select(EReceiptQueue).where(
        EReceiptQueue.status == "accepted",
        EReceiptQueue.is_deleted.is_(False),
    )
    if branch_id is not None:
        query = query.where(EReceiptQueue.branch_id == branch_id)
    rows = (
        (
            await session.execute(
                query.order_by(EReceiptQueue.accepted_at, EReceiptQueue.id).limit(limit)
            )
        )
        .scalars()
        .all()
    )
    adapter = eta_adapter.get_adapter()
    counts = {"checked": 0, "validated": 0, "invalid": 0, "unchanged": 0, "unavailable": 0}
    for row in rows:
        if not row.eta_uuid:
            counts["unchanged"] += 1
            continue
        try:
            verdict = adapter.fetch_receipt(eta_uuid=row.eta_uuid)
        except eta_adapter.EtaAdapterError as exc:
            # One receipt the authority could not be asked about must not stop the pass: the row
            # stays accepted, its reason is kept, and the next pass asks again.
            _record_reason(row, "verdict_unavailable", detail=str(exc))
            counts["unavailable"] = counts.get("unavailable", 0) + 1
            continue
        counts["checked"] += 1
        status = (verdict.status or "").strip().lower()
        if status == "valid":
            row.status = "validated"
            row.validated_at = dt.datetime.now(dt.UTC)
            row.invalid_reasons = None
            _clear_reason(row)
            counts["validated"] += 1
        elif status in {"invalid", "cancelled"}:
            row.status = "invalid"
            row.validated_at = None
            row.invalid_reasons = {"reasons": list(verdict.reasons)}
            _record_reason(
                row,
                "authority_marked_invalid",
                status=verdict.status,
                reasons=list(verdict.reasons or []),
            )
            counts["invalid"] += 1
        else:
            counts["unchanged"] += 1
            continue
        await audit_service.record(
            session,
            AuditAction.ERECEIPT_SUBMITTED,
            actor=actor,
            branch_id=row.branch_id,
            entity_type="ereceipt_queue",
            entity_id=row.id,
            metadata={
                "invoice_id": str(row.invoice_id),
                "document_type": row.document_type,
                "eta_uuid": row.eta_uuid,
                "verdict": verdict.status,
                "status": row.status,
                "simulated": verdict.simulated,
            },
        )
    await session.flush()
    return counts


async def drain(
    session: AsyncSession, *, branch_id: uuid.UUID, actor: User | None = None, limit: int = 50
) -> dict[str, int]:
    """Process pending/failed documents for a branch (oldest first)."""
    rows = (
        (
            await session.execute(
                select(EReceiptQueue)
                .where(
                    EReceiptQueue.branch_id == branch_id,
                    EReceiptQueue.status.in_(_NEEDS_WORK),
                    EReceiptQueue.is_deleted.is_(False),
                    # NULL means "now". Only the config-fault class sets this, so every other row
                    # is selected exactly as before.
                    or_(
                        EReceiptQueue.next_attempt_at.is_(None),
                        EReceiptQueue.next_attempt_at <= func.now(),
                    ),
                )
                .order_by(EReceiptQueue.created_at, EReceiptQueue.id)
                .limit(min(max(limit, 1), MAX_PAGE_SIZE))
            )
        )
        .scalars()
        .all()
    )
    accepted = failed = skipped = 0
    for row in rows:
        if row.status == "held":
            # Promote once the original is valid; otherwise leave it held and untouched, and do
            # not count it as an attempt - nothing was attempted.
            if not await original_is_valid(session, row.invoice_id):
                continue
            original = await get_for_invoice(session, row.invoice_id)
            row.original_eta_uuid = (original or {}).get("eta_uuid")
            row.status = "pending"
            row.held_reason = None
            credit_note = (
                await session.execute(select(Return).where(Return.id == row.return_id))
            ).scalar_one()
            await _prepare_credit_note_document(session, row=row, credit_note=credit_note)
        try:
            processed = await process_one(session, row=row, actor=actor)
        except fail_closed.ComplianceFailClosedError:
            skipped += 1
            continue
        if processed.status == "accepted":
            accepted += 1
        elif processed.status in ("failed", "rejected"):
            failed += 1
    if skipped:
        logger.warning(
            "fail-closed: %d e-receipt(s) left untouched — production is not "
            "configured with real ETA credentials",
            skipped,
        )
    return {
        "processed": len(rows),
        "accepted": accepted,
        "failed": failed,
        "skipped_fail_closed": skipped,
    }


def _out(row: EReceiptQueue, invoice_number: str | None = None) -> dict[str, object]:
    return {
        "id": str(row.id),
        "invoice_id": str(row.invoice_id),
        "invoice_number": invoice_number,
        "document_type": row.document_type,
        "return_id": str(row.return_id) if row.return_id else None,
        "original_eta_uuid": row.original_eta_uuid,
        "payload_version": row.payload_version,
        "status": row.status,
        "eta_uuid": row.eta_uuid,
        "qr_data": row.qr_data,
        "submission_attempts": row.submission_attempts,
        # The sentence is kept for the API's own readers and for rows written before 2026-12-27;
        # the screen renders the Arabic sentence from the code, and only falls back to this text
        # (labelled as a legacy English reason) when the code is null.
        "last_error": row.last_error,
        "last_error_code": row.last_error_code,
        "last_error_params": row.last_error_params,
        "submitted_at": row.submitted_at.isoformat() if row.submitted_at else None,
        "validated_at": row.validated_at.isoformat() if row.validated_at else None,
        "invalid_reasons": row.invalid_reasons,
        # A credential fault holds the row on a growing schedule. The queue row already said so
        # inside last_error in seconds; this is the same fact as an instant a screen can format,
        # so a pharmacy can see that a failed receipt is waiting rather than stuck.
        "next_attempt_at": row.next_attempt_at.isoformat() if row.next_attempt_at else None,
        "created_at": row.created_at.isoformat(),
    }


async def list_queue(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    status: str | None = None,
    document_type: str | None = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[dict[str, object]], int]:
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    conditions = [EReceiptQueue.branch_id == branch_id, EReceiptQueue.is_deleted.is_(False)]
    if status is not None:
        if status == NOT_ACCEPTED_FILTER:
            # "Which receipts has the authority not accepted?" - written as "not validated"
            # rather than as a list of bad states, because a status this build has never heard of
            # must fall on the unaccepted side of the question, not the accepted one.
            conditions.append(EReceiptQueue.status != VALIDATED_STATUS)
        else:
            conditions.append(EReceiptQueue.status == status)
    if document_type is not None:
        conditions.append(EReceiptQueue.document_type == document_type)
    total = (
        await session.execute(select(func.count(EReceiptQueue.id)).where(*conditions))
    ).scalar_one()
    # Join the invoice number so the UI can show WHICH invoice each queued
    # row belongs to (answers "where are the pending e-receipts?" — the
    # queue row alone carries only an opaque invoice_id).
    pairs = (
        await session.execute(
            select(EReceiptQueue, Invoice.invoice_number)
            .join(Invoice, Invoice.id == EReceiptQueue.invoice_id)
            .where(*conditions)
            .order_by(EReceiptQueue.created_at.desc(), EReceiptQueue.id)
            .offset(max(skip, 0))
            .limit(capped)
        )
    ).all()
    return [_out(row, inv_no) for row, inv_no in pairs], int(total)


async def get_row(session: AsyncSession, row_id: uuid.UUID) -> EReceiptQueue | None:
    """The queue row itself, for a route that acts on it rather than reporting it.

    The list and per-invoice helpers return the shape a screen reads; a re-issue needs the
    row: its status, its uuid, its payload and its chain position.
    """
    return (
        await session.execute(
            select(EReceiptQueue).where(
                EReceiptQueue.id == row_id, EReceiptQueue.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()


async def get_for_invoice(session: AsyncSession, invoice_id: uuid.UUID) -> dict[str, object] | None:
    """The SALE receipt of an invoice (a credit note shares the invoice_id)."""
    row = (
        await session.execute(
            select(EReceiptQueue).where(
                EReceiptQueue.invoice_id == invoice_id,
                EReceiptQueue.document_type == DOCUMENT_RECEIPT,
                EReceiptQueue.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    return _out(row) if row is not None else None


async def get_for_return(session: AsyncSession, return_id: uuid.UUID) -> dict[str, object] | None:
    row = (
        await session.execute(
            select(EReceiptQueue).where(
                EReceiptQueue.return_id == return_id,
                EReceiptQueue.document_type == DOCUMENT_CREDIT_NOTE,
                EReceiptQueue.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    return _out(row) if row is not None else None


async def receipt_state(session: AsyncSession, invoice_id: uuid.UUID) -> dict[str, object] | None:
    """What the printed receipt needs to know about the sale's e-receipt.

    Returns None when the branch is not on the ETA e-receipt system (nothing to
    say on paper), otherwise the status plus the authority UUID/QR once the document is accepted.
    """
    # The NEWEST receipt row, not "the" row: a receipt the authority marked Invalid is replaced by
    # a re-issue, which is a second row for the same invoice. scalar_one_or_none() on that invoice
    # would raise MultipleResultsFound and the customer's receipt would not print at all - and if
    # it picked the older row instead, the paper would carry a uuid the authority has replaced.
    # The re-issue is the document the authority currently holds, so the paper follows it.
    row = (
        (
            await session.execute(
                select(EReceiptQueue)
                .where(
                    EReceiptQueue.invoice_id == invoice_id,
                    EReceiptQueue.document_type == DOCUMENT_RECEIPT,
                    EReceiptQueue.is_deleted.is_(False),
                )
                .order_by(EReceiptQueue.created_at.desc(), EReceiptQueue.id.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    if row is None:
        return None
    return {
        "status": row.status,
        "eta_uuid": row.eta_uuid,
        "qr_data": row.qr_data,
        "payload": row.payload,
        # `accepted` means submitted and answered 202; `validated` is the only state that means
        # the authority judged it acceptable. A receipt that has been invalidated says so, and
        # says why, so the counter can tell a pharmacist rather than print a QR that ETA rejects.
        "accepted": row.status in {"accepted", "validated"},
        "validated": row.status == "validated",
        "invalid_reasons": row.invalid_reasons,
        # The reason a failure stays invisible otherwise: it is recorded here and on the queue
        # row, and the receipt payload is what a cashier's screen actually reads. A failure
        # nobody can see is the same as no record.
        "last_error": row.last_error,
        "last_error_code": row.last_error_code,
        "last_error_params": row.last_error_params,
        "submission_attempts": row.submission_attempts,
        # A credential fault holds the row on a growing schedule; the screen can say "next try at"
        # instead of showing a failure with no idea when anything will happen again.
        "next_attempt_at": row.next_attempt_at.isoformat() if row.next_attempt_at else None,
        "config_fault_attempts": row.config_fault_attempts,
        "needs_attention": row.status in {"failed", "unconfirmed", "abandoned", "rejected"},
    }


#: The statuses that mean the document was owed and did not land. `pending`, `held`,
#: `accepted` and `validated` are in flight or done and are not in here: counting them as
#: missing would put a red on a receipt the authority already holds.
_NOT_LANDED = ("failed", "rejected", "invalid", "unconfirmed", "abandoned")


async def missing_receipts(
    session: AsyncSession, *, branch_id: uuid.UUID | None = None, since: dt.date | None = None
) -> dict[str, object]:
    """Sales whose e-receipt the product owes and does not have.

    THE BACKLOG COUNTS ROWS. A sale that never got a row is not in the backlog at all, so the
    one case nobody can see was the one where nothing was created. This counts it, and it
    counts only what the product can actually see:

    * `owed_no_row` - a sale in an ETA-ENROLLED branch with no queue row. Enrolment is the
      precondition: `enqueue_for_invoice` returns before creating a row when the branch is not
      enrolled, so the absence there is the intended state rather than a defect, and counting
      it would put a permanent red on every sale of a pharmacy that has not signed up - a red
      no till action can clear.
    * `not_landed` - a row exists and the document never reached the authority: failed,
      rejected, invalid, unconfirmed, abandoned. These are the ones an operator can act on.

    NOT COUNTED, and the count says so rather than leaving it to be assumed: a sale issued
    outside this product. There is no invoice row, so there is nothing to count, and a number
    that implied otherwise would claim coverage of the one population it cannot see.
    """
    from pharmaos_api.models import Invoice
    from pharmaos_api.models.settings import Settings

    enrolled = select(Settings.branch_id).where(Settings.eta_enrolled.is_(True)).scalar_subquery()
    has_row = (
        select(EReceiptQueue.id)
        .where(
            EReceiptQueue.invoice_id == Invoice.id,
            EReceiptQueue.document_type == DOCUMENT_RECEIPT,
            EReceiptQueue.is_deleted.is_(False),
        )
        .exists()
    )
    no_row = (
        select(func.count())
        .select_from(Invoice)
        .where(
            Invoice.is_deleted.is_(False),
            Invoice.branch_id.in_(enrolled),
            ~has_row,
        )
    )
    not_landed = (
        select(func.count())
        .select_from(EReceiptQueue)
        .where(
            EReceiptQueue.document_type == DOCUMENT_RECEIPT,
            EReceiptQueue.is_deleted.is_(False),
            EReceiptQueue.status.in_(_NOT_LANDED),
        )
    )
    window_from = since
    if branch_id is not None:
        no_row = no_row.where(Invoice.branch_id == branch_id)
        not_landed = not_landed.where(EReceiptQueue.branch_id == branch_id)
        if window_from is None:
            # The day a working pharmacy enrols, every sale it ever made has no queue row, so the
            # count would turn a red number no till action can clear. The branch's FIRST queue row
            # is the moment this product started issuing for it, and nothing older than that is
            # something a receipt can be owed for: a document is owed from the moment the branch
            # could issue one. Nothing records an enrolment date, so this is the honest proxy, and
            # `window_source` says it is one rather than an enrolment timestamp.
            first_row = (
                await session.execute(
                    select(func.min(EReceiptQueue.created_at)).where(
                        EReceiptQueue.branch_id == branch_id,
                        EReceiptQueue.is_deleted.is_(False),
                    )
                )
            ).scalar_one_or_none()
            if first_row is not None:
                window_from = first_row.date() if hasattr(first_row, "date") else None
    if window_from is not None:
        no_row = no_row.where(func.date(Invoice.created_at) >= window_from)
        not_landed = not_landed.where(func.date(EReceiptQueue.created_at) >= window_from)

    backlog = await unenrolled_backlog(session, branch_id=branch_id) if branch_id else None

    owed = int(await session.scalar(no_row) or 0)
    landed_short = int(await session.scalar(not_landed) or 0)
    return {
        "owed_no_row": owed,
        "not_landed": landed_short,
        "total": owed + landed_short,
        "branch_id": str(branch_id) if branch_id else None,
        "since": since.isoformat() if since else None,
        # The window the counts were measured over, and where it came from, so a screen can say
        # "since 3 December" instead of showing a number with no period attached to it.
        "window_from": window_from.isoformat() if window_from else None,
        "window_source": (
            "explicit" if since is not None else ("first_queue_row" if window_from else "none")
        ),
        # Named so a reader knows what the number does NOT cover.
        "excluded": {
            "unenrolled_branch": "no document is owed until the branch is enrolled on ETA",
            "issued_outside_the_product": "no invoice row exists, so it cannot be counted",
        },
        "unenrolled_backlog": backlog,
    }


#: How many of the pre-enrolment sales the record lists before it says the list is cut. The count
#: is always the whole population; only the list is capped, and `list_truncated` says so.
_BACKLOG_LIST_LIMIT = 50


async def unenrolled_backlog(
    session: AsyncSession, *, branch_id: uuid.UUID
) -> dict[str, object] | None:
    """Every sale this branch issued without an e-invoice, for a branch not enrolled yet.

    NOT A DEFECT COUNT. Nothing is owed before the branch enrols, and the defect count above
    excludes these sales for exactly that reason. This is the RECORD: the day the pharmacy enrols,
    every sale it has ever made has no queue row, and "how much did we issue before we were on
    the system" has to be answerable or the first number a pharmacist sees on the readiness screen
    is a red they cannot explain and cannot clear.

    Returns None for a branch that IS enrolled: there, an invoice with no queue row is a real gap
    and `owed_no_row` already counts it. Two numbers for one population is how they drift apart.
    """
    from pharmaos_api.models import Invoice
    from pharmaos_api.models.settings import Settings

    enrolled = await session.scalar(
        select(Settings.eta_enrolled).where(Settings.branch_id == branch_id)
    )
    if enrolled:
        return None

    has_row = (
        select(EReceiptQueue.id)
        .where(
            EReceiptQueue.invoice_id == Invoice.id,
            EReceiptQueue.document_type == DOCUMENT_RECEIPT,
            EReceiptQueue.is_deleted.is_(False),
        )
        .exists()
    )
    scope = (
        Invoice.is_deleted.is_(False),
        Invoice.branch_id == branch_id,
        ~has_row,
    )
    count = int(await session.scalar(select(func.count()).select_from(Invoice).where(*scope)) or 0)
    if not count:
        return {
            "count": 0,
            "since": None,
            "invoices": [],
            "list_truncated": False,
        }
    first = await session.scalar(select(func.min(Invoice.created_at)).where(*scope))
    rows = (
        await session.execute(
            select(Invoice.invoice_number, Invoice.created_at, Invoice.total, Invoice.currency_code)
            .where(*scope)
            .order_by(Invoice.created_at.desc(), Invoice.id.desc())
            .limit(_BACKLOG_LIST_LIMIT)
        )
    ).all()
    return {
        "count": count,
        "since": first.date().isoformat() if first is not None and hasattr(first, "date") else None,
        "invoices": [
            {
                "invoice_number": number,
                "created_at": (
                    created.isoformat() if hasattr(created, "isoformat") else str(created)
                ),
                "total": str(total),
                # THE INVOICE'S OWN CURRENCY, because the row is a money value and a money value
                # carries its unit. Without it the screen printed a bare «50.00» and check:money
                # was right to charge it: on the screen where a pharmacy reads what it is owed,
                # the reader could not tell which currency the arrears were in.
                "currency_code": code,
            }
            for number, created, total, code in rows
        ],
        "list_truncated": count > len(rows),
    }
