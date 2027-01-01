"""Receipt composition (P1-M9) — one source of truth for what a receipt shows.

Loads a completed invoice with its items, aggregates FEFO batch slices back
into sold lines (the sale engine may split one cart line across batches — the
customer sees ONE line per medication+packaging), merges the branch's
invoice-template settings (M4) with safe defaults, and renders ESC/POS bytes.

Both the thermal path (POST /pos/invoices/{id}/print) and the browser-print
fallback (GET /pos/invoices/{id}/receipt) consume this module, so the two outputs can never drift.

QR content is a structured placeholder (invoice number/total/timestamp) until
the Egyptian e-receipt integration (Phase 2) supplies the official ETA UUID —
settings.show_qr_code already controls its presence either way.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    Branch,
    Invoice,
    InvoiceItem,
    Medication,
    MedicationPackaging,
    Payment,
    Settings,
    User,
)
from pharmaos_api.printing.capabilities import resolve_printer
from pharmaos_api.printing.escpos import ReceiptData, ReceiptLine, build_receipt
from pharmaos_api.services import config_service, tax_service
from pharmaos_api.services.compliance import ereceipt_service
from pharmaos_api.timeutil import receipt_datetime_display
from pharmaos_api.validation_text import normalize_tax_registration_no

DEFAULT_THANK_YOU = "شكراً لزيارتكم — نتمنى لكم الشفاء العاجل"
_ETA_RECEIPT_PORTAL = "http://invoicing.eta.gov.eg"  # ETA SDK Receipt Issuance FAQ URL example.

#: The printed receipt's state words that are not a row status. See select_receipt_qr.
ERECEIPT_STATE_MISSING = "missing"
ERECEIPT_STATE_QR_UNAVAILABLE = "qr_unavailable"
#: Conditions on the branch's own configuration, not on the document (patch 18). They are checked
#: when the paper is printed so the paper can name them, instead of the till refusing the sale.
ERECEIPT_STATE_QR_OFF = "qr_off"
ERECEIPT_STATE_PROFILE = "tax_profile"
#: NOT ENROLLED IS A STATE OF THE BRANCH, NOT AN ABSENCE OF ONE. Leaving it as `None` meant the
#: paper said nothing at all about the e-invoice for a branch that is registered and simply has not
#: enrolled - which reads exactly like a branch the authority already has, and an inspector holding
#: the receipt cannot tell the two apart. Split in two because the tax number is the other half of
#: where the branch stands, and one sentence per state has to carry both facts without repeating
#: either: with a number on file the paper can name the number's absence from the authority's
#: queue, and without one it has to say that too.
ERECEIPT_STATE_NOT_ENROLLED = "not_enrolled"
ERECEIPT_STATE_NOT_ENROLLED_NO_TAX = "not_enrolled_no_tax"
#: Enrolled, but no reference for this invoice yet. It used to answer "missing", whose sentence
#: claims the branch has no tax number - which is false whenever the number is on file and only the
#: document is absent. Two causes, two sentences.
ERECEIPT_STATE_NO_REFERENCE = "no_reference"

#: What the paper says, in the cashier's language, for each state that needs a sentence.
ERECEIPT_NOTE_NOT_SENT = "الإيصال الإلكتروني لم يُرسل بعد — أعد طباعة الإيصال بعد الإرسال"
ERECEIPT_NOTE_MISSING = (
    "الإيصال الإلكتروني غير مكتمل — لم يُسجَّل رقم ضريبي لهذه الفاتورة، "
    "أعد الطباعة بعد إكمال بيانات الفرع"
)
ERECEIPT_NOTE_NO_QR = (
    "الإيصال الإلكتروني مُسجَّل — رمز الاستجابة لم يُطبع، أعد الطباعة بعد إكمال بيانات الفرع"
)
ERECEIPT_NOTE_QR_OFF = (
    "الإيصال الإلكتروني مُسجَّل — طباعة رمز الاستجابة السريعة (QR) مُعطَّلة لهذا الفرع، "
    "فعّلها من إعدادات الفرع ثم أعد الطباعة"
)
ERECEIPT_NOTE_NO_REFERENCE = (
    "الإيصال الإلكتروني لم يُسجَّل بعد لهذه الفاتورة — أعد الطباعة بعد إرسالها"
)
ERECEIPT_NOTE_NOT_ENROLLED = (
    "الإيصال الإلكتروني غير مُفعَّل لهذا الفرع — لم يُرسل إلى مصلحة الضرائب"
)
ERECEIPT_NOTE_NOT_ENROLLED_NO_TAX = (
    "الإيصال الإلكتروني غير مُفعَّل لهذا الفرع، ولم يُسجَّل رقم التسجيل الضريبي بعد"
)
ERECEIPT_NOTE_PROFILE = (
    "هذا الفرع مُفعَّل للإيصال الإلكتروني لكن ملفه الضريبي لا يدعمه — "
    "راجع الإعدادات الضريبية ثم أعد الطباعة"
)


def ereceipt_note(state: str | None) -> str | None:
    """Public name for the compliance sentence the SCREEN shows (never the paper)."""
    return _ereceipt_note(state)


def _ereceipt_note(state: str | None) -> str | None:
    """The sentence the paper carries about the e-receipt, given the selector's state.

    Nothing to say once the authority has the document (accepted, validated). A branch that is not
    on ETA is NOT one of the silent cases: "not enrolled" is a fact about the paper's validity that
    a reader has to be able to see, so it gets its own sentence - with the tax number's absence
    folded into it when that is also true, because one cause gets one sentence. A missing reference
    and a missing QR each get their own
    sentence, because they are different problems and the person holding the paper can act on
    only one of them. Everything else is "not sent yet" - which is true of pending, failed and
    unconfirmed alike.
    """
    if state in (None, "accepted", "validated"):
        return None
    if state == ERECEIPT_STATE_MISSING:
        return ERECEIPT_NOTE_MISSING
    if state == ERECEIPT_STATE_QR_UNAVAILABLE:
        return ERECEIPT_NOTE_NO_QR
    if state == ERECEIPT_STATE_QR_OFF:
        return ERECEIPT_NOTE_QR_OFF
    if state == ERECEIPT_STATE_PROFILE:
        return ERECEIPT_NOTE_PROFILE
    if state == ERECEIPT_STATE_NO_REFERENCE:
        return ERECEIPT_NOTE_NO_REFERENCE
    if state == ERECEIPT_STATE_NOT_ENROLLED:
        return ERECEIPT_NOTE_NOT_ENROLLED
    if state == ERECEIPT_STATE_NOT_ENROLLED_NO_TAX:
        return ERECEIPT_NOTE_NOT_ENROLLED_NO_TAX
    return ERECEIPT_NOTE_NOT_SENT


_CURRENCY_SYMBOLS = {"EGP": "ج.م"}
_PAYMENT_DISPLAY = {
    "cash": "نقدي",
    "card": "بطاقة",
    "credit": "آجل",
    "store_credit": "رصيد متجر",
    "wallet": "محفظة إلكترونية",
    "bank_transfer": "تحويل بنكي",
    "mixed": "مختلط",
}
THERMAL_PAPER = "80mm"


@dataclass(frozen=True)
class ReceiptLineOut:
    #: The line's place on the paper, from invoice_items.line_no: the order the cashier
    #: rang the lines up. It is on the receipt so a customer can say "line 3" instead of
    #: holding the paper up and pointing. Rows written before the column existed have no
    #: recorded order, so the position they already print in is their number - the paper
    #: never shows a gap or a zero.
    line_no: int
    name: str
    unit_name: str
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal


@dataclass(frozen=True)
class PaymentLineOut:
    method: str
    amount: Decimal

    @property
    def display(self) -> str:
        return _PAYMENT_DISPLAY.get(self.method, self.method)


@dataclass(frozen=True)
class InvoiceReceipt:
    invoice_id: uuid.UUID
    invoice_number: str
    created_at: datetime
    payment_method: str
    currency_code: str
    subtotal: Decimal
    discount: Decimal
    tax: Decimal
    total: Decimal
    tendered: Decimal | None
    change_due: Decimal | None
    branch_name: str
    pharmacy_name: str
    address: str | None
    phone: str | None
    license_number: str | None
    tax_registration_no: str | None
    thank_you_message: str
    return_policy: str | None
    paper_size: str
    show_qr_code: bool
    show_pharmacist_signature: bool
    qr_content: str | None
    lines: list[ReceiptLineOut]
    # WAVE 2: the money ledger's tender lines for this sale (split payments).
    payment_lines: list[PaymentLineOut] = field(default_factory=list)
    # Slice A: the ETA document behind this sale. `eta_uuid`/authority QR exist
    # only once the outbox row is accepted; before that the receipt prints the
    # local reference and `ereceipt_state` says what is happening.
    eta_uuid: str | None = None
    ereceipt_state: str | None = None
    tax_breakdown: list[tuple[Decimal, Decimal]] = field(default_factory=list)
    #: invoices.created_by, resolved to the person's name: who served this customer.
    #: Defaulted so a receipt built by hand (a preview, a test fixture) still
    #: constructs; every real receipt comes from load_invoice_receipt and carries it.
    seller_name: str | None = None

    @property
    def has_cash_payment(self) -> bool:
        """The drawer opens when cash changes hands — a cash line of a split sale
        counts; a legacy invoice without ledger lines falls back to its method."""
        if self.payment_lines:
            return any(line.method == "cash" for line in self.payment_lines)
        return self.payment_method == "cash"

    @property
    def currency_symbol(self) -> str:
        return _CURRENCY_SYMBOLS.get(self.currency_code, self.currency_code)

    @property
    def payment_method_display(self) -> str:
        return _PAYMENT_DISPLAY.get(self.payment_method, self.payment_method)


async def _seller_name(session: AsyncSession, user_id: uuid.UUID | None) -> str | None:
    """The name of the person who rang the sale up, or None when the row has none.

    A receipt without a seller cannot be tied to a person by anyone who was not
    standing there, which is exactly what a customer query or a drawer
    reconciliation needs. The username is the fallback, because a row whose full
    name was never filled in still names somebody rather than nobody.
    """
    if user_id is None:
        return None
    row = (
        await session.execute(select(User.full_name, User.username).where(User.id == user_id))
    ).one_or_none()
    if row is None:
        return None
    return (row[0] or "").strip() or row[1]


async def load_payment_lines(session: AsyncSession, invoice_id: uuid.UUID) -> list[PaymentLineOut]:
    """Positive (sale) tender lines of an invoice from the payments ledger."""
    rows = (
        await session.execute(
            select(Payment.method, Payment.amount).where(
                Payment.invoice_id == invoice_id,
                Payment.is_deleted.is_(False),
                Payment.amount > 0,
            )
            # Same transaction => same created_at: show cash before card, stably.
            .order_by(
                Payment.created_at,
                case((Payment.method == "cash", 0), (Payment.method == "card", 1), else_=2),
                Payment.id,
            )
        )
    ).all()
    return [PaymentLineOut(method=str(r[0]), amount=Decimal(r[1])) for r in rows]


def _eta_qr_content(*, eta_uuid: str, issued_at: str, total: str, issuer_rin: str) -> str:
    """Build the ETA FAQ QR content from the stored receipt issue snapshot."""
    try:
        issued = datetime.fromisoformat(issued_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ApiError(ErrorCode.ERECEIPT_REFERENCE_MISSING, 409) from exc
    if issued.tzinfo is None:
        raise ApiError(ErrorCode.ERECEIPT_REFERENCE_MISSING, 409)
    receipt_time = issued.astimezone(UTC).strftime("%Y-%m-%dT%H:%MZ")
    return (
        f"{_ETA_RECEIPT_PORTAL}/receipts/search/{eta_uuid}/share/{receipt_time}"
        f"#Total:{total},IssuerRIN:{issuer_rin}"
    )


def select_receipt_qr(
    *,
    eta_enrolled: bool,
    state: dict[str, object] | None,
    branch_state: str | None = None,
) -> tuple[str | None, str | None, str | None]:
    """Return the ETA portal QR only for a persisted e-receipt enrollment.

    Ordinary receipts have no ETA UUID, so a plausible local summary QR would
    mislead anyone who scans it. The legacy shop-QR preference is not a tax QR.

    PRINTING NEVER FAILS FOR A MISSING REFERENCE. A sale whose e-receipt row could not be built has
    no uuid, and by the time it is printed the cashier has taken the money and handed over the
    medicine: the receipt prints with a band that says so. A uuid that is PRESENT but malformed is
    a different thing - corrupt data rather than a missing state - and stays loud, because paper
    carrying a bad reference is worse than paper carrying none.

    The third element is the state the paper describes, and it is one of:
      * None                 the branch is not on ETA: an ordinary receipt, nothing to say;
      * "missing"            enrolled, but no tax reference exists for this invoice;
      * "qr_unavailable"     the reference exists, the QR cannot be derived from the stored row;
      * the row's own status ("pending", "accepted", "validated", "failed", ...).

    `branch_state` is the caller's verdict on the branch's own configuration, and it wins over the
    row's status: a reference the authority issued is true whatever the branch's form says, so the
    reference still prints, but the QR does not (it would encode data the branch no longer holds)
    and the sentence names the thing to fix. Passing None - the ordinary case - changes nothing.
    """
    if not eta_enrolled:
        # The branch's own verdict, when there is one: "not enrolled" is something the paper has to
        # be able to say, and dropping it here is what made that state silent.
        return None, None, branch_state
    if state is None:
        # Enrolled branch, no queue row for this invoice - an older sale, or one that never
        # reached the outbox. It prints with a band instead of refusing to print, and the band says
        # the document is not registered yet: the tax number may well be on file, so this is not
        # the "missing" state, whose sentence names the number.
        return None, None, branch_state or ERECEIPT_STATE_NO_REFERENCE

    eta_uuid = str(state.get("eta_uuid") or "")
    if not eta_uuid:
        # The branch's own verdict wins: a branch with no tax number is "missing", not merely
        # "no reference yet", and the sentence names the field the owner has to fill.
        return None, None, branch_state or ERECEIPT_STATE_NO_REFERENCE

    # Present, so from here a malformed value is corrupt data and must be loud.
    if len(eta_uuid) != 64 or any(char not in "0123456789abcdefABCDEF" for char in eta_uuid):
        raise ApiError(
            ErrorCode.ERECEIPT_REFERENCE_MISSING,
            409,
            message=(
                "The stored ETA receipt reference is malformed: it must be 64 hexadecimal "
                "characters. This is corrupt data rather than a missing reference, so it is "
                "refused instead of printed on a customer's receipt."
            ),
        )

    payload = state.get("payload")
    payload = payload if isinstance(payload, dict) else {}
    seller = payload.get("seller")
    seller = seller if isinstance(seller, dict) else {}
    totals = payload.get("totals")
    totals = totals if isinstance(totals, dict) else {}
    issuer_rin = normalize_tax_registration_no(str(seller.get("tax_registration_no") or ""))
    issued_at = payload.get("issued_at")
    qr_total = totals.get("total")
    if issuer_rin is None or not isinstance(issued_at, str) or qr_total is None:
        # The reference exists but the QR cannot be derived from what the row carries. Print the
        # reference and say the QR is unavailable: refusing to print would punish the customer for
        # a gap in the branch's own data.
        return None, eta_uuid, ERECEIPT_STATE_QR_UNAVAILABLE
    qr = _eta_qr_content(
        eta_uuid=eta_uuid,
        issued_at=issued_at,
        total=str(qr_total),
        issuer_rin=issuer_rin,
    )
    if branch_state is not None:
        return None, eta_uuid, branch_state
    status = str(state.get("status")) if state.get("status") is not None else None
    return qr, eta_uuid, status


async def ereceipt_state_inputs(
    session: AsyncSession,
    *,
    invoice_id: uuid.UUID,
    branch_id: uuid.UUID,
    settings: Settings | None,
) -> tuple[dict[str, object] | None, str | None, bool]:
    """The two inputs `select_receipt_qr` needs, and whether the branch is enrolled.

    ONE HOME for this rule. The printable receipt and the sale response both need the
    e-receipt state, and the sale response used to pay for a whole receipt - the invoice,
    the branch, the settings, every line and the payments - to get one string out of it.
    That is where POST /api/v1/pos/sale's extra queries came from; a second copy of this
    decision in the route would have been the same defect in a new place.
    """
    # TYPED, NOT getattr(..., default). `settings` here is the branch's settings ROW
    # (config_service.get_settings), and every field this function reads is a column on it.
    # Reading them through getattr with a default made a renamed column look like "this
    # branch is not enrolled" instead of failing, which is the defect the settings guard
    # exists to catch - and the guard cannot tell an app setting from a branch row, so it
    # read these four as app settings that do not exist. Direct attribute access is the
    # fix for both: the field either exists on the row or the read raises.
    eta_enrolled = settings is not None and settings.eta_enrolled
    state: dict[str, object] | None = None
    branch_state: str | None = None
    if settings is None or not settings.eta_enrolled:
        # OUTSIDE THE GUARD ON PURPOSE. Every state of (tax number on file or not) x (enrolled or
        # not) now says one sentence on the paper, and the two halves of this one are decided here
        # rather than left to two bands that could disagree.
        has_tax_no = settings is not None and (
            normalize_tax_registration_no(str(settings.tax_registration_no or "")) is not None
        )
        branch_state = (
            ERECEIPT_STATE_NOT_ENROLLED if has_tax_no else ERECEIPT_STATE_NOT_ENROLLED_NO_TAX
        )
    else:
        # A tax-document problem never costs a print (patch 13's rule, closed here by patches 17
        # and 18). By the time this runs the cashier has taken the money and handed over the
        # medicine, so refusing punishes the customer for the branch's own missing data. Each
        # condition instead gets a sentence on the paper that names it and says what to do, in the
        # same shape as the missing-reference band. Nothing here is silent: the order is the one a
        # person fixing it would follow - the branch's tax profile first, then the number the
        # authority needs, then whether the QR is switched on.
        profile = await config_service.get_tax_profile(session, branch_id)
        if profile is None or profile.einvoice_system != config_service.ETA_SYSTEM:
            branch_state = ERECEIPT_STATE_PROFILE
        elif normalize_tax_registration_no(str(settings.tax_registration_no or "")) is None:
            # Nine digits or nothing: the reference the QR is built from cannot be honest without
            # it, and the seller block on the queued row names the same column.
            branch_state = ERECEIPT_STATE_MISSING
        elif not settings.show_qr_code:
            branch_state = ERECEIPT_STATE_QR_OFF
        # The row is ALWAYS read, even when the branch's own form already decided what the paper
        # says. Skipping it made the selector answer "missing" for a branch whose QR is switched
        # off - the row existed, with its 64-hex reference, and the paper told the cashier the
        # reference was missing instead of naming the setting that hid the QR. The reference the
        # authority issued is true whatever the form says, so it prints either way.
        state = await ereceipt_service.receipt_state(session, invoice_id)
    return state, branch_state, eta_enrolled


async def ereceipt_state_for(
    session: AsyncSession, *, invoice_id: uuid.UUID, branch_id: uuid.UUID
) -> str | None:
    """Just the state string, for a caller that already has the invoice in hand."""
    settings = await config_service.get_settings(session, branch_id)
    state, branch_state, eta_enrolled = await ereceipt_state_inputs(
        session, invoice_id=invoice_id, branch_id=branch_id, settings=settings
    )
    _, _, ereceipt_state = select_receipt_qr(
        eta_enrolled=eta_enrolled, state=state, branch_state=branch_state
    )
    return ereceipt_state


async def load_invoice_receipt(session: AsyncSession, invoice_id: uuid.UUID) -> InvoiceReceipt:
    invoice = (
        await session.execute(
            select(Invoice).where(Invoice.id == invoice_id, Invoice.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if invoice is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Invoice not found.")

    branch = await session.get(Branch, invoice.branch_id)
    if branch is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Branch not found.")
    settings = await config_service.get_settings(session, invoice.branch_id)
    # THE IDENTITY THIS PAPER WAS ISSUED UNDER (20261229000600). A reprint months later used to
    # print TODAY'S settings - a renamed pharmacy, a new address, a corrected tax number - so the
    # customer's copy and the till's copy of one sale were two different documents. The snapshot is
    # written at issue; a sale that predates the column falls back to the live row per field, which
    # is the old behaviour and the only honest answer for a document that never had one.
    issued = invoice.issuer_snapshot or {}
    state, branch_state, eta_enrolled = await ereceipt_state_inputs(
        session, invoice_id=invoice.id, branch_id=invoice.branch_id, settings=settings
    )

    rows = (
        await session.execute(
            select(InvoiceItem, Medication, MedicationPackaging)
            .join(Medication, Medication.id == InvoiceItem.medication_id)
            .join(MedicationPackaging, MedicationPackaging.id == InvoiceItem.packaging_id)
            .where(InvoiceItem.invoice_id == invoice.id, InvoiceItem.is_deleted.is_(False))
            .order_by(InvoiceItem.line_no, InvoiceItem.created_at, InvoiceItem.id)
        )
    ).all()

    # Re-aggregate FEFO slices: one printed line per (medication, packaging).
    aggregated: dict[tuple[uuid.UUID, uuid.UUID], ReceiptLineOut] = {}
    for item, medication, packaging in rows:
        key = (item.medication_id, item.packaging_id)
        existing = aggregated.get(key)
        if existing is None:
            aggregated[key] = ReceiptLineOut(
                line_no=item.line_no or (len(aggregated) + 1),
                # THE NAME THE SALE WAS RUNG UP UNDER, not the catalogue's current name:
                # `sold_name` was frozen on the line when the invoice was written
                # (20261223000800). Reprinting a receipt months later must produce the
                # paper the customer was handed, so a rename cannot reach back into it.
                # The join's name is the fallback for a row the backfill could not name.
                name=item.sold_name or medication.trade_name_ar or medication.trade_name,
                unit_name=packaging.name_ar,
                quantity=item.quantity,
                unit_price=item.unit_price,
                line_total=item.line_total,
            )
        else:
            # The printed line keeps the number of the slice that rang first: the
            # merged quantity is the same medicine continuing on the same paper
            # line, so the paper never renumbers and never shows a gap. Without a
            # number here the line could not be built at all, and a sale that drew
            # one medicine from two batches (the ordinary FEFO case) raised a
            # TypeError from inside the sale route - after the invoice was written.
            aggregated[key] = ReceiptLineOut(
                line_no=existing.line_no,
                name=existing.name,
                unit_name=existing.unit_name,
                quantity=existing.quantity + item.quantity,
                unit_price=existing.unit_price,
                line_total=existing.line_total + item.line_total,
            )

    pharmacy_name = receipt_pharmacy_name(
        _issued(issued, "pharmacy_name", settings.pharmacy_name if settings else None), branch.name
    )
    thank_you = (
        _issued(issued, "thank_you_message", settings.thank_you_message if settings else None)
        or DEFAULT_THANK_YOU
    )
    show_qr = eta_enrolled
    qr_content, eta_uuid, ereceipt_state = select_receipt_qr(
        eta_enrolled=eta_enrolled,
        state=state,
        branch_state=branch_state,
    )

    return InvoiceReceipt(
        invoice_id=invoice.id,
        invoice_number=invoice.invoice_number,
        created_at=invoice.created_at,
        payment_method=invoice.payment_method,
        currency_code=invoice.currency_code,
        subtotal=invoice.subtotal,
        discount=invoice.discount_amount,
        tax=invoice.tax_amount,
        total=invoice.total,
        tendered=invoice.tendered_amount,
        change_due=invoice.change_amount,
        branch_name=branch.name,
        pharmacy_name=pharmacy_name,
        address=receipt_address(_issued(issued, "address", settings.address if settings else None)),
        phone=_issued(issued, "phone", settings.phone if settings else None),
        license_number=_issued(
            issued, "license_number", settings.license_number if settings else None
        ),
        tax_registration_no=_issued(
            issued, "tax_registration_no", settings.tax_registration_no if settings else None
        ),
        seller_name=await _seller_name(session, invoice.created_by),
        thank_you_message=thank_you,
        return_policy=_issued(
            issued, "return_policy", settings.return_policy if settings else None
        ),
        paper_size=settings.paper_size if settings else THERMAL_PAPER,
        show_qr_code=show_qr,
        show_pharmacist_signature=(bool(settings.show_pharmacist_signature) if settings else False),
        qr_content=qr_content,
        eta_uuid=eta_uuid,
        ereceipt_state=ereceipt_state,
        lines=list(aggregated.values()),
        # THE PAPER'S TAX BREAKDOWN COMES FROM THE ONE TAX FUNCTION (plan ٣.١). It used to
        # be summed here from the loaded lines while the Z report summed a header column and
        # the bundle summed a third scope - three computations of one number. `vat_totals`
        # reads the same per-line snapshot this loop walks, so the paper, the Z and the
        # bundle are one answer; a 0% line still prints as its own row, as it did before.
        tax_breakdown=[
            (bucket.rate, bucket.sales_vat)
            for bucket in (
                await tax_service.vat_totals(
                    session, branch_id=invoice.branch_id, invoice_id=invoice.id
                )
            ).by_rate
        ],
        payment_lines=await load_payment_lines(session, invoice.id),
    )


#: The field labels the settings screen puts in front of these values, in the two languages the
#: product ships. A value that begins with its own label is not a value: it is a label that was
#: committed into the field, and printing it puts the word «اسم الصيدلية» on a customer's receipt
#: above the name they actually gave. Measured on three of his own PDFs (7 Dec 21:12 clean,
#: 13 Dec «اسم الصيدلية PharmaOS» and «العنوان PharmaOS EGP»): the stored value carried the label.
_FIELD_LABELS = {
    "pharmacy_name": ("اسم الصيدلية", "Pharmacy name"),
    "address": ("العنوان", "Address"),
    "phone": ("هاتف", "Phone"),
    "license_number": ("ترخيص", "Licence", "License"),
}


#: What may stand between a field's label and the value typed after it.
_LABEL_SEPARATORS = " :-\t—–"


def strip_field_label(value: str | None, field: str) -> str:
    """Drop a leading field label from a stored value.

    The guard is deliberately narrow, because this runs over names: the value must BE the label,
    or the label followed by a separator character. A name that merely begins with the same
    letters («اسم الصيدليةالحديثة») keeps every letter, and a label that appears in the middle
    («صيدلية النور اسم الصيدلية») is part of the name and stays.
    """
    if not value:
        return ""
    text = value.strip()
    for label in _FIELD_LABELS.get(field, ()):
        if text == label:
            return ""
        if text.startswith(label) and text[len(label)] in _LABEL_SEPARATORS:
            return text[len(label) :].strip(_LABEL_SEPARATORS)
    return text


def _issued(issued: dict[str, object], field: str, live: str | None) -> str | None:
    """The value this receipt was ISSUED with, or the live setting when it was issued with none.

    An empty snapshot value is not a decision to print nothing: a branch that had no phone number
    when the sale was made still prints whatever the row says now, because a blank line on the
    paper helps nobody. What the snapshot protects is a value that CHANGED, not one that was empty.
    """
    value = issued.get(field)
    if isinstance(value, str) and value.strip():
        return value
    return live


def receipt_pharmacy_name(stored: str | None, branch_name: str) -> str:
    """The name the header prints: the stored pharmacy name without its own field label.

    Falls back to the branch name - never to the label, and never to an empty line where the
    name belongs. Measured: his 13 December receipt printed «اسم الصيدلية PharmaOS» because the
    field was saved holding the label followed by the name.
    """
    return strip_field_label(stored, "pharmacy_name") or branch_name


def receipt_address(stored: str | None) -> str | None:
    """The address line, without its own field label; omitted when nothing is left."""
    return strip_field_label(stored, "address") or None


def to_receipt_data(receipt: InvoiceReceipt) -> ReceiptData:
    """Map the loaded invoice receipt onto the printer's data model.

    Split out from :func:`to_escpos` so tests (and any future preview) can see
    the receipt's lines without going through ESC/POS encoding — Arabic lines
    are rasterised, so their text is not in the byte stream.
    """
    return ReceiptData(
        pharmacy_name=receipt.pharmacy_name,
        branch_name=receipt.branch_name,
        invoice_number=receipt.invoice_number,
        # The paper shows the pharmacy's LOCAL time, resolved from the tz database at
        # render time; the stored instant stays UTC (and the QR carries UTC).
        created_at_display=receipt_datetime_display(receipt.created_at),
        lines=[
            ReceiptLine(
                line_no=line.line_no,
                name=line.name,
                quantity=line.quantity,
                unit_name=line.unit_name,
                line_total=line.line_total,
            )
            for line in receipt.lines
        ],
        subtotal=receipt.subtotal,
        discount=receipt.discount,
        tax=receipt.tax,
        tax_breakdown=receipt.tax_breakdown,
        total=receipt.total,
        currency_symbol=receipt.currency_symbol,
        thank_you_message=receipt.thank_you_message,
        return_policy=receipt.return_policy,
        address=receipt.address,
        phone=receipt.phone,
        license_number=receipt.license_number,
        tax_registration_no=receipt.tax_registration_no,
        seller_name=receipt.seller_name,
        payment_method_display=receipt.payment_method_display,
        payment_lines=(
            [(line.display, line.amount) for line in receipt.payment_lines]
            if len(receipt.payment_lines) > 1
            else []
        ),
        tendered=receipt.tendered,
        change_due=receipt.change_due,
        qr_content=receipt.qr_content,
        eta_uuid=receipt.eta_uuid,
        # THE CUSTOMER'S COPY CARRIES WHAT THE CUSTOMER BOUGHT. A sentence about the
        # branch's own tax registration is the pharmacy's problem, printed on the
        # document the customer takes home - at a busy counter that is an argument at
        # the till. The same sentence is returned with the sale response
        # (`ereceipt_note` in POST /pos/sale) so the pharmacist sees it, and the
        # receipt data keeps the field (empty) because the ESC/POS renderer reads it.
        ereceipt_note=None,
        show_signature=receipt.show_pharmacist_signature,
    )


def to_escpos(
    receipt: InvoiceReceipt, *, open_drawer: bool, printer_model: str | None = None
) -> bytes:
    """Render the loaded receipt to the ESC/POS byte stream (80mm thermal).

    printer_model comes from the device config (``PRINTER_MODEL``); when it is
    absent or unrecognised the Arabic text is drawn as a raster image, which is
    correct on every ESC/POS printer instead of a guess about firmware.
    """
    return build_receipt(
        to_receipt_data(receipt),
        open_drawer=open_drawer,
        printer=resolve_printer(printer_model),
    )
