"""PDPL subject rights: erasure, access, consent and the retention clock.

The rules this module is built to keep:

- ERASURE IS ANONYMISATION. A dispensing record cannot be deleted, so the person stops
  being identifiable and the record that the sale happened survives, attached to a
  reference that no longer resolves to a person.
- WHAT IS RETAINED IS COUNTED, NOT DESCRIBED. An erasure event carries, per data class, the
  number of rows kept, the basis and the end date - read from `privacy_retention_rules` at
  the moment it runs. When the lawyer answers the two open questions, the answer lands in
  that table and changes what future events record. No code change.
- THE RETENTION CLOCK CANNOT INVENT A PERIOD. A rule is either enforced with a period, or it
  carries the question it is waiting on. The sweep purges what it has a period for and says
  so about the rest.
- A COPY THAT LEAVES IS RECORDED. The access export is generated, counted and audited; the
  document itself is never stored, because a second copy of everything about a person is a
  second thing to protect.
"""

import csv
import datetime as dt
import hashlib
import io
import json
import uuid
from typing import Any

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    ControlledSubstanceLog,
    Customer,
    CustomerBranch,
    CustomerClinicalFlag,
    CustomerLedgerEntry,
    CustomerStoreCreditEntry,
    DataSubject,
    Invoice,
    LoyaltyTransaction,
    Prescription,
    PrivacyNotice,
    PrivacyRetentionRule,
    PrivacyRetentionRun,
    Return,
    ShortageItem,
    SubjectAccessExport,
    SubjectConsent,
    SubjectErasureEvent,
    SubjectErasureRequest,
    User,
)
from pharmaos_api.services import audit_service
from pharmaos_api.services.customer_service import (
    INSURANCE_CONTEXT,
    NATIONAL_ID_CONTEXT,
    _safe_decrypt,
)
from pharmaos_api.timeutil import pharmacy_today

# A person with a long history can have thousands of invoices. The export is bounded per section,
# and every bound is reported in `row_counts` so a truncated answer never looks complete.
EXPORT_SECTION_LIMIT = 2000

PURPOSES = ("processing", "marketing")
CHANNELS = ("in_person", "phone", "written", "email", "app")
GRANT_CHANNELS = ("counter", "phone", "written", "app")


# --------------------------------- subjects ---------------------------------


#: What survives an erasure in place of an allergy or a condition (plan 4.2, 30 Dec 2026).
#:
#: THE WARNING OUTLIVES THE NAME. A recorded allergy is a safety fact: a counter that hands over
#: the drug that harmed this person because the row was deleted is a worse outcome than a marker
#: that says a warning exists. So the row stays and everything that could identify the person in
#: it goes: the label becomes this marker, and severity and note are cleared. The person's name,
#: phone and national id live on `data_subjects` and are scrubbed by the same transaction, so what
#: is left is "this closed account carries a recorded allergy" with nobody attached to it.
#:
#: THE WORD IS «مسحوبة» (withdrawn), not the plan's «ممنوحة» (granted). The plan's literal text read
#: «هوية ممنوحة», which says the opposite of what the sentence means - a granted identity is the one
#: thing an erasure is not. Corrected here on review of the rendered screen (30 Dec 2026), and only
#: for rows written from now on: an erasure event already recorded keeps the words it recorded.
#:
#: The marker is a RECORD, not a screen string: it is written to the database and read back as the
#: label, in the same way a printed receipt keeps the words it was printed with. The screen renders
#: it verbatim rather than translating it, because a translated marker would read differently
#: depending on which build opened the file.
ERASED_FLAG_MARKER = {
    "allergy": "حساسية مسجَّلة — هوية مسحوبة",
    "condition": "حالة مزمنة مسجَّلة — هوية مسحوبة",
}
ERASED_FLAG_MARKER_FALLBACK = "تحذير صحي مسجَّل — هوية مسحوبة"


async def get_subject(
    session: AsyncSession,
    subject_id: uuid.UUID,
    *,
    allowed_branch_ids: frozenset[uuid.UUID] | None = None,
) -> DataSubject:
    """The person, if the caller may reach them.

    `allowed_branch_ids` is the caller's branch scope (None = unrestricted, i.e. the owner). A
    subject whose accounts sit in a branch the caller is not a member of is answered as NOT FOUND,
    the same way the branch guard answers another branch's entity by id: a 403 would confirm that
    the person exists here, which is itself a disclosure about somebody else's patient (plan 4.4).
    """
    subject = (
        await session.execute(
            select(DataSubject).where(
                DataSubject.id == subject_id, DataSubject.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()
    if subject is None:
        raise ApiError(ErrorCode.SUBJECT_NOT_FOUND, 404, message="Subject not found.")
    if allowed_branch_ids is not None:
        await ensure_subject_in_scope(
            session, subject_id=subject.id, allowed_branch_ids=allowed_branch_ids
        )
    return subject


async def subject_branch_ids(session: AsyncSession, subject_id: uuid.UUID) -> set[uuid.UUID]:
    """Every branch that holds an account for this person.

    A person can be a customer of two branches; the same person is ONE subject, so erasure and
    export are decisions about all of them at once.
    """
    rows = (
        await session.execute(
            select(CustomerBranch.branch_id)
            .join(Customer, Customer.id == CustomerBranch.customer_id)
            .where(
                Customer.subject_id == subject_id,
                CustomerBranch.is_deleted.is_(False),
            )
        )
    ).scalars()
    return set(rows)


async def ensure_subject_in_scope(
    session: AsyncSession,
    *,
    subject_id: uuid.UUID,
    allowed_branch_ids: frozenset[uuid.UUID],
) -> None:
    """Refuse a person the caller's branches do not hold at all.

    ONE SHARED BRANCH IS ENOUGH, and the two cases below are why.

    A person whose accounts sit only in branch B is branch B's patient: a manager of A is answered
    NOT FOUND, the same way the branch guard answers another branch's document, and never learns
    that the person exists (plan 4.4).

    A person whose account is ALSO in A is A's patient too. The owner creates an account visible
    to every active branch, so demanding every branch would mean nobody but the owner could ever
    erase anybody in a two-branch pharmacy - the screen the part is named for would be dead on
    arrival. And erasure does not disclose anything about branch B's records: it scrubs the one
    `data_subjects` row, which is the person rather than any branch's document.

    What it does NOT do, and this is the limit to know: an access export for a person shared
    between branches still lists every branch's invoices, because an access request is answered by
    the pharmacy as one legal entity (one licence, one database) and a partial answer is a worse
    answer than a complete one.

    A person with NO branch at all (plan 4.5: the owner's until their first sale assigns one) is
    the owner's alone.
    """
    branches = await subject_branch_ids(session, subject_id)
    if not branches:
        raise ApiError(ErrorCode.SUBJECT_NOT_FOUND, 404, message="Subject not found.")
    if not branches & allowed_branch_ids:
        raise ApiError(ErrorCode.SUBJECT_NOT_FOUND, 404, message="Subject not found.")


async def ensure_erasure_authority(
    session: AsyncSession,
    *,
    subject_id: uuid.UUID,
    allowed_branch_ids: frozenset[uuid.UUID] | None,
) -> None:
    """Erasing a person who belongs to more than one branch is not one branch's decision.

    THE LINE THE ACCESS RULE DOES NOT DRAW (decided 30 Dec 2026, on review of plan 4.4). An access
    export may answer from either branch of a shared person: it discloses, and it is answered by the
    pharmacy as one legal entity. ERASURE IS THE OTHER DIRECTION. It is irreversible, and it removes
    the record of a person the OTHER branch is still serving - so a manager who reaches one of the
    person's branches is not thereby entitled to end them everywhere.

    What it takes instead: a caller whose scope spans branches, which in this product is the owner
    (`super_admin`, scope None). The refusal NAMES that, because "permission denied" sends a manager
    to look for a checkbox that does not exist.
    """
    if allowed_branch_ids is None:
        return  # the owner: the scope already spans every branch
    branches = await subject_branch_ids(session, subject_id)
    if len(branches) <= 1:
        return
    raise ApiError(
        ErrorCode.ERASURE_NEEDS_CROSS_BRANCH_AUTHORITY,
        403,
        message=(
            "This person is a customer of more than one branch, so erasing them needs an "
            "authority that spans the branches (the owner)."
        ),
        details={
            "branches": len(branches),
            "required": "super_admin",
            "reason": "a person shared between branches cannot be erased by one branch alone",
        },
    )


async def subject_customer_ids(session: AsyncSession, subject_id: uuid.UUID) -> list[uuid.UUID]:
    """Every account row that belongs to this person, INCLUDING a soft-deleted one.

    Usually one; a second branch is two. A soft-deleted account is still a row that points at the
    person, and an access request has to answer for it: "what do you hold about me" is not
    answered by a list that silently drops the account somebody deleted from the screen (plan 4.7).
    The erasure reads the same list for the same reason - the identifiers are on the subject, and a
    deleted account left pointing at a live subject would be a reference to a person we were told
    to forget.
    """
    return list(
        (
            await session.execute(select(Customer.id).where(Customer.subject_id == subject_id))
        ).scalars()
    )


# -------------------------------- retention ---------------------------------


async def retention_rules(session: AsyncSession) -> list[PrivacyRetentionRule]:
    return list(
        (
            await session.execute(
                select(PrivacyRetentionRule)
                .where(PrivacyRetentionRule.is_deleted.is_(False))
                .order_by(PrivacyRetentionRule.code)
            )
        ).scalars()
    )


def _retained_entry(rule: PrivacyRetentionRule, rows: int, *, today: dt.date) -> dict[str, object]:
    """One line of "what we kept, and on what basis" - as the rules say it today."""
    until: str | None = None
    if rule.retention_days is not None:
        until = (today + dt.timedelta(days=rule.retention_days)).isoformat()
    return {
        "code": rule.code,
        "data_class": rule.data_class,
        "rows": rows,
        "basis": rule.basis,
        "retention_until": until,
        "legal_question": rule.legal_question,
    }


async def _count_retained(
    session: AsyncSession, *, customer_ids: list[uuid.UUID]
) -> dict[str, int]:
    """How many rows of each mandated class still reference this person."""
    if not customer_ids:
        invoices = prescriptions = returns = controlled = 0
    else:
        invoices = int(
            (
                await session.execute(
                    select(func.count(Invoice.id)).where(
                        Invoice.customer_id.in_(customer_ids), Invoice.is_deleted.is_(False)
                    )
                )
            ).scalar_one()
        )
        returns = int(
            (
                await session.execute(
                    select(func.count(Return.id)).where(
                        Return.customer_id.in_(customer_ids), Return.is_deleted.is_(False)
                    )
                )
            ).scalar_one()
        )
        prescriptions = int(
            (
                await session.execute(
                    select(func.count(Prescription.id)).where(
                        Prescription.customer_id.in_(customer_ids),
                        Prescription.is_deleted.is_(False),
                    )
                )
            ).scalar_one()
        )
        controlled = int(
            (
                await session.execute(
                    select(func.count(ControlledSubstanceLog.id)).where(
                        ControlledSubstanceLog.invoice_id.in_(
                            select(Invoice.id).where(Invoice.customer_id.in_(customer_ids))
                        )
                    )
                )
            ).scalar_one()
        )
    return {
        "dispensing_record": invoices + returns,
        "prescription_record": prescriptions,
        "controlled_substance_record": controlled,
    }


# --------------------------------- erasure ----------------------------------


async def erase_subject(
    session: AsyncSession,
    *,
    actor: User,
    subject: DataSubject,
    channel: str,
    reference: str | None = None,
    note: str | None = None,
    allowed_branch_ids: frozenset[uuid.UUID] | None = None,
) -> dict[str, object]:
    """Anonymise one person, record the request, and write the proof.

    Everything happens in the caller's transaction: a half-erased person - identifiers gone
    but no event, or an event but the name still there - is the failure this feature exists
    to prevent.
    """
    if channel not in CHANNELS:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown request channel.")
    if allowed_branch_ids is not None:
        await ensure_subject_in_scope(
            session, subject_id=subject.id, allowed_branch_ids=allowed_branch_ids
        )
        await ensure_erasure_authority(
            session, subject_id=subject.id, allowed_branch_ids=allowed_branch_ids
        )
    if subject.is_anonymised:
        raise ApiError(
            ErrorCode.SUBJECT_ALREADY_ERASED,
            409,
            message="This person's identity has already been erased.",
        )

    today = pharmacy_today()
    rules = {rule.code: rule for rule in await retention_rules(session)}
    customer_ids = await subject_customer_ids(session, subject.id)
    retained_counts = await _count_retained(session, customer_ids=customer_ids)

    name = subject.full_name
    phone = subject.phone

    # 1. The request as it arrived. It is created first so the event can point at it.
    request = SubjectErasureRequest(
        subject_id=subject.id,
        channel=channel,
        reference=reference,
        note=note,
        recorded_by=actor.id,
        status="completed",
        completed_at=dt.datetime.now(dt.UTC),
        created_by=actor.id,
    )
    session.add(request)
    await session.flush()

    # 2. Free-text copies of the identifiers, on rows that are not a record of care. Matched
    #    on the phone when there is one, and on an exact name only when there is no phone:
    #    a name alone is not a key, and blanking another patient's restock note would be a
    #    worse outcome than leaving one behind. The count is recorded either way.
    restock_blanked = 0
    if phone:
        result = await session.execute(
            update(ShortageItem)
            .where(ShortageItem.customer_phone == phone)
            .values(customer_name=None, customer_phone=None)
        )
    elif name:
        result = await session.execute(
            update(ShortageItem)
            .where(
                ShortageItem.customer_name == name,
                ShortageItem.customer_phone.is_(None),
            )
            .values(customer_name=None, customer_phone=None)
        )
    else:
        result = None
    if result is not None:
        restock_blanked = int(result.rowcount or 0)

    # 3. The person. The database refuses an `anonymised` row that still holds an identifier,
    #    so a service bug here fails the write instead of leaving half a person behind.
    scrubbed: dict[str, object] = {
        "full_name": name is not None,
        "phone": phone is not None,
        "address_line": subject.address_line is not None,
        "national_id": subject.national_id_encrypted is not None,
        "insurance_number": subject.insurance_number_encrypted is not None,
        "notes": subject.notes is not None,
        "restock_contact_rows": restock_blanked,
    }
    # 3b. Health facts recorded against the account. THE FLAG STAYS; THE PERSON IN IT GOES
    #     (plan 4.2, decided 30 Dec 2026). These rows used to be deleted outright, on the
    #     reasoning that an allergy is the most identifying thing in a patient's file. That
    #     reasoning loses the half that matters at the counter: the flag is what stops the next
    #     sale from handing over the drug that harmed this person, and a right to be forgotten
    #     does not erase a warning that prevents harm. So the row survives as a marker - kind
    #     kept, label replaced, severity and note cleared - and every identifier that could name
    #     the person (name, phone, national id, insurance number, address, notes) is scrubbed on
    #     the subject row above. What is left says "this closed account carries a recorded
    #     allergy" and nothing about who.
    clinical_rows = list(
        (
            await session.execute(
                select(CustomerClinicalFlag).where(
                    CustomerClinicalFlag.customer_id.in_(customer_ids)
                )
            )
        ).scalars()
    )
    for flag in clinical_rows:
        flag.label = ERASED_FLAG_MARKER.get(flag.kind, ERASED_FLAG_MARKER_FALLBACK)
        flag.severity = None
        flag.note = None
        flag.updated_by = actor.id
    scrubbed["clinical_flags"] = len(clinical_rows)
    scrubbed["clinical_flags_kept_as_warning"] = len(clinical_rows)
    subject.full_name = None
    subject.phone = None
    subject.address_line = None
    subject.national_id_encrypted = None
    # THE DIGEST GOES WITH THE CIPHERTEXT. Leaving it behind would keep the number findable
    # by search - the exact lookup the profile page uses - after the person asked to be
    # unfindable, and it would block nobody: the hash is a keyed digest, not the number.
    subject.national_id_lookup_hash = None
    subject.insurance_number_encrypted = None
    subject.notes = None
    subject.status = "anonymised"
    subject.anonymised_at = dt.datetime.now(dt.UTC)
    subject.updated_by = actor.id

    # 4. The account shell. Invoices, returns and prescriptions point at these rows, so they
    #    stay: a closed shell is better than a dangling reference. Credit stops, because a
    #    line of credit belongs to a person we can name.
    for customer in (
        await session.execute(select(Customer).where(Customer.id.in_(customer_ids)))
    ).scalars():
        customer.is_active = False
        customer.credit_limit = None
        customer.updated_by = actor.id

    # 5. The proof: what was kept, counted per class, with the basis the rules carry today.
    retained = [
        _retained_entry(rules[code], rows, today=today)
        for code, rows in retained_counts.items()
        if code in rules
    ]
    dispensing = rules.get("dispensing_record")
    event = SubjectErasureEvent(
        request_id=request.id,
        subject_id=subject.id,
        subject_token=subject.subject_token,
        performed_by=actor.id,
        identifiers_scrubbed=scrubbed,
        retained=retained,
        legal_basis=dispensing.basis if dispensing else None,
        legal_question=dispensing.legal_question if dispensing else None,
        retention_until=(
            today + dt.timedelta(days=dispensing.retention_days)
            if dispensing and dispensing.retention_days is not None
            else None
        ),
        note=note,
    )
    session.add(event)
    await session.flush()

    await audit_service.record(
        session,
        AuditAction.SUBJECT_ERASED,
        actor=actor,
        entity_type="data_subject",
        entity_id=subject.id,
        metadata={
            "subject_token": subject.subject_token,
            "request_id": str(request.id),
            "channel": channel,
            "identifiers_scrubbed": scrubbed,
            "retained": {entry["code"]: entry["rows"] for entry in retained},
        },
    )
    return {
        "subject_id": str(subject.id),
        "subject_token": subject.subject_token,
        "request_id": str(request.id),
        "event_id": str(event.id),
        "performed_at": event.performed_at.isoformat() if event.performed_at else None,
        "identifiers_scrubbed": scrubbed,
        "retained": retained,
        "legal_basis": event.legal_basis,
        "legal_question": event.legal_question,
        "retention_until": event.retention_until.isoformat() if event.retention_until else None,
    }


async def erasure_preview(
    session: AsyncSession,
    *,
    subject: DataSubject,
    allowed_branch_ids: frozenset[uuid.UUID] | None = None,
) -> dict[str, object]:
    """What an erasure will do, read BEFORE the button is pressed (plan 4.3).

    The screen has to say what survives before somebody commits to it, not report it afterwards:
    a pharmacist who is told "the allergy warning stays" after the fact has already promised the
    person in front of them that everything goes. So this answers the same questions the erasure
    event will answer - what is scrubbed, what is kept, on what basis, until when - from the same
    rules and the same rows, without writing anything.

    IT IS ALSO THE PREVIEW OF A REFUSAL. An already-erased person, and a person whose accounts sit
    in a branch the caller cannot reach, are refused here exactly as the erasure would refuse them,
    so the screen cannot promise an action that the button will then fail to perform.
    """
    if allowed_branch_ids is not None:
        await ensure_subject_in_scope(
            session, subject_id=subject.id, allowed_branch_ids=allowed_branch_ids
        )
        # The preview refuses exactly as the erasure would: a screen that shows the button to
        # somebody the button will refuse has taught them the wrong thing about their authority.
        await ensure_erasure_authority(
            session, subject_id=subject.id, allowed_branch_ids=allowed_branch_ids
        )
    today = pharmacy_today()
    rules = {rule.code: rule for rule in await retention_rules(session)}
    customer_ids = await subject_customer_ids(session, subject.id)
    counts = await _count_retained(session, customer_ids=customer_ids)

    clinical = 0
    if customer_ids:
        clinical = int(
            (
                await session.execute(
                    select(func.count(CustomerClinicalFlag.id)).where(
                        CustomerClinicalFlag.customer_id.in_(customer_ids)
                    )
                )
            ).scalar_one()
        )
    accounts = int(
        (
            await session.execute(
                select(func.count(Customer.id)).where(Customer.id.in_(customer_ids))
            )
        ).scalar_one()
        if customer_ids
        else 0
    )

    # The identifier list is the one the erasure scrubs, read from the row rather than described:
    # the screen shows the fields this person actually has, so an empty one is not promised as
    # "will be cleared" and a filled one cannot be missed.
    will_scrub = [
        {"field": field, "present": present}
        for field, present in (
            ("full_name", subject.full_name is not None),
            ("phone", subject.phone is not None),
            ("address_line", subject.address_line is not None),
            ("national_id", subject.national_id_encrypted is not None),
            ("insurance_number", subject.insurance_number_encrypted is not None),
            ("notes", subject.notes is not None),
        )
    ]
    will_keep = [
        _retained_entry(rules[code], rows, today=today)
        for code, rows in counts.items()
        if code in rules
    ]
    dispensing = rules.get("dispensing_record")
    return {
        "subject_token": subject.subject_token,
        "already_erased": subject.is_anonymised,
        "anonymised_at": (
            subject.anonymised_at.isoformat() if subject.anonymised_at is not None else None
        ),
        "will_scrub": will_scrub,
        "will_keep": will_keep,
        "accounts_closed": accounts,
        "clinical_flags": {
            "kept_as_warning": clinical,
            "detail_cleared": clinical,
            "marker": ERASED_FLAG_MARKER,
        },
        "legal_basis": dispensing.basis if dispensing else None,
        "legal_question": dispensing.legal_question if dispensing else None,
        "retention_until": (
            (today + dt.timedelta(days=dispensing.retention_days)).isoformat()
            if dispensing and dispensing.retention_days is not None
            else None
        ),
        "as_of": today.isoformat(),
    }


async def erasure_history(session: AsyncSession, subject_id: uuid.UUID) -> dict[str, object]:
    requests = list(
        (
            await session.execute(
                select(SubjectErasureRequest)
                .where(SubjectErasureRequest.subject_id == subject_id)
                .order_by(SubjectErasureRequest.received_at.desc(), SubjectErasureRequest.id.desc())
            )
        ).scalars()
    )
    events = list(
        (
            await session.execute(
                select(SubjectErasureEvent)
                .where(SubjectErasureEvent.subject_id == subject_id)
                .order_by(SubjectErasureEvent.performed_at.desc(), SubjectErasureEvent.id.desc())
            )
        ).scalars()
    )
    return {
        "requests": [
            {
                "id": str(r.id),
                "received_at": r.received_at.isoformat(),
                "channel": r.channel,
                "reference": r.reference,
                "note": r.note,
                "status": r.status,
                "completed_at": r.completed_at.isoformat() if r.completed_at else None,
            }
            for r in requests
        ],
        "events": [
            {
                "id": str(e.id),
                "request_id": str(e.request_id),
                "subject_token": e.subject_token,
                "performed_at": e.performed_at.isoformat(),
                "performed_by": str(e.performed_by) if e.performed_by else None,
                "identifiers_scrubbed": e.identifiers_scrubbed,
                "retained": e.retained,
                "legal_basis": e.legal_basis,
                "legal_question": e.legal_question,
                "retention_until": e.retention_until.isoformat() if e.retention_until else None,
            }
            for e in events
        ],
    }


# --------------------------------- consent ----------------------------------


async def list_consents(session: AsyncSession, subject_id: uuid.UUID) -> list[dict[str, object]]:
    rows = list(
        (
            await session.execute(
                select(SubjectConsent)
                .where(
                    SubjectConsent.subject_id == subject_id,
                    SubjectConsent.is_deleted.is_(False),
                )
                .order_by(SubjectConsent.granted_at.desc(), SubjectConsent.id.desc())
            )
        ).scalars()
    )
    return [
        {
            "id": str(c.id),
            "purpose": c.purpose,
            "notice_code": c.notice_code,
            "notice_version": c.notice_version,
            "granted_at": c.granted_at.isoformat(),
            "granted_via": c.granted_via,
            "recorded_by": str(c.recorded_by) if c.recorded_by else None,
            "evidence_ref": c.evidence_ref,
            "withdrawn_at": c.withdrawn_at.isoformat() if c.withdrawn_at else None,
            "withdrawal_reason": c.withdrawal_reason,
            "live": c.withdrawn_at is None,
        }
        for c in rows
    ]


async def record_consent(
    session: AsyncSession,
    *,
    actor: User,
    subject: DataSubject,
    purpose: str,
    notice_code: str,
    notice_version: int,
    granted_via: str,
    evidence_ref: str | None = None,
) -> dict[str, object]:
    if purpose not in PURPOSES:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown consent purpose.")
    if granted_via not in GRANT_CHANNELS:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown consent channel.")
    if subject.is_anonymised:
        raise ApiError(
            ErrorCode.SUBJECT_ALREADY_ERASED,
            409,
            message="This person's identity was erased; there is nobody to consent.",
        )
    notice = (
        await session.execute(
            select(PrivacyNotice).where(
                PrivacyNotice.code == notice_code, PrivacyNotice.version == notice_version
            )
        )
    ).scalar_one_or_none()
    if notice is None:
        raise ApiError(
            ErrorCode.NOTICE_VERSION_UNKNOWN,
            422,
            message="Unknown notice version.",
        )
    live = (
        await session.execute(
            select(SubjectConsent).where(
                SubjectConsent.subject_id == subject.id,
                SubjectConsent.purpose == purpose,
                SubjectConsent.withdrawn_at.is_(None),
                SubjectConsent.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if live is not None:
        # Not a silent update: the consent already on file names the notice version the person
        # actually accepted, and overwriting it would rewrite history. Withdraw, then record.
        raise ApiError(
            ErrorCode.CONSENT_ALREADY_RECORDED,
            409,
            message="A live consent for this purpose is already recorded.",
        )
    consent = SubjectConsent(
        subject_id=subject.id,
        notice_code=notice_code,
        notice_version=notice_version,
        purpose=purpose,
        granted_via=granted_via,
        recorded_by=actor.id,
        evidence_ref=evidence_ref,
        created_by=actor.id,
    )
    session.add(consent)
    await session.flush()
    await audit_service.record(
        session,
        AuditAction.SUBJECT_CONSENT_RECORDED,
        actor=actor,
        entity_type="data_subject",
        entity_id=subject.id,
        metadata={
            "subject_token": subject.subject_token,
            "purpose": purpose,
            "notice_code": notice_code,
            "notice_version": notice_version,
        },
    )
    return {
        "id": str(consent.id),
        "purpose": purpose,
        "notice_code": notice_code,
        "notice_version": notice_version,
        "granted_at": consent.granted_at.isoformat(),
        "granted_via": granted_via,
    }


async def withdraw_consent(
    session: AsyncSession,
    *,
    actor: User,
    subject: DataSubject,
    purpose: str,
    reason: str,
) -> dict[str, object]:
    if not reason.strip():
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="A withdrawal needs a reason.")
    live = (
        await session.execute(
            select(SubjectConsent).where(
                SubjectConsent.subject_id == subject.id,
                SubjectConsent.purpose == purpose,
                SubjectConsent.withdrawn_at.is_(None),
                SubjectConsent.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if live is None:
        raise ApiError(
            ErrorCode.CONSENT_NOT_FOUND,
            404,
            message="No live consent for this purpose.",
        )
    live.withdrawn_at = dt.datetime.now(dt.UTC)
    live.withdrawn_by = actor.id
    live.withdrawal_reason = reason.strip()
    live.updated_by = actor.id
    await session.flush()
    await audit_service.record(
        session,
        AuditAction.SUBJECT_CONSENT_WITHDRAWN,
        actor=actor,
        entity_type="data_subject",
        entity_id=subject.id,
        metadata={
            "subject_token": subject.subject_token,
            "purpose": purpose,
            "reason": live.withdrawal_reason,
        },
    )
    return {
        "id": str(live.id),
        "purpose": purpose,
        "withdrawn_at": live.withdrawn_at.isoformat() if live.withdrawn_at else None,
        "reason": live.withdrawal_reason,
    }


async def notices(session: AsyncSession) -> list[dict[str, object]]:
    rows = list(
        (
            await session.execute(
                select(PrivacyNotice).order_by(PrivacyNotice.code, PrivacyNotice.version.desc())
            )
        ).scalars()
    )
    return [
        {
            "code": n.code,
            "version": n.version,
            "summary": n.summary,
            "body_ar": n.body_ar,
            "body_en": n.body_en,
            "effective_from": n.effective_from.isoformat(),
        }
        for n in rows
    ]


# ------------------------------- access export -------------------------------


async def _rows(session: AsyncSession, stmt: Any, limit: int = EXPORT_SECTION_LIMIT) -> list[Any]:
    return list((await session.execute(stmt.limit(limit))).scalars())


async def build_access_export(session: AsyncSession, *, subject: DataSubject) -> dict[str, object]:
    """Everything the pharmacy holds about one person, in one document.

    The identifiers are decrypted here because this IS the authorized read: it is the answer
    to "what do you hold about me", and it goes to the person it describes.
    """
    customer_ids = await subject_customer_ids(session, subject.id)
    today = pharmacy_today()
    counts: dict[str, object] = {}

    accounts = (
        [
            {
                "id": str(c.id),
                "loyalty_points": int(c.loyalty_points),
                "credit_limit": str(c.credit_limit) if c.credit_limit is not None else None,
                "is_active": c.is_active,
                # A SOFT-DELETED ACCOUNT IS STILL HELD DATA (plan 4.7). It was left out of this
                # answer entirely, so a person who asked what the pharmacy holds about them was
                # told less than the truth by exactly the rows somebody had removed from a screen.
                "is_deleted": bool(c.is_deleted),
                "created_at": c.created_at.isoformat(),
                "branch_ids": [
                    str(b)
                    for b in (
                        await session.execute(
                            select(CustomerBranch.branch_id).where(
                                CustomerBranch.customer_id == c.id,
                                CustomerBranch.is_deleted.is_(False),
                            )
                        )
                    ).scalars()
                ],
            }
            for c in (await session.execute(select(Customer).where(Customer.id.in_(customer_ids))))
            .scalars()
            .all()
        ]
        if customer_ids
        else []
    )

    invoices = (
        await _rows(
            session,
            select(Invoice)
            .where(Invoice.customer_id.in_(customer_ids), Invoice.is_deleted.is_(False))
            .order_by(Invoice.created_at.desc(), Invoice.id.desc()),
        )
        if customer_ids
        else []
    )
    returns = (
        await _rows(
            session,
            select(Return)
            .where(Return.customer_id.in_(customer_ids), Return.is_deleted.is_(False))
            .order_by(Return.created_at.desc(), Return.id.desc()),
        )
        if customer_ids
        else []
    )
    prescriptions = (
        await _rows(
            session,
            select(Prescription)
            .where(Prescription.customer_id.in_(customer_ids), Prescription.is_deleted.is_(False))
            .order_by(Prescription.prescription_date.desc(), Prescription.id.desc()),
        )
        if customer_ids
        else []
    )
    controlled = (
        await _rows(
            session,
            select(ControlledSubstanceLog)
            .where(
                ControlledSubstanceLog.invoice_id.in_(
                    select(Invoice.id).where(Invoice.customer_id.in_(customer_ids))
                )
            )
            .order_by(ControlledSubstanceLog.created_at.desc(), ControlledSubstanceLog.id.desc()),
        )
        if customer_ids
        else []
    )
    loyalty = (
        await _rows(
            session,
            select(LoyaltyTransaction)
            .where(LoyaltyTransaction.customer_id.in_(customer_ids))
            .order_by(LoyaltyTransaction.created_at.desc(), LoyaltyTransaction.id.desc()),
        )
        if customer_ids
        else []
    )
    store_credit = (
        await _rows(
            session,
            select(CustomerStoreCreditEntry)
            .where(CustomerStoreCreditEntry.customer_id.in_(customer_ids))
            .order_by(
                CustomerStoreCreditEntry.created_at.desc(),
                CustomerStoreCreditEntry.id.desc(),
            ),
        )
        if customer_ids
        else []
    )
    receivables = (
        await _rows(
            session,
            select(CustomerLedgerEntry)
            .where(CustomerLedgerEntry.customer_id.in_(customer_ids))
            .order_by(CustomerLedgerEntry.created_at.desc(), CustomerLedgerEntry.id.desc()),
        )
        if customer_ids
        else []
    )
    # Restock requests are matched on the identifier itself: they are free text, and the phone
    # is the key when there is one.
    restock: list[ShortageItem] = []
    if subject.phone:
        restock = await _rows(
            session,
            select(ShortageItem)
            .where(ShortageItem.customer_phone == subject.phone)
            .order_by(ShortageItem.last_asked_at.desc().nullslast()),
        )
    # The clinical record is held data like any other: an allergy the pharmacy still acts on is
    # part of what it holds, so the access answer lists it. After an erasure the label is the
    # warning marker and the detail is gone, which is what the export then says.
    clinical = (
        await _rows(
            session,
            select(CustomerClinicalFlag).where(CustomerClinicalFlag.customer_id.in_(customer_ids))
            # id is the tiebreak: created_at is a timestamp and two flags written in one request
            # can share it (test_order_totality named this line).
            .order_by(
                CustomerClinicalFlag.kind, CustomerClinicalFlag.created_at, CustomerClinicalFlag.id
            ),
        )
        if customer_ids
        else []
    )

    counts = {
        "accounts": len(accounts),
        "invoices": len(invoices),
        "returns": len(returns),
        "prescriptions": len(prescriptions),
        "controlled_substances": len(controlled),
        "loyalty_entries": len(loyalty),
        "store_credit_entries": len(store_credit),
        "receivable_entries": len(receivables),
        "restock_requests": len(restock),
        "clinical_flags": len(clinical),
    }
    truncated = [name for name, n in counts.items() if int(n) >= EXPORT_SECTION_LIMIT]

    consents = await list_consents(session, subject.id)
    erasure = await erasure_history(session, subject.id)

    return {
        "generated_at": dt.datetime.now(dt.UTC).isoformat(),
        "subject": {
            "subject_token": subject.subject_token,
            "name": subject.full_name,
            "phone": subject.phone,
            "address_line": subject.address_line,
            "national_id": _safe_decrypt(
                subject.national_id_encrypted, context=NATIONAL_ID_CONTEXT
            ),
            "insurance_number": _safe_decrypt(
                subject.insurance_number_encrypted, context=INSURANCE_CONTEXT
            ),
            "notes": subject.notes,
            "status": subject.status,
            "anonymised_at": subject.anonymised_at.isoformat() if subject.anonymised_at else None,
            "known_since": subject.created_at.isoformat(),
        },
        "accounts": accounts,
        "invoices": [
            {
                "invoice_number": i.invoice_number,
                "created_at": i.created_at.isoformat(),
                "total": str(i.total),
                "currency_code": i.currency_code,
                "status": i.status,
            }
            for i in invoices
        ],
        "returns": [
            {
                "return_number": r.return_number,
                "created_at": r.created_at.isoformat(),
                "total": str(r.total),
                "refund_method": r.refund_method,
                "reason": r.reason,
            }
            for r in returns
        ],
        "prescriptions": [
            {
                "date": p.prescription_date.isoformat(),
                "doctor_name": p.doctor_name,
                "doctor_license_no": p.doctor_license_no,
                "status": p.status,
            }
            for p in prescriptions
        ],
        "controlled_substances": [
            {
                "dispensed_at": c.created_at.isoformat(),
                "invoice_id": str(c.invoice_id) if c.invoice_id else None,
                "medication_id": str(c.medication_id),
                "quantity_dispensed": str(c.quantity_dispensed),
            }
            for c in controlled
        ],
        "loyalty_entries": [
            {
                "created_at": entry.created_at.isoformat(),
                "points_delta": int(entry.points_delta),
                "txn_type": entry.txn_type,
                "reason": entry.reason,
            }
            for entry in loyalty
        ],
        "store_credit_entries": [
            {
                "created_at": e.created_at.isoformat(),
                "entry_type": e.entry_type,
                "amount": str(e.amount),
            }
            for e in store_credit
        ],
        "receivable_entries": [
            {
                "created_at": e.created_at.isoformat(),
                "entry_type": e.entry_type,
                "amount": str(e.amount),
                "method": e.method,
            }
            for e in receivables
        ],
        "restock_requests": [
            {
                "asked_at": s.last_asked_at.isoformat() if s.last_asked_at else None,
                "name_text": s.name_text,
                "status": s.status,
            }
            for s in restock
        ],
        "clinical_flags": [
            {
                "kind": f.kind,
                "label": f.label,
                "severity": f.severity,
                "note": f.note,
                "created_at": f.created_at.isoformat(),
            }
            for f in clinical
        ],
        "consents": consents,
        "erasure": erasure,
        "retention": [
            _retained_entry(rule, 0, today=today) for rule in await retention_rules(session)
        ],
        "truncated_sections": truncated,
        "note": (
            "This is everything the pharmacy holds that is linked to this person. Rows kept "
            "under a legal duty are listed with the basis the pharmacy has recorded; where no "
            "basis has been decided, the open question is named instead."
        ),
    }


def export_as_csv(document: dict[str, object]) -> str:
    """The same answer as a sheet a pharmacist can print and hand over.

    One row per field, so nothing has to be read out of a nested structure by hand: section,
    item, field, value.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["section", "item", "field", "value"])

    def _flat(value: object) -> str:
        if value is None:
            return ""
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False, default=str)
        return str(value)

    for key, value in dict(document).items():
        if isinstance(value, list):
            for index, row in enumerate(value, start=1):
                label = f"{index}"
                if isinstance(row, dict):
                    for field_name, field_value in row.items():
                        writer.writerow([key, label, str(field_name), _flat(field_value)])
                else:
                    writer.writerow([key, label, "", _flat(row)])
        elif isinstance(value, dict):
            for field_name, field_value in value.items():
                writer.writerow([key, "", str(field_name), _flat(field_value)])
        else:
            writer.writerow([key, "", "", _flat(value)])
    return buffer.getvalue()


async def record_export(
    session: AsyncSession,
    *,
    actor: User,
    subject: DataSubject,
    document: dict[str, object],
    export_format: str,
    payload: bytes,
) -> dict[str, object]:
    row = SubjectAccessExport(
        subject_id=subject.id,
        format=export_format,
        produced_by=actor.id,
        row_counts={k: v for k, v in document.items() if isinstance(v, list)}
        | {"truncated_sections": document.get("truncated_sections", [])},
        byte_size=len(payload),
    )
    session.add(row)
    await session.flush()
    await audit_service.record(
        session,
        AuditAction.SUBJECT_DATA_EXPORTED,
        actor=actor,
        entity_type="data_subject",
        entity_id=subject.id,
        metadata={
            "subject_token": subject.subject_token,
            "format": export_format,
            "byte_size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        },
    )
    return {
        "id": str(row.id),
        "byte_size": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }


# ------------------------------ retention sweep ------------------------------


async def retention_status(session: AsyncSession) -> dict[str, object]:
    """Every rule, what is due now, and when each last ran."""
    rules = await retention_rules(session)
    today = pharmacy_today()
    out: list[dict[str, object]] = []
    for rule in rules:
        due = 0
        if rule.enforced and rule.retention_days is not None:
            cutoff = dt.datetime.now(dt.UTC) - dt.timedelta(days=rule.retention_days)
            if rule.enforced_by == "blank_columns":
                due = int(
                    (
                        await session.execute(
                            select(func.count(ShortageItem.id)).where(
                                ShortageItem.created_at < cutoff,
                                ShortageItem.updated_at < cutoff,
                                (ShortageItem.customer_name.is_not(None))
                                | (ShortageItem.customer_phone.is_not(None)),
                            )
                        )
                    ).scalar_one()
                )
            elif rule.enforced_by == "delete_rows":
                due = int(
                    (
                        await session.execute(
                            select(func.count(SubjectAccessExport.id)).where(
                                SubjectAccessExport.produced_at < cutoff
                            )
                        )
                    ).scalar_one()
                )
        last = (
            await session.execute(
                select(PrivacyRetentionRun)
                .where(PrivacyRetentionRun.rule_code == rule.code)
                .order_by(PrivacyRetentionRun.ran_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        out.append(
            {
                "code": rule.code,
                "data_class": rule.data_class,
                "description": rule.description,
                "retention_days": rule.retention_days,
                "basis": rule.basis,
                "legal_question": rule.legal_question,
                "enforced": rule.enforced,
                "enforced_by": rule.enforced_by,
                "due_now": due,
                "last_run_at": last.ran_at.isoformat() if last else None,
                "last_purged": last.rows_purged if last else None,
                "ends_at": (
                    (today + dt.timedelta(days=rule.retention_days)).isoformat()
                    if rule.retention_days is not None
                    else None
                ),
            }
        )
    return {"rules": out, "as_of": today.isoformat()}


async def run_retention_sweep(
    session: AsyncSession,
    *,
    trigger: str,
    actor: User | None = None,
) -> dict[str, object]:
    """Purge what the rules give a period for. Never what they do not.

    Runs on boot and on demand. A rule with no period is skipped and reported as skipped -
    "no end date, open legal question" - rather than treated as "keep forever" or, worse,
    as a period the code invented.
    """
    if trigger not in ("boot", "manual"):
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown trigger.")
    # TWO SWEEPS MUST NOT RACE EACH OTHER. Boot and a manual run can overlap on a device that
    # is starting while somebody presses the button. The advisory lock is transaction-scoped,
    # so it is released when this sweep commits or rolls back - never left behind by a crash.
    # The second caller is told it was skipped rather than queued: a sweep that waits behind
    # another sweep has nothing to add.
    got_lock = (
        await session.execute(
            text("SELECT pg_try_advisory_xact_lock(hashtext('pharmaos.privacy.retention'))")
        )
    ).scalar_one()
    if not got_lock:
        return {
            "trigger": trigger,
            "rows_purged": 0,
            "skipped": True,
            "reason": "another retention sweep is running",
            "rules": [],
        }
    rules = await retention_rules(session)
    results: list[dict[str, object]] = []
    purged_total = 0
    for rule in rules:
        if not rule.enforced or rule.retention_days is None or rule.enforced_by is None:
            reason = (
                "no retention period has been decided" if rule.legal_question else "not enforced"
            )
            results.append({"code": rule.code, "purged": 0, "skipped": True, "reason": reason})
            # A SKIPPED RULE STILL LEAVES A ROW. "We looked and there is no period to apply"
            # is a different fact from "this rule was never reached", and a sweep whose record
            # only contains the rules that did something cannot tell the two apart. The row
            # carries the reason, so the question that keeps the rule waiting is readable from
            # the table rather than from a document.
            session.add(
                PrivacyRetentionRun(
                    rule_code=rule.code,
                    trigger=trigger,
                    rows_purged=0,
                    detail={"skipped": True, "reason": reason, "enforced_by": None},
                    actor_user_id=actor.id if actor is not None else None,
                )
            )
            continue
        cutoff = dt.datetime.now(dt.UTC) - dt.timedelta(days=rule.retention_days)
        purged = 0
        if rule.enforced_by == "blank_columns":
            result = await session.execute(
                update(ShortageItem)
                .where(
                    ShortageItem.created_at < cutoff,
                    # NOTHING TOUCHED SINCE THE PERIOD EXPIRED. A pharmacist who opened this
                    # restock row this morning and re-entered a phone number keeps it: the
                    # sweep is clearing abandoned contact details, not racing the counter.
                    ShortageItem.updated_at < cutoff,
                    (ShortageItem.customer_name.is_not(None))
                    | (ShortageItem.customer_phone.is_not(None)),
                )
                .values(customer_name=None, customer_phone=None)
            )
            purged = int(result.rowcount or 0)
        elif rule.enforced_by == "delete_rows":
            result = await session.execute(
                delete(SubjectAccessExport).where(SubjectAccessExport.produced_at < cutoff)
            )
            purged = int(result.rowcount or 0)
        session.add(
            PrivacyRetentionRun(
                rule_code=rule.code,
                trigger=trigger,
                rows_purged=purged,
                detail={"cutoff": cutoff.isoformat(), "enforced_by": rule.enforced_by},
                actor_user_id=actor.id if actor is not None else None,
            )
        )
        purged_total += purged
        results.append({"code": rule.code, "purged": purged, "skipped": False})
    if purged_total:
        await audit_service.record(
            session,
            AuditAction.RETENTION_PURGED,
            actor=actor,
            entity_type="privacy_retention",
            metadata={"trigger": trigger, "rows_purged": purged_total, "rules": results},
        )
    await session.flush()
    return {"trigger": trigger, "rows_purged": purged_total, "rules": results}
