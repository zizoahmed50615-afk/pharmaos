"""Prescriptions (P2-M8) — service-layer boundary for encrypted prescription
notes (CLAUDE.md: "prescriptions.notes" is sensitive medical data) and the
prescribed/dispensed quantity ledger that sales_service consults and updates.

Items are immutable once created (a sale may already reference an item's id);
only the prescription's header fields and manual status overrides (e.g.
cancelling) are editable. status is otherwise recomputed automatically from
the items whenever a sale dispenses against one (see recompute_status).
"""

import datetime as dt
import logging
import secrets
import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import and_, case, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    Customer,
    Medication,
    MedicationPackaging,
    Prescription,
    PrescriptionItem,
    User,
)
from pharmaos_api.models.privacy import DataSubject
from pharmaos_api.security import reference_lookup_limit
from pharmaos_api.security.crypto import DecryptionError, decrypt_field, encrypt_field
from pharmaos_api.services import audit_service, catalog_service, numbering
from pharmaos_api.timeutil import pharmacy_today

logger = logging.getLogger(__name__)

MAX_PAGE_SIZE = 100
NOTES_CONTEXT = "prescriptions.notes"
_STATUSES = {"pending", "partially_fulfilled", "fulfilled", "expired", "cancelled"}
_OPEN_STATUSES = ("pending", "partially_fulfilled")

#: How long a prescription may be dispensed against, counted from the date written on the paper.
#: Stamped onto the row at creation (valid_until) rather than applied at read time: a prescription
#: is a document a patient is holding, and a policy change must not expire or resurrect one that
#: was written under the old rule.
PRESCRIPTION_VALIDITY_DAYS = 30

#: THE SEARCH A PHARMACIST ACTUALLY MAKES: patient name, patient phone, doctor name.
#:
#: THE FOLDING IS THE TREE'S SHARED PAIR - `arabic_search_fold()`, and the character-gram pair
#: `arabic_char_phrase()` / `arabic_char_vector()` / `arabic_char_query()` that one migration owns
#: for the whole product (catalog, customers, and this register). Not `normalize_arabic()`, which
#: disagrees with the fold pair (it keeps a bare hamza and does not map ؤ/ئ), and not a second
#: folding of this module's own: a second convention for the same question is worse than none.
#:
#: TWO PASSES, NOT ONE DISJUNCTION, and the reason is the planner. The character-gram phrase
#: predicate is indexable (GIN on a generated column); the folded ILIKE is not. An unindexed arm
#: inside an OR forces a sequential scan of the whole disjunction, so the floor cannot ride along
#: as `OR` - it would cost the index it is there to use. So the register asks the INDEXED question
#: first, and only when that answers nothing does it ask the FLOOR question: the same substring
#: test without an index, which is slower and still correct. A cluster where the character-gram
#: index cannot serve therefore answers with the right rows slowly rather than with none.
#:
#: THE PHONE IS NOT IN THE INDEXED PASS. A phone number is digits, a character-gram index over
#: names has nothing to say about it, and putting an unindexed phone arm in the first pass would
#: reintroduce the scan. A phone search is therefore answered by the floor pass every time, over
#: one branch's prescriptions, which is the right trade: names are the common search, numbers the
#: rare one.
#:
#: A LEADING «ال» IS NOT STRIPPED. The fold is orthographic, not morphological, so a query that
#: carries the article does not find a name stored without it («السيد» does not find «سيد»). The
#: common direction is free - a query SHORTER than the stored name is a substring, so «شرق» finds
#: «الشرقاوي» - and this is the narrow direction only. Stripping it belongs in the shared fold, with
#: a minimum-length guard («الله» must not become «له») and a measurement across the twelve cases
#: the shared lane ran; it is not a change to make at the end of a launch push.
#:
#: THE TERMS ARE BOUND, NOT BUILT. `:q` travels as a parameter and these sentences are module
#: constants, so no caller input reaches the statement text (test_hardening_m8's A03 scan).
_SEARCH_INDEX_SQL = (
    "(data_subjects.full_name_char_vector @@ arabic_char_query(:q)"
    " OR prescriptions.doctor_name_char_vector @@ arabic_char_query(:q))"
)
_SEARCH_FLOOR_SQL = (
    "(arabic_search_fold(data_subjects.full_name) ILIKE '%' || arabic_search_fold(:q) || '%'"
    " OR data_subjects.full_name ILIKE '%' || :q || '%'"
    " OR data_subjects.phone ILIKE '%' || :q || '%'"
    " OR arabic_search_fold(prescriptions.doctor_name) ILIKE '%' || arabic_search_fold(:q) || '%'"
    " OR prescriptions.doctor_name ILIKE '%' || :q || '%')"
)

#: Why a prescription that is not open cannot be dispensed against, in the words the till shows.
_CLOSED_REASON = {
    "expired": "This prescription has expired.",
    "cancelled": "This prescription was cancelled.",
    "fulfilled": "This prescription has been fully dispensed.",
}


def effective_status(prescription: Prescription, today: dt.date | None = None) -> str:
    """The status a person should be told, which is not always the one in the column.

    `expired` is DERIVED: an open prescription whose validity date has passed the pharmacy's
    business day is expired, whatever the row says. Nothing writes that value, because nothing has
    to - a prescription lapses by the calendar, not by a job that has to run. A cancelled or
    fulfilled prescription keeps its own state; expiry only ever speaks for the open ones.
    """
    if prescription.status in _OPEN_STATUSES and prescription.valid_until < (
        today if today is not None else pharmacy_today()
    ):
        return "expired"
    return prescription.status


def _effective_status_column(today: dt.date):  # type: ignore[no-untyped-def]
    """The same rule as effective_status, as SQL, so a filter and a row cannot disagree."""
    return case(
        (
            and_(Prescription.status.in_(_OPEN_STATUSES), Prescription.valid_until < today),
            "expired",
        ),
        else_=Prescription.status,
    )


def _encrypt_notes(notes: str | None) -> bytes | None:
    clean = notes.strip() if notes else ""
    return encrypt_field(clean, context=NOTES_CONTEXT) if clean else None


def _decrypt_notes(payload: bytes | None) -> str | None:
    if payload is None:
        return None
    try:
        return decrypt_field(bytes(payload), context=NOTES_CONTEXT)
    except DecryptionError:
        logger.warning("prescription notes decrypt failed")
        return None


def _item_out(
    item: PrescriptionItem,
    medication: Medication,
    packaging: MedicationPackaging,
    smallest_unit_name: str | None = None,
) -> dict[str, object]:
    """One prescribed line.

    THREE QUANTITIES, TWO UNITS. `prescribed_qty` is counted in the packaging the doctor wrote
    (two strips), while `dispensed` and `remaining` are counted in the smallest unit the product
    can be split into (twenty tablets). The screen is the only place that can say which is which,
    so the smallest unit's own name travels with the line rather than being left for the reader to
    infer from a factor they cannot see. It is null when the catalogue has no packaging row to
    name, and a null name is a fact about the catalogue, not a zero.
    """
    return {
        "id": str(item.id),
        "medication_id": str(item.medication_id),
        "trade_name": medication.trade_name,
        "trade_name_ar": medication.trade_name_ar,
        "packaging_id": str(item.packaging_id),
        "packaging_name_ar": packaging.name_ar,
        "smallest_unit_name": smallest_unit_name,
        "prescribed_qty": str(item.prescribed_qty),
        "prescribed_qty_smallest": str(item.prescribed_qty_smallest),
        "dispensed_qty_smallest": str(item.dispensed_qty_smallest),
        "remaining_qty_smallest": str(item.prescribed_qty_smallest - item.dispensed_qty_smallest),
    }


async def _serialize(session: AsyncSession, p: Prescription) -> dict[str, object]:
    rows = (
        await session.execute(
            select(PrescriptionItem, Medication, MedicationPackaging)
            .join(Medication, Medication.id == PrescriptionItem.medication_id)
            .join(MedicationPackaging, MedicationPackaging.id == PrescriptionItem.packaging_id)
            .where(PrescriptionItem.prescription_id == p.id, PrescriptionItem.is_deleted.is_(False))
            .order_by(PrescriptionItem.created_at, PrescriptionItem.id)
        )
    ).all()
    # THE SMALLEST UNIT'S NAME, in one query for the whole prescription. The level column runs
    # 1=box, 2=strip, 3=tablet (models/catalog.py), so the smallest unit a product can be split
    # into is the highest level it declares - the same ordering catalog_service.smallest_unit_factor
    # uses when it converts a prescribed quantity.
    smallest: dict[uuid.UUID, str] = {}
    medication_ids = {m.id for _, m, _ in rows}
    if medication_ids:
        for medication_id, name_ar in (
            await session.execute(
                select(MedicationPackaging.medication_id, MedicationPackaging.name_ar)
                .where(
                    MedicationPackaging.medication_id.in_(medication_ids),
                    MedicationPackaging.is_deleted.is_(False),
                )
                .order_by(MedicationPackaging.medication_id, MedicationPackaging.level.desc())
            )
        ).all():
            smallest.setdefault(medication_id, name_ar)
    return {
        "id": str(p.id),
        "reference": p.reference,
        "branch_id": str(p.branch_id),
        "customer_id": str(p.customer_id) if p.customer_id else None,
        "doctor_name": p.doctor_name,
        "doctor_license_no": p.doctor_license_no,
        "prescription_date": p.prescription_date.isoformat(),
        "valid_until": p.valid_until.isoformat(),
        "notes": _decrypt_notes(p.notes_encrypted),
        # THE DERIVED STATUS: a prescription that lapsed on the calendar is expired here even
        # though no write ever set that word, because a screen that reads «قيد الانتظار» on a
        # September prescription is a wrong fact on a screen a pharmacist dispenses from.
        "status": effective_status(p),
        "created_at": p.created_at.isoformat(),
        "items": [_item_out(i, m, pk, smallest.get(m.id)) for i, m, pk in rows],
    }


async def get_prescription(session: AsyncSession, prescription_id: uuid.UUID) -> Prescription:
    p = (
        await session.execute(
            select(Prescription).where(
                Prescription.id == prescription_id, Prescription.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()
    if p is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Prescription not found.")
    return p


async def get_prescription_out(
    session: AsyncSession, prescription_id: uuid.UUID
) -> dict[str, object]:
    return await _serialize(session, await get_prescription(session, prescription_id))


class NewPrescriptionItem:
    """Plain input shape for create_prescription (avoids importing the router's
    pydantic model into the service layer)."""

    def __init__(
        self, medication_id: uuid.UUID, packaging_id: uuid.UUID, quantity: Decimal
    ) -> None:
        self.medication_id = medication_id
        self.packaging_id = packaging_id
        self.quantity = quantity


async def _smallest_unit_factor(
    session: AsyncSession, medication_id: uuid.UUID, level: int
) -> Decimal:
    """Delegates to catalog_service.smallest_unit_factor (the shared helper)."""
    return await catalog_service.smallest_unit_factor(session, medication_id, level)


async def create_prescription(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    customer_id: uuid.UUID | None,
    doctor_name: str,
    doctor_license_no: str | None,
    prescription_date: dt.date,
    notes: str | None,
    items: list[NewPrescriptionItem],
) -> Prescription:
    clean_doctor = doctor_name.strip()
    if not clean_doctor:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Doctor name is required.")
    if not items:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="At least one item is required.")

    # THE REFERENCE IS ALLOCATED, NOT DERIVED. One INSERT ... ON CONFLICT DO UPDATE ... RETURNING
    # takes the next value for this branch and local day under a row lock held until this
    # transaction ends, so two tills creating a prescription in the same instant cannot take the
    # same number - the same allocator, and the same proof, as the invoice number. insert_numbered
    # keeps the recovery the other documents have: if UNIQUE(branch_id, reference) fires anyway (a
    # restored backup, a counter row lost), the counter is moved past the rows and the insert is
    # retried once, instead of answering the counter with a conflict it cannot clear.
    valid_until = prescription_date + dt.timedelta(days=PRESCRIPTION_VALIDITY_DAYS)
    clean_license = (doctor_license_no.strip() or None) if doctor_license_no else None
    notes_payload = _encrypt_notes(notes)
    prescription: Prescription = await numbering.insert_numbered(
        session,
        branch_id=branch_id,
        doc_type=numbering.PRESCRIPTION,
        constraint="uq_prescriptions_reference",
        allocate=lambda: numbering.next_number(
            session, branch_id=branch_id, doc_type=numbering.PRESCRIPTION
        ),
        build=lambda reference: Prescription(
            branch_id=branch_id,
            customer_id=customer_id,
            doctor_name=clean_doctor,
            doctor_license_no=clean_license,
            prescription_date=prescription_date,
            # The allocated number plus a random check group: unique inside the branch, and not
            # enumerable from outside it (see _reference_check_group).
            reference=f"{reference}-{_reference_check_group()}",
            valid_until=valid_until,
            notes_encrypted=notes_payload,
            created_by=actor.id,
        ),
        conflict_message="Prescription reference collision - retry the prescription.",
    )

    for entry in items:
        if entry.quantity <= 0:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Quantity must be positive.")
        packaging = await session.get(MedicationPackaging, entry.packaging_id)
        if (
            packaging is None
            or packaging.is_deleted
            or packaging.medication_id != entry.medication_id
        ):
            raise ApiError(
                ErrorCode.VALIDATION_FAILED, 422, message="Packaging does not match medication."
            )
        factor = await _smallest_unit_factor(session, entry.medication_id, packaging.level)
        smallest = (entry.quantity * factor).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
        session.add(
            PrescriptionItem(
                branch_id=branch_id,
                prescription_id=prescription.id,
                medication_id=entry.medication_id,
                packaging_id=entry.packaging_id,
                prescribed_qty=entry.quantity,
                prescribed_qty_smallest=smallest,
                created_by=actor.id,
            )
        )
    await session.flush()
    await session.refresh(prescription)
    return prescription


async def update_prescription(
    session: AsyncSession, *, actor: User, prescription: Prescription, updates: dict[str, Any]
) -> Prescription:
    """Header-only PATCH (doctor info, notes, a manual status override such as
    'cancelled'). Items are immutable once created — see module docstring."""
    if "doctor_name" in updates:
        clean = str(updates["doctor_name"] or "").strip()
        if not clean:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Doctor name is required.")
        prescription.doctor_name = clean
    if "doctor_license_no" in updates:
        val = updates["doctor_license_no"]
        prescription.doctor_license_no = str(val).strip() or None if val else None
    if "notes" in updates:
        prescription.notes_encrypted = _encrypt_notes(updates["notes"])
    if "status" in updates and updates["status"] is not None:
        status = str(updates["status"])
        if status not in _STATUSES:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown status.")
        prescription.status = status
    prescription.updated_by = actor.id
    await session.flush()
    await session.refresh(prescription)
    return prescription


async def _register_page(
    session: AsyncSession,
    conditions: list[Any],
    *,
    skip: int,
    capped: int,
) -> tuple[list[dict[str, object]], int]:
    """One page of the register for a set of conditions, and the count of the whole filtered set.

    The count carries the same joins as the rows. A search condition names `data_subjects`, so a
    count that did not join it would refuse the query instead of counting the filtered set - and a
    count over a different FROM clause is the bug this comment exists to prevent.
    """
    total = (
        await session.execute(
            select(func.count(Prescription.id))
            .select_from(Prescription)
            .outerjoin(Customer, Customer.id == Prescription.customer_id)
            .outerjoin(DataSubject, DataSubject.id == Customer.subject_id)
            .where(*conditions)
        )
    ).scalar_one()
    # WHOSE PRESCRIPTION IT IS, AND WHETHER ANYTHING IS LEFT ON IT. The register row carried the
    # doctor, the date and the status and nothing that names the patient - a customer id is not a
    # name and the screen has no second request to turn one into the other. `remaining_lines` is the
    # count of lines with a quantity still to dispense: the fact a repeat visit turns on, and one
    # the list could not state while every line lived behind the detail sheet.
    remaining_lines = (
        select(func.count(PrescriptionItem.id))
        .where(
            PrescriptionItem.prescription_id == Prescription.id,
            PrescriptionItem.is_deleted.is_(False),
            PrescriptionItem.prescribed_qty_smallest > PrescriptionItem.dispensed_qty_smallest,
        )
        .scalar_subquery()
    )
    today = pharmacy_today()
    effective = _effective_status_column(today)
    rows = (
        await session.execute(
            select(Prescription, DataSubject.full_name, remaining_lines, effective)
            .outerjoin(Customer, Customer.id == Prescription.customer_id)
            # The name lives on the subject now, so the register reads it there.
            .outerjoin(DataSubject, DataSubject.id == Customer.subject_id)
            .where(*conditions)
            .order_by(Prescription.created_at.desc(), Prescription.id)
            .offset(max(skip, 0))
            .limit(capped)
        )
    ).all()
    return [
        {
            "id": str(p.id),
            "reference": p.reference,
            "customer_id": str(p.customer_id) if p.customer_id else None,
            "customer_name": customer_name,
            "doctor_name": p.doctor_name,
            "prescription_date": p.prescription_date.isoformat(),
            "valid_until": p.valid_until.isoformat(),
            "status": row_status,
            "remaining_lines": int(remaining or 0),
            "created_at": p.created_at.isoformat(),
        }
        for p, customer_name, remaining, row_status in rows
    ], int(total)


async def list_prescriptions(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    customer_id: uuid.UUID | None = None,
    search: str | None = None,
    status: str | None = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[dict[str, object]], int]:
    """The register, narrowed by the filters a pharmacist has in front of them.

    `search` matches the patient's name, the patient's phone and the doctor's name, in the folding
    the whole product shares (see _SEARCH_INDEX_SQL / _SEARCH_FLOOR_SQL). It NARROWS: every other
    condition, including the branch this register belongs to, still applies, so a search can never
    reach past the branch the caller asked for.

    `total` is the count of prescriptions matching the same filters as the rows, so a pager built
    from it pages the filtered register rather than the whole one.
    """
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    today = pharmacy_today()
    effective = _effective_status_column(today)
    conditions = [Prescription.branch_id == branch_id, Prescription.is_deleted.is_(False)]
    if customer_id is not None:
        conditions.append(Prescription.customer_id == customer_id)
    if status is not None:
        # THE FILTER IS THE DERIVED STATUS, NOT THE COLUMN. 'expired' is a value no write produces
        # - a prescription lapses because its date passed - so filtering the column returned an
        # empty list forever while the register showed a September prescription as pending. The
        # same expression decides the filter and the row, so 'pending' also stops listing what has
        # lapsed, and the two can never disagree about which state a prescription is in.
        conditions.append(effective == status)
    term = (search or "").strip()
    if not term:
        # A blank or whitespace-only search is not a filter. The register answers whole, which is
        # what the screen showed before the box existed.
        return await _register_page(session, conditions, skip=skip, capped=capped)

    # PASS 1: the indexed question.
    indexed = [*conditions, text(_SEARCH_INDEX_SQL).bindparams(q=term)]
    rows, total = await _register_page(session, indexed, skip=skip, capped=capped)
    if total:
        return rows, total

    # PASS 2: the floor. Only reached when the index found nothing, so the scan is paid for by a
    # search that would otherwise answer "nothing here" about a row that exists.
    floor = [*conditions, text(_SEARCH_FLOOR_SQL).bindparams(q=term)]
    return await _register_page(session, floor, skip=skip, capped=capped)


# ------------------------- resolving a prescription at the till -------------------------


#: Crockford's alphabet: the digits and letters a person can read off a printed paper without
#: confusing 1/I/l, 0/O or 5/S. The check group is drawn from it, so a reference can be typed from
#: a phone call as well as from the paper.
_REFERENCE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_REFERENCE_CHECK_LENGTH = 4


def _reference_check_group() -> str:
    """Four random characters appended to an allocated prescription number.

    A SEQUENCE IS NOT A REFERENCE (plan 4.9, decided 30 Dec 2026). `RX-20261230-0007` says out loud
    that -0006 and -0008 exist, and the till's lookup answers whether a paper is real: the whole
    register could be walked with a for-loop, one patient's name at a time. Four characters from
    this alphabet make one guess cost 32^4 = 1,048,576 tries against a number the attacker also has
    to get right, and the lookup's per-user limit (security/reference_lookup_limit) makes that
    impossible in a shift.

    THE NUMBER IS STILL ALLOCATED, not replaced: the daily counter keeps the document ordering, the
    uniqueness the allocator already guarantees, and the human habit of "the third prescription
    today". The check group is what a stranger cannot guess.
    """
    return "".join(secrets.choice(_REFERENCE_ALPHABET) for _ in range(_REFERENCE_CHECK_LENGTH))


def normalize_reference(raw: str) -> str:
    """What a person typed, as the stored form: case and stray spaces are not part of the number.

    ONLY case and whitespace are folded. Dropping the prefix, or the dashes, would make two
    different references resolve to one row - and the reference is the identity of a piece of
    paper that authorises a controlled dispense.
    """
    return " ".join(raw.split()).upper()


async def resolve_for_till(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    reference: str,
    medication_id: uuid.UUID,
    actor: User | None = None,
) -> dict[str, object]:
    """Resolve a prescription from its printed reference, for the till - and nothing more.

    WHAT THIS RETURNS IS THE WHOLE GRANT a cashier has over prescriptions: the patient's name, so
    the cashier can confirm they are holding the right paper; how many lines are still open; and
    the ONE item for the medication being sold, with the quantity left on it. A cashier may not
    list prescriptions, may not search them, and may not read a prescription's body.

    NAMING THE MEDICATION IS WHAT KEEPS THIS FROM BEING A BROWSE. The caller says which drug it is
    selling, so what comes back is "this drug is on that paper, and here is what remains of it" -
    never the doctor, the notes, or the other lines. The till needs the item id to attach the line
    and the remaining quantity to show beside it; nothing else crosses.

    THE REFUSALS ARE THE ANSWER TOO. An expired, cancelled or fully dispensed prescription, a
    medication that is not on the paper, and a line with nothing left are four different things a
    cashier must be told apart - a single "not found" would send them looking for the paper again.
    """
    wanted = normalize_reference(reference)
    if not wanted:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="A prescription reference is required."
        )
    # THE SEARCH IS LIMITED AND ON THE RECORD (plan 4.9). Every attempt counts, not only the
    # failures: what is being limited is a machine walking the register, and a machine's successful
    # lookups are as cheap to make as its wrong ones. The audit row is written for the attempt that
    # FOUND something - the disclosure is the event worth a row - and the refusals are counted by
    # the limiter rather than written, because a row per guess is a write amplifier pointed at the
    # audit chain.
    if actor is not None:
        if reference_lookup_limit.too_many(actor.id):
            raise ApiError(
                ErrorCode.RATE_LIMITED,
                429,
                message="Too many prescription lookups. Try again in a minute.",
                details={"window_seconds": reference_lookup_limit.LOOKUP_WINDOW_SECONDS},
            )
        reference_lookup_limit.record(actor.id)
    prescription = (
        await session.execute(
            select(Prescription).where(
                Prescription.branch_id == branch_id,
                Prescription.reference == wanted,
                Prescription.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if prescription is None:
        raise ApiError(
            ErrorCode.NOT_FOUND,
            404,
            message="No prescription with that reference in this branch.",
        )

    state = effective_status(prescription)
    if state not in _OPEN_STATUSES:
        raise ApiError(
            ErrorCode.PRESCRIPTION_INVALID,
            422,
            message=_CLOSED_REASON.get(state, "This prescription is no longer open."),
        )

    lines = (
        (
            await session.execute(
                select(PrescriptionItem)
                .where(
                    PrescriptionItem.prescription_id == prescription.id,
                    PrescriptionItem.medication_id == medication_id,
                    PrescriptionItem.is_deleted.is_(False),
                )
                .order_by(PrescriptionItem.created_at, PrescriptionItem.id)
            )
        )
        .scalars()
        .all()
    )
    if not lines:
        raise ApiError(
            ErrorCode.PRESCRIPTION_INVALID,
            422,
            message="That medication is not on this prescription.",
        )
    open_lines = [
        line for line in lines if line.prescribed_qty_smallest > line.dispensed_qty_smallest
    ]
    if not open_lines:
        raise ApiError(
            ErrorCode.PRESCRIPTION_EXCEEDED,
            422,
            message="Nothing is left of that medication on this prescription.",
        )
    item = open_lines[0]

    remaining_lines = (
        await session.execute(
            select(func.count(PrescriptionItem.id)).where(
                PrescriptionItem.prescription_id == prescription.id,
                PrescriptionItem.is_deleted.is_(False),
                PrescriptionItem.prescribed_qty_smallest > PrescriptionItem.dispensed_qty_smallest,
            )
        )
    ).scalar_one()

    customer_name: str | None = None
    if prescription.customer_id is not None:
        customer_name = (
            await session.execute(
                select(DataSubject.full_name)
                .join(Customer, Customer.subject_id == DataSubject.id)
                .where(Customer.id == prescription.customer_id)
            )
        ).scalar_one_or_none()

    # THE DISCLOSURE IS THE EVENT WORTH A ROW (plan 4.9). This answer carries the patient's name
    # for one named medicine, so who resolved which paper, when, for what drug and from which
    # branch is on the trail - and the row names the prescription by id and reference, never the
    # patient. A refused lookup writes nothing (see the limiter's note above); the successes are
    # what a privacy review reads.
    if actor is not None:
        await audit_service.record(
            session,
            AuditAction.PRESCRIPTION_REFERENCE_RESOLVED,
            actor=actor,
            branch_id=branch_id,
            entity_type="prescription",
            entity_id=prescription.id,
            metadata={
                "reference": prescription.reference,
                "medication_id": str(medication_id),
                "item_id": str(item.id),
                "remaining_lines": int(remaining_lines),
            },
        )
    return {
        "reference": prescription.reference,
        "prescription_id": str(prescription.id),
        "customer_name": customer_name,
        "remaining_lines": int(remaining_lines or 0),
        "item_id": str(item.id),
        "remaining_qty_smallest": str(item.prescribed_qty_smallest - item.dispensed_qty_smallest),
    }


# --------------------------- sale-flow integration (P2-M8) ---------------------------


async def get_item_for_update(session: AsyncSession, item_id: uuid.UUID) -> PrescriptionItem:
    """Row-locked read used by sales_service inside the sale transaction. Also
    validates the PARENT prescription is still open — a cancelled/expired
    prescription must block dispensing even though its items still show
    "remaining" quantity on paper (cancellation doesn't rewrite the items)."""
    item = (
        await session.execute(
            select(PrescriptionItem)
            .where(PrescriptionItem.id == item_id, PrescriptionItem.is_deleted.is_(False))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if item is None:
        raise ApiError(ErrorCode.PRESCRIPTION_INVALID, 422, message="Prescription item not found.")
    prescription = await get_prescription(session, item.prescription_id)
    if prescription.status not in _OPEN_STATUSES:
        raise ApiError(
            ErrorCode.PRESCRIPTION_INVALID, 422, message="Prescription is no longer open."
        )
    # AN EXPIRED PRESCRIPTION IS NOT OPEN, even though the column still says pending. This is the
    # server's own check, not the screen's: a September prescription dispensed in December is a
    # compliance failure whether or not the till noticed the date.
    if prescription.valid_until < pharmacy_today():
        raise ApiError(
            ErrorCode.PRESCRIPTION_INVALID, 422, message="This prescription has expired."
        )
    return item


async def recompute_status(session: AsyncSession, prescription_id: uuid.UUID) -> None:
    """Re-derive pending/partially_fulfilled/fulfilled from the items' dispensed
    totals — NO commit (called from inside the sale transaction). A prescription
    already 'cancelled'/'expired' (a manual/administrative state) is left alone."""
    prescription = await get_prescription(session, prescription_id)
    if prescription.status not in _OPEN_STATUSES:
        return
    rows = (
        await session.execute(
            select(
                PrescriptionItem.prescribed_qty_smallest, PrescriptionItem.dispensed_qty_smallest
            ).where(
                PrescriptionItem.prescription_id == prescription_id,
                PrescriptionItem.is_deleted.is_(False),
            )
        )
    ).all()
    if not rows:
        return
    all_full = all(Decimal(d) >= Decimal(p) for p, d in rows)
    any_dispensed = any(Decimal(d) > 0 for _p, d in rows)
    prescription.status = (
        "fulfilled" if all_full else ("partially_fulfilled" if any_dispensed else "pending")
    )
