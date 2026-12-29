"""Customer service (P2-M5) — service-layer boundary for encrypted customer PII
(national_id, insurance_number) and the minimal loyalty ledger.

CLAUDE.md rules:
- Encryption happens HERE before write; decryption only on authorized reads.
- name + phone are PLAINTEXT (the pharmacy's primary search/lookup keys).
- Loyalty is ledger-first: loyalty_transactions is the append-only truth;
  customers.loyalty_points is the derived balance, moved in the SAME transaction
  as each ledger row (same discipline as batches vs branch_inventory).
"""

import hashlib
import hmac
import logging
import uuid
from collections.abc import Collection
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import case, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    Branch,
    Customer,
    CustomerBranch,
    CustomerClinicalFlag,
    CustomerLedgerEntry,
    DataSubject,
    Invoice,
    LoyaltyTransaction,
    User,
)
from pharmaos_api.money import to_piastre
from pharmaos_api.security import keystore
from pharmaos_api.security.crypto import DecryptionError, decrypt_field, encrypt_field
from pharmaos_api.services import audit_service

logger = logging.getLogger(__name__)

MAX_PAGE_SIZE = 100
NATIONAL_ID_CONTEXT = "customers.national_id"
INSURANCE_CONTEXT = "customers.insurance_number"
#: Domain separation for the lookup digest: a value hashed under this label can never collide
#: with the same value hashed for another purpose, and the digest cannot be reversed into the
#: number without the device key.
NATIONAL_ID_LOOKUP_LABEL = b"customers.national_id.lookup.v1"
#: How much of a customer's history the profile page asks for in one read. The page is a
#: glance, not an archive: the invoice screen and the reports carry the full record, and a
#: response that grows with a ten-year customer is a response that eventually times out at
#: the counter.
PROFILE_SECTION_LIMIT = 100
# Minimal loyalty scheme. EARN: 1 point per whole currency unit of the invoice total.
LOYALTY_POINTS_PER_UNIT = 1
# REDEEM: this many points are worth 1 currency unit of discount (10 pts = 1 EGP).
# Deliberately separate from the earn rate above.
LOYALTY_POINTS_PER_CURRENCY = 10


def discount_for_points(points: int) -> Decimal:
    """Currency value of redeeming `points` (points / LOYALTY_POINTS_PER_CURRENCY)."""
    return (Decimal(points) / Decimal(LOYALTY_POINTS_PER_CURRENCY)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def points_for_amount(total: Decimal) -> int:
    """Points earned for a sale total — floor(total) x rate (minimal scheme)."""
    return int(total) * LOYALTY_POINTS_PER_UNIT


# --------------------------------- PII crypto ---------------------------------


def _encrypt(value: str | None, *, context: str) -> bytes | None:
    clean = value.strip() if value else ""
    return encrypt_field(clean, context=context) if clean else None


def _safe_decrypt(payload: bytes | None, *, context: str) -> str | None:
    """Decrypt for an authorized read; never raises (a key-rotation-orphaned row
    returns None and is logged, so one bad row can't 500 a detail response)."""
    if payload is None:
        return None
    try:
        return decrypt_field(bytes(payload), context=context)
    except DecryptionError:
        logger.warning("customer PII decrypt failed for context=%s", context)
        return None


# ------------------------------- serialization -------------------------------


def summary(c: Customer) -> dict[str, object]:
    """List view — the identifiers come from the subject, the account facts from here.

    `name` and `phone` keep their keys and their meaning, so every screen and every client
    that already reads them keeps working; what changed is where they are stored.

    `is_anonymised` is the one new fact a caller needs: an erased person has no name to
    show, and a screen that printed an empty string instead of a placeholder would look like
    a broken row rather than a person who asked to be forgotten.
    """
    subject = c.subject
    return {
        "id": str(c.id),
        "subject_id": str(subject.id),
        "name": subject.full_name,
        "phone": subject.phone,
        "loyalty_points": int(c.loyalty_points),
        "is_active": c.is_active,
        "is_anonymised": subject.is_anonymised,
        "has_national_id": subject.national_id_encrypted is not None,
        "has_insurance_number": subject.insurance_number_encrypted is not None,
    }


def detail(
    c: Customer, *, reveal_pii: bool = False, may_reveal: bool | None = None
) -> dict[str, object]:
    """Single-customer read. The two identifiers are decrypted ONLY when asked.

    THE RECORD IS DEVICE-WIDE; THE IDENTIFIERS ARE NOT. A patient walks into whichever branch
    is open, so the account and its history are readable across branches - that is the product
    rule and the list route already follows it. A national ID and an insurance number are the
    two fields that turn a name into a person, and a cashier serving a queue has no reason to
    hold them. When the caller does not hold `customers.identifiers.view` the values are not
    decrypted at all, and the response says so with `identifiers_withheld` rather than leaving
    a blank that reads as missing data.

    `identifiers_withheld` says THIS CALLER CANNOT REVEAL - a fact about the person asking, not
    about this response. It used to mean "not decrypted for this read", which was the same thing
    while a read could reveal. Now that a reveal is its own call, the flag has to be true for a
    cashier on every route that returns a customer, or it states the opposite of the truth to the
    people the permission exists to protect.
    """
    subject = c.subject
    out: dict[str, object] = {
        **summary(c),
        "national_id": None,
        "insurance_number": None,
        "identifiers_withheld": not (reveal_pii if may_reveal is None else may_reveal),
        "notes": subject.notes,
        "created_at": c.created_at.isoformat(),
        # The version this read saw, so the form can say which copy it edited (see
        # update_customer). A record that changes under two people is the failure this prevents.
        "sync_version": int(c.sync_version),
    }
    if reveal_pii:
        out["national_id"] = _safe_decrypt(
            subject.national_id_encrypted, context=NATIONAL_ID_CONTEXT
        )
        out["insurance_number"] = _safe_decrypt(
            subject.insurance_number_encrypted, context=INSURANCE_CONTEXT
        )
    return out


async def record_identifier_reveal(
    session: AsyncSession,
    *,
    actor: User,
    customer: Customer,
    ip_address: str | None,
    surface: str,
    fields: list[str] | None = None,
) -> None:
    """Who looked at this person's identifiers, when, and from where.

    A reveal that leaves no trace is indistinguishable from a reveal that never happened, and
    the two identifiers are the ones a support call or a complaint will ask about. The audit row
    records the surface (which route) and the device address, never the number itself.
    """
    await audit_service.record(
        session,
        AuditAction.CUSTOMER_IDENTIFIERS_REVEALED,
        actor=actor,
        branch_id=None,
        entity_type="customer",
        entity_id=customer.id,
        ip_address=ip_address,
        metadata={"surface": surface, "fields": fields or []},
    )


async def record_identifier_reveal_refusal(
    *,
    actor: User,
    customer: Customer,
    ip_address: str | None,
    reason: str,
) -> None:
    """A reveal that was asked for and refused, with why. The reason is a code, not prose.

    record_independent, not record: the caller raises immediately after this, so the request's
    transaction rolls back and a row written inside it would be a refusal nobody can find. This is
    the same primitive every permission denial uses (deps.py:198), for the same reason.
    """
    await audit_service.record_independent(
        AuditAction.CUSTOMER_IDENTIFIERS_REVEAL_REFUSED,
        actor=actor,
        branch_id=None,
        entity_type="customer",
        entity_id=customer.id,
        ip_address=ip_address,
        metadata={"surface": "customer_identifiers_reveal", "reason": reason},
    )


# ------------------------------- CRUD --------------------------------


async def get_customer(session: AsyncSession, customer_id: uuid.UUID) -> Customer:
    c = (
        await session.execute(
            select(Customer).where(Customer.id == customer_id, Customer.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if c is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Customer not found.")
    return c


async def create_customer(
    session: AsyncSession,
    *,
    actor: User,
    name: str,
    phone: str | None = None,
    national_id: str | None = None,
    insurance_number: str | None = None,
    notes: str | None = None,
    branch_ids: Collection[uuid.UUID] | None = None,
    acknowledge_duplicate: bool = False,
) -> Customer:
    clean_name = name.strip()
    if not clean_name:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Customer name is required.")
    # A WRITE MAY PROVISION THE KEY; A READ MAY NOT. This is the one place a customer record
    # is created, so it is the one place a device with no field key is allowed to make one -
    # before the duplicate check below, which reads the digest space and must never create it.
    keystore.ensure_encryption_key()
    # THE SAME PERSON TWICE IS A LEDGER SPLIT IN HALF. The loyalty balance, the credit
    # position and the medicine history all hang off one account; a second account for the
    # same phone number quietly halves every one of them. The check runs before the write,
    # and the screen asks the person at the counter rather than the database refusing a
    # walk-in whose number a sibling already used.
    duplicates = await find_duplicates(session, phone=phone, national_id=national_id)
    if duplicates and not acknowledge_duplicate:
        raise ApiError(
            ErrorCode.CUSTOMER_DUPLICATE,
            409,
            message="A customer with this phone or national ID already exists.",
            details={"candidates": duplicates},
        )
    # The person first, then the account that points at them. Two rows in one transaction:
    # a customer without a subject is a row the database now refuses (subject_id NOT NULL).
    subject = DataSubject(
        full_name=clean_name,
        phone=(phone.strip() or None) if phone else None,
        national_id_encrypted=_encrypt(national_id, context=NATIONAL_ID_CONTEXT),
        national_id_lookup_hash=national_id_lookup_hash(national_id),
        insurance_number_encrypted=_encrypt(insurance_number, context=INSURANCE_CONTEXT),
        notes=(notes.strip() or None) if notes else None,
        created_by=actor.id,
    )
    session.add(subject)
    await session.flush()
    # The relationship is assigned, not just the id: `session.refresh` below expires it, and a
    # lazy load inside an async request is a MissingGreenlet at the worst possible moment - the
    # response that reads the name back to the pharmacist who just typed it.
    customer = Customer(subject=subject, created_by=actor.id)
    session.add(customer)
    await session.flush()
    if branch_ids:
        await session.execute(
            pg_insert(CustomerBranch)
            .values(
                [
                    {
                        "customer_id": customer.id,
                        "branch_id": branch_id,
                        "created_by": actor.id,
                    }
                    for branch_id in branch_ids
                ]
            )
            .on_conflict_do_nothing(index_elements=["customer_id", "branch_id"])
        )
    await session.flush()
    await session.refresh(customer)
    customer.subject = subject
    # A CUSTOMER RECORD IS A PDPL RECORD. "Who added this person, and when" has to be answerable
    # without reading the audit of some other action, so the creation writes its own row.
    await audit_service.record(
        session,
        AuditAction.CUSTOMER_CREATED,
        actor=actor,
        entity_type="customer",
        entity_id=customer.id,
        metadata={"has_phone": bool(subject.phone), "has_national_id": bool(national_id)},
    )
    if duplicates and acknowledge_duplicate:
        # THE DECISION IS THE RECORD. A duplicate that costs a pharmacy money costs it because
        # nobody can tell afterwards whether the second account was deliberate or careless.
        # Creating over a warning writes its own auditable row, naming the candidates the person
        # chose to overrule and which key matched - so a manager can answer "who split this
        # patient in two, and did they see the warning" without reading a JSON blob out of the
        # creation row.
        await audit_service.record(
            session,
            AuditAction.CUSTOMER_DUPLICATE_OVERRIDDEN,
            actor=actor,
            entity_type="customer",
            entity_id=customer.id,
            metadata={
                "candidate_ids": [str(d["id"]) for d in duplicates],
                "matched_on": sorted({m for d in duplicates for m in d.get("matched_on", [])}),
            },
        )
    return customer


async def update_customer(
    session: AsyncSession, *, actor: User, customer: Customer, updates: dict[str, Any]
) -> Customer:
    """Apply only the fields present in `updates` (PATCH semantics). PII fields
    are re-encrypted; an empty/None value clears the field."""
    subject = customer.subject
    # OPTIMISTIC CONCURRENCY. Two people at one counter editing the same record used to resolve
    # last-write-wins, silently: the second save wins and the first person's correction is gone
    # with no sign it ever existed. The caller states the version it read; if the row has moved
    # on, the write is refused and the screen reloads rather than overwriting.
    expected = updates.pop("expected_sync_version", None)
    if expected is not None and int(expected) != int(customer.sync_version):
        raise ApiError(
            ErrorCode.CUSTOMER_STALE,
            409,
            message=(
                "This customer was changed by someone else while this form was open. "
                "Reload the record and re-apply your change."
            ),
            details={"sync_version": int(customer.sync_version)},
        )
    changed: set[str] = set()
    # AN ERASED PERSON IS NOT EDITED BACK INTO EXISTENCE. Writing a name onto an anonymised
    # subject would either fail the database's own constraint or, worse, half-succeed and
    # leave an "anonymised" row that holds a name. Refused here with a reason the screen can
    # show, before any column is touched.
    if subject.is_anonymised and any(
        field in updates for field in ("name", "phone", "national_id", "insurance_number", "notes")
    ):
        raise ApiError(
            ErrorCode.SUBJECT_ALREADY_ERASED,
            409,
            message="This person's identity was erased; it cannot be edited back.",
        )
    if "name" in updates:
        changed.add("name")
        clean = str(updates["name"] or "").strip()
        if not clean:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Customer name is required.")
        subject.full_name = clean
    if "phone" in updates:
        changed.add("phone")
        phone = updates["phone"]
        subject.phone = str(phone).strip() or None if phone else None
    if "national_id" in updates:
        changed.add("national_id")
        # THE DIGEST MOVES WITH THE CIPHERTEXT, in the same write. A digest left behind by
        # a corrected typo makes the old number findable and the new one invisible.
        subject.national_id_encrypted = _encrypt(
            updates["national_id"], context=NATIONAL_ID_CONTEXT
        )
        subject.national_id_lookup_hash = national_id_lookup_hash(updates["national_id"])
        clash = await find_duplicates(
            session, national_id=updates["national_id"], exclude_customer_id=customer.id
        )
        if clash:
            raise ApiError(
                ErrorCode.CUSTOMER_DUPLICATE,
                409,
                message="Another customer already has this national ID.",
                details={"candidates": clash},
            )
    if "insurance_number" in updates:
        changed.add("insurance_number")
        subject.insurance_number_encrypted = _encrypt(
            updates["insurance_number"], context=INSURANCE_CONTEXT
        )
    if "notes" in updates:
        changed.add("notes")
        notes = updates["notes"]
        subject.notes = str(notes).strip() or None if notes else None
    if "is_active" in updates:
        changed.add("is_active")
        customer.is_active = bool(updates["is_active"])
    subject.updated_by = actor.id
    customer.updated_by = actor.id
    # THE VERSION MOVES ON EVERY WRITE, which is what makes the stale-form check mean anything:
    # a row whose version never changes cannot tell a second save that the first one happened.
    subject.sync_version = int(subject.sync_version) + 1
    customer.sync_version = int(customer.sync_version) + 1
    # WHAT CHANGED, BY NAME AND NEVER BY VALUE. A phone number in an audit row is the PII the
    # erasure is supposed to remove; the field name is what answers "who changed this".
    if changed:
        await audit_service.record(
            session,
            AuditAction.CUSTOMER_UPDATED,
            actor=actor,
            entity_type="customer",
            entity_id=customer.id,
            metadata={"fields": sorted(changed)},
        )
    await session.flush()
    await session.refresh(customer)
    return customer


async def delete_customer(session: AsyncSession, *, actor: User, customer: Customer) -> None:
    """Soft-delete (super_admin only). History rows keep their FK for audit."""
    customer.is_deleted = True
    customer.is_active = False
    customer.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.CUSTOMER_DELETED,
        actor=actor,
        entity_type="customer",
        entity_id=customer.id,
    )
    await session.flush()


def customer_search_arms(term: str) -> tuple[Any, Any]:
    """The two arms a customer search runs, in the order it runs them.

    ONE DEFINITION, TWO CALLERS. The customers list and the till's own lookup ask the same
    question - "who is this person at the counter" - and a second copy of these clauses is a
    second search that will disagree with the first one the day either is corrected. The list
    is paged and scoped by branch; the till asks for eight rows and the two balances; the
    matching is the same and is defined once, here.

    Returns (indexed, floor): the arms an index can serve, and the folded ILIKE that finds the
    row when the cluster's collation disagrees with the index.
    """
    # The name and the phone live on the subject now; the search follows them there.
    # The national ID is encrypted, so it is matched through its keyed digest - exact
    # equality only, which is what a counter needs: the person hands over a card and the
    # pharmacist types fourteen digits. A partial national ID would need the plaintext,
    # and storing one to make that possible would undo the encryption.
    digest = national_id_lookup_hash(term) if term.isdigit() and len(term) == 14 else None
    # The digest clause is a CONSTANT fragment chosen here, interpolated as a fragment and
    # never as data: the fourteen digits travel as :q_digest, the sentence around them does
    # not travel at all. (A concatenation of strings into `text()` is what the A03 gate
    # refuses, and it is right to refuse it even when the pieces are constants.)
    digest_clause = " OR data_subjects.national_id_lookup_hash = :q_digest" if digest else ""
    # A PHONE NUMBER IS A DIGIT RUN, NOT A SUBSTRING OF A NAME. The arm runs only for a term
    # that carries digits and no letters, so "احمد" never becomes "%" over every phone in the
    # branch, and "0100 123 4567" and "01001234567" are the same search. The digits come out
    # of the same fold the stored column is built with, so the two cannot disagree about
    # Arabic-Indic digits or a stray space.
    phone_clause = ""
    if not any(character.isalpha() for character in term) and any(
        character.isdigit() for character in term
    ):
        phone_clause = (
            " OR data_subjects.phone_search_digits LIKE '%' || "
            "regexp_replace(arabic_search_fold(:q), '[^0-9]', '', 'g') || '%'"
        )
    bind = {"q": term, "q_digest": digest} if digest else {"q": term}
    indexed_search = text(
        "(data_subjects.name_search_grams @@ arabic_char_query(:q)"
        f"{phone_clause}{digest_clause})"
    ).bindparams(**bind)
    # THE FLOOR: the folded name, substring-matched, no index. It is what the search means
    # when nothing clever answers, and it is the arm that keeps a collation from turning a
    # search into silence.
    floor_search = text(
        "(arabic_search_fold(data_subjects.full_name) "
        "ILIKE '%' || arabic_search_fold(:q) || '%'"
        f"{phone_clause}{digest_clause})"
    ).bindparams(**bind)
    return indexed_search, floor_search


async def list_customers(
    session: AsyncSession,
    *,
    search: str | None = None,
    active_only: bool = False,
    skip: int = 0,
    limit: int = 50,
    allowed_branch_ids: Collection[uuid.UUID] | None = None,
) -> tuple[list[dict[str, object]], int]:
    """Customers with Arabic-name (character-gram) + digit-run phone search; no PII."""
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    conditions: list[Any] = [Customer.is_deleted.is_(False)]
    if allowed_branch_ids is not None:
        branch_ids = list(allowed_branch_ids)
        if branch_ids:
            conditions.append(
                Customer.id.in_(
                    select(CustomerBranch.customer_id).where(
                        CustomerBranch.branch_id.in_(branch_ids),
                        CustomerBranch.is_deleted.is_(False),
                    )
                )
            )
        else:
            conditions.append(text("FALSE"))
    if active_only:
        conditions.append(Customer.is_active.is_(True))
    # THE SEARCH IS TWO STATEMENTS' WORTH OF WORK, NOT ONE.
    #
    # The arms an index can serve run first. If they find nothing, the folded ILIKE runs over
    # the table: slow, but it finds the row. A search that returns the right rows in 60ms is a
    # slow search; one that returns nothing because the cluster's collation disagreed with the
    # index is a broken one, and this is the difference between the two.
    indexed_search, floor_search = (
        customer_search_arms(search.strip()) if search and search.strip() else (None, None)
    )

    async def _page(search_clause: Any | None) -> tuple[list[dict[str, object]], int]:
        where = [*conditions, search_clause] if search_clause is not None else list(conditions)
        found = (
            await session.execute(select(func.count(Customer.id)).join(DataSubject).where(*where))
        ).scalar_one()
        if not found:
            return [], 0
        page = (
            (
                await session.execute(
                    select(Customer)
                    .join(DataSubject)
                    .where(*where)
                    # A person with no name (an erased one) sorts last rather than first: the
                    # list is a place to find somebody, and "no name" is not somebody to find.
                    .order_by(DataSubject.full_name.nulls_last(), Customer.id)
                    .offset(max(skip, 0))
                    .limit(capped)
                )
            )
            .scalars()
            .all()
        )
        return [summary(c) for c in page], int(found)

    rows, total = await _page(indexed_search)
    if total == 0 and floor_search is not None:
        rows, total = await _page(floor_search)
    return rows, total


#: How many people the till's lookup offers for one search. Not a page: a cashier typing a
#: phone number is choosing between one and three people, and a list long enough to scroll is
#: a list that stops being a choice and becomes a search screen the till is not.
POS_LOOKUP_LIMIT = 8


def _pos_row(
    customer: Customer, owed: Decimal, owed_all: Decimal | None = None
) -> dict[str, object]:
    """What the till may know about a person, and nothing else.

    The counter needs four facts to decide: who this is, the number to read back, the loyalty
    balance it may redeem, and what they already owe. The national ID, the insurance number,
    the address, the notes, the purchase history and the debt ledger are all absent on purpose -
    they are the customer record's business, not the sale's, and a response that carries them
    is a response a screen will eventually draw.
    """
    return {
        "id": str(customer.id),
        "name": customer.subject.full_name or "",
        "phone": customer.subject.phone,
        "loyalty_points": customer.loyalty_points,
        # THE BRANCH'S DEBT IS THE FIGURE, THE CHAIN TOTAL IS BESIDE IT. A number the cashier
        # cannot collect against is a trap, and a number that hides what the customer actually
        # owes is a lie to the person at the counter, so both travel and the screen leads with
        # the one the collection will settle. When there is no branch context the two are equal
        # and the screen draws one line.
        "balance": str(to_piastre(owed)),
        "owed_all_branches": str(to_piastre(owed_all if owed_all is not None else owed)),
        "credit_limit": (str(customer.credit_limit) if customer.credit_limit is not None else None),
    }


async def _owed_by(
    session: AsyncSession, customer_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, Decimal]:
    """What each of these customers owes, in one grouped read.

    The same ledger and the same sign as receivables_service.balance: a credit sale adds debt,
    a collection and a return relief take it away. One statement for the whole page, because
    eight customers is eight round trips otherwise on the hottest screen in the product.
    """
    if not customer_ids:
        return {}
    rows = (
        await session.execute(
            select(
                CustomerLedgerEntry.customer_id,
                func.coalesce(func.sum(CustomerLedgerEntry.amount), 0),
            )
            .where(
                CustomerLedgerEntry.customer_id.in_(list(customer_ids)),
                CustomerLedgerEntry.is_deleted.is_(False),
            )
            .group_by(CustomerLedgerEntry.customer_id)
        )
    ).all()
    return {row[0]: Decimal(row[1]) for row in rows}


async def _owed_by_with_branch(
    session: AsyncSession,
    customer_ids: Collection[uuid.UUID],
    *,
    branch_id: uuid.UUID | None,
) -> dict[uuid.UUID, tuple[Decimal, Decimal]]:
    """Each customer's debt at ONE branch and in total, in one grouped read.

    Two numbers, because the till needs both and they answer different questions: the branch's
    debt is what a collection at this counter may settle, and the total is what the person owes
    the business. Showing only the branch's number would hide what the customer actually owes;
    showing only the total offers a figure the cashier cannot collect against, which is the trap
    the branch scope in receivables_service.collect now refuses.

    `_owed_by` is untouched: the customers list and the POS lookup's own callers keep the
    customer-wide meaning, and only the till's row carries both.
    """
    if not customer_ids:
        return {}
    total = func.coalesce(func.sum(CustomerLedgerEntry.amount), 0)
    at_branch = func.coalesce(
        func.sum(
            case((CustomerLedgerEntry.branch_id == branch_id, CustomerLedgerEntry.amount), else_=0)
        ),
        0,
    )
    rows = (
        await session.execute(
            select(CustomerLedgerEntry.customer_id, total, at_branch)
            .where(
                CustomerLedgerEntry.customer_id.in_(list(customer_ids)),
                CustomerLedgerEntry.is_deleted.is_(False),
            )
            .group_by(CustomerLedgerEntry.customer_id)
        )
    ).all()
    return {row[0]: (Decimal(row[2]), Decimal(row[1])) for row in rows}


async def pos_lookup(
    session: AsyncSession,
    *,
    search: str,
    limit: int = POS_LOOKUP_LIMIT,
    allowed_branch_ids: Collection[uuid.UUID] | None = None,
    branch_id: uuid.UUID | None = None,
) -> list[dict[str, object]]:
    """The till's customer lookup: active accounts matching a phone number or a name.

    Same matching as list_customers, by the same function, and only the four facts a sale
    needs. Inactive accounts are left out: an account the pharmacy deactivated is not a
    person to attach a sale to, and offering it invites a debt nobody will collect.
    """
    term = search.strip()
    if not term:
        return []
    conditions: list[Any] = [Customer.is_deleted.is_(False), Customer.is_active.is_(True)]
    if allowed_branch_ids is not None:
        branch_ids = list(allowed_branch_ids)
        if branch_ids:
            conditions.append(
                Customer.id.in_(
                    select(CustomerBranch.customer_id).where(
                        CustomerBranch.branch_id.in_(branch_ids),
                        CustomerBranch.is_deleted.is_(False),
                    )
                )
            )
        else:
            conditions.append(text("FALSE"))
    indexed_search, floor_search = customer_search_arms(term)
    capped = min(max(limit, 1), MAX_PAGE_SIZE)

    async def _find(clause: Any) -> list[Customer]:
        return list(
            (
                await session.execute(
                    select(Customer)
                    .join(DataSubject)
                    .where(*conditions, clause)
                    .order_by(DataSubject.full_name.nulls_last(), Customer.id)
                    .limit(capped)
                )
            )
            .scalars()
            .all()
        )

    found = await _find(indexed_search)
    if not found:
        found = await _find(floor_search)
    if branch_id is None:
        owed = await _owed_by(session, [customer.id for customer in found])
        return [_pos_row(customer, owed.get(customer.id, Decimal("0.00"))) for customer in found]
    # TWO NAMES, BECAUSE THEY ARE TWO SHAPES. This variable was `owed` above as a map of one Decimal
    # per customer, and reusing the name for a map of (owed, owed_at_branch) pairs made mypy union
    # the two and report the reads below as index errors on a Decimal. The values were never
    # ambiguous at runtime - the branch is chosen before either call - so the fix is the name, not
    # a cast.
    owed_by_branch = await _owed_by_with_branch(
        session, [customer.id for customer in found], branch_id=branch_id
    )
    return [
        _pos_row(
            customer,
            owed_by_branch.get(customer.id, (Decimal("0.00"), Decimal("0.00")))[0],
            owed_by_branch.get(customer.id, (Decimal("0.00"), Decimal("0.00")))[1],
        )
        for customer in found
    ]


async def pos_customer(
    session: AsyncSession,
    *,
    customer_id: uuid.UUID,
    allowed_branch_ids: Collection[uuid.UUID] | None = None,
    branch_id: uuid.UUID | None = None,
) -> dict[str, object]:
    """One customer by id, in the till's shape.

    A resumed cart remembers the customer by id, not by the facts the previous screen had - the
    balance may have moved since, and a parked sale resumed after a collection must show what is
    owed now. This is the read that makes that true, and it answers 404 rather than an empty
    record: "no such customer" is a different fact from "owes nothing".
    """
    conditions: list[Any] = [Customer.id == customer_id, Customer.is_deleted.is_(False)]
    if allowed_branch_ids is not None:
        branch_ids = list(allowed_branch_ids)
        if branch_ids:
            conditions.append(
                Customer.id.in_(
                    select(CustomerBranch.customer_id).where(
                        CustomerBranch.branch_id.in_(branch_ids),
                        CustomerBranch.is_deleted.is_(False),
                    )
                )
            )
        else:
            conditions.append(text("FALSE"))
    customer = (
        await session.execute(select(Customer).join(DataSubject).where(*conditions))
    ).scalar_one_or_none()
    if customer is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404)
    if branch_id is None:
        owed = await _owed_by(session, [customer.id])
        return _pos_row(customer, owed.get(customer.id, Decimal("0.00")))
    owed_both = await _owed_by_with_branch(session, [customer.id], branch_id=branch_id)
    at_branch, total = owed_both.get(customer.id, (Decimal("0.00"), Decimal("0.00")))
    return _pos_row(customer, at_branch, total)


async def get_customer_branch_ids(session: AsyncSession, customer_id: uuid.UUID) -> list[uuid.UUID]:
    rows = (
        await session.execute(
            select(CustomerBranch.branch_id).where(
                CustomerBranch.customer_id == customer_id,
                CustomerBranch.is_deleted.is_(False),
            )
        )
    ).scalars()
    return sorted(rows, key=str)


async def set_customer_branches(
    session: AsyncSession,
    *,
    actor: User,
    customer: Customer,
    branch_ids: list[uuid.UUID],
) -> list[uuid.UUID]:
    """Replace customer visibility memberships; super_admin-only at the router."""
    wanted = set(branch_ids)
    existing_branches = set(
        (
            await session.execute(
                select(Branch.id).where(
                    Branch.id.in_(wanted),
                    Branch.is_deleted.is_(False),
                    Branch.is_active.is_(True),
                )
            )
        ).scalars()
    )
    if existing_branches != wanted:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown or inactive branch.")

    rows = list(
        (
            await session.execute(
                select(CustomerBranch).where(CustomerBranch.customer_id == customer.id)
            )
        ).scalars()
    )
    seen = {row.branch_id for row in rows}
    for row in rows:
        row.is_deleted = row.branch_id not in wanted
        row.updated_by = actor.id
    for branch_id in wanted - seen:
        session.add(
            CustomerBranch(customer_id=customer.id, branch_id=branch_id, created_by=actor.id)
        )
    await audit_service.record(
        session,
        AuditAction.CUSTOMER_BRANCHES_CHANGED,
        actor=actor,
        entity_type="customer",
        entity_id=customer.id,
        metadata={"branches": [str(branch_id) for branch_id in sorted(wanted, key=str)]},
    )
    await session.flush()
    return sorted(wanted, key=str)


# ------------------------------- loyalty --------------------------------


async def _apply_loyalty(
    session: AsyncSession,
    *,
    actor: User,
    customer: Customer,
    points_delta: int,
    txn_type: str,
    reason: str | None = None,
    reference_type: str = "manual",
    reference_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
    idempotency_fingerprint: str | None = None,
) -> None:
    """Append a ledger row and move the derived balance — NO commit (the caller
    commits, so accrual is atomic with the sale)."""
    new_balance = int(customer.loyalty_points) + points_delta
    if new_balance < 0:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="Loyalty balance cannot go negative."
        )
    session.add(
        LoyaltyTransaction(
            customer_id=customer.id,
            points_delta=points_delta,
            txn_type=txn_type,
            reference_type=reference_type,
            reference_id=reference_id,
            reason=reason,
            created_by=actor.id,
            idempotency_key=idempotency_key,
            idempotency_fingerprint=idempotency_fingerprint,
        )
    )
    customer.loyalty_points = new_balance
    customer.updated_by = actor.id


async def accrue_for_sale(
    session: AsyncSession,
    *,
    cashier: User,
    customer_id: uuid.UUID,
    invoice_id: uuid.UUID,
    total: Decimal,
) -> int:
    """Earn loyalty points for a completed sale — NO commit (runs inside the sale
    transaction, so points and the invoice persist or roll back together).
    Returns the points earned; rejects an unknown/inactive customer."""
    customer = (
        await session.execute(
            select(Customer)
            .where(Customer.id == customer_id, Customer.is_deleted.is_(False))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if customer is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown customer.")
    if not customer.is_active:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Customer is inactive.")
    points = points_for_amount(total)
    if points > 0:
        await _apply_loyalty(
            session,
            actor=cashier,
            customer=customer,
            points_delta=points,
            txn_type="earn",
            reference_type="invoice",
            reference_id=invoice_id,
        )
    return points


async def redeem_for_sale(
    session: AsyncSession,
    *,
    cashier: User,
    customer_id: uuid.UUID,
    points: int,
    invoice_id: uuid.UUID,
) -> None:
    """Redeem loyalty points as a sale discount — NO commit (runs inside the sale
    transaction, so the redemption and the invoice persist or roll back together).
    Rejects an unknown/inactive customer or an insufficient balance (the caller
    has already turned `points` into the discount via discount_for_points)."""
    if points <= 0:
        return
    customer = (
        await session.execute(
            select(Customer)
            .where(Customer.id == customer_id, Customer.is_deleted.is_(False))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if customer is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown customer.")
    if not customer.is_active:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Customer is inactive.")
    if points > int(customer.loyalty_points):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="Not enough loyalty points to redeem."
        )
    await _apply_loyalty(
        session,
        actor=cashier,
        customer=customer,
        points_delta=-points,
        txn_type="redeem",
        reference_type="invoice",
        reference_id=invoice_id,
    )


async def reverse_for_return(
    session: AsyncSession,
    *,
    actor: User,
    customer_id: uuid.UUID,
    refunded_total: Decimal,
    return_id: uuid.UUID,
    already_refunded: Decimal = Decimal("0.00"),
) -> int:
    """Reverse loyalty points earned on a sale when part/all of it is returned —
    NO commit (runs inside the return transaction). Mirrors the accrual rate
    (points_for_amount) and is CLAMPED so it never drives the balance below zero
    (the customer may already have spent points). A missing/inactive customer is
    a no-op. Returns the points reversed (>= 0).

    The reversal is the DIFFERENCE of the floored accrual over the cumulative
    refunded amount, not the floor of this slice: the sale floors once on the
    whole total, so flooring each slice separately would hand back less than the
    sale granted and the difference is farmable by buying and returning in
    slices (4 x 30.00 with a 10.00 redemption earns 110, and four 27.50 slices
    would reverse 27 each, leaving the customer 2 points per cycle).
    """
    customer = (
        await session.execute(
            select(Customer)
            .where(Customer.id == customer_id, Customer.is_deleted.is_(False))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if customer is None:
        return 0
    reverse = min(
        points_for_amount(already_refunded + refunded_total) - points_for_amount(already_refunded),
        int(customer.loyalty_points),
    )
    if reverse <= 0:
        return 0
    await _apply_loyalty(
        session,
        actor=actor,
        customer=customer,
        points_delta=-reverse,
        txn_type="adjust",
        # THE REASON IS READ AT THE COUNTER, so it is written in the product's language. It used
        # to be "return reversal", which the customer's points screen printed verbatim inside an
        # Arabic row - a system label in English in the middle of a pharmacist's record.
        reason="عكس نقاط مرتجع",
        reference_type="return",
        reference_id=return_id,
    )
    return reverse


async def reverse_earned_for_cancellation(
    session: AsyncSession,
    *,
    actor: User,
    customer_id: uuid.UUID,
    invoice_id: uuid.UUID,
    total: Decimal,
) -> int:
    """Take back the points a cancelled sale granted — NO commit.

    A cancellation is the whole sale, so the whole accrual goes back, clamped to the balance: a
    customer who already spent the points has none to take, and a negative balance is not a debt
    anybody agreed to. The row references the INVOICE, not a credit note, because no credit note
    exists for a cancellation.
    """
    customer = (
        await session.execute(
            select(Customer)
            .where(Customer.id == customer_id, Customer.is_deleted.is_(False))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if customer is None:
        return 0
    reverse = min(points_for_amount(total), int(customer.loyalty_points))
    if reverse <= 0:
        return 0
    await _apply_loyalty(
        session,
        actor=actor,
        customer=customer,
        points_delta=-reverse,
        txn_type="adjust",
        reason="invoice cancelled",
        reference_type="invoice",
        reference_id=invoice_id,
    )
    return reverse


async def restore_redeemed_for_cancellation(
    session: AsyncSession,
    *,
    actor: User,
    customer_id: uuid.UUID,
    invoice_id: uuid.UUID,
) -> int:
    """Give back every point the cancelled sale spent — NO commit.

    Read from the redeem rows on that invoice rather than recomputed from a discount: the ledger is
    what happened, and a redemption whose discount was rounded at the till must come back as the
    points it took, not as the money it was worth.
    """
    customer = (
        await session.execute(
            select(Customer)
            .where(Customer.id == customer_id, Customer.is_deleted.is_(False))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if customer is None:
        return 0
    redeemed = int(
        (
            await session.execute(
                select(func.coalesce(func.sum(LoyaltyTransaction.points_delta), 0)).where(
                    LoyaltyTransaction.customer_id == customer_id,
                    LoyaltyTransaction.txn_type == "redeem",
                    LoyaltyTransaction.reference_type == "invoice",
                    LoyaltyTransaction.reference_id == invoice_id,
                    LoyaltyTransaction.is_deleted.is_(False),
                )
            )
        ).scalar_one()
    )
    restored = max(-redeemed, 0)
    if restored == 0:
        return 0
    await _apply_loyalty(
        session,
        actor=actor,
        customer=customer,
        points_delta=restored,
        txn_type="adjust",
        reason="invoice cancelled",
        reference_type="invoice",
        reference_id=invoice_id,
    )
    return restored


async def reverse_redeemed_for_return(
    session: AsyncSession,
    *,
    actor: User,
    customer_id: uuid.UUID,
    invoice_id: uuid.UUID,
    refunded_total: Decimal,
    original_total: Decimal,
    return_id: uuid.UUID,
) -> int:
    """Restore points redeemed on an invoice in proportion to refunds.

    Reversal rows reference the original invoice, so several partial returns
    can be reconciled without over-restoring points. A full refund restores all
    points redeemed on that invoice.
    """
    if refunded_total <= 0 or original_total <= 0:
        return 0
    customer = (
        await session.execute(
            select(Customer)
            .where(Customer.id == customer_id, Customer.is_deleted.is_(False))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if customer is None:
        return 0

    redeemed = int(
        (
            await session.execute(
                select(func.coalesce(func.sum(LoyaltyTransaction.points_delta), 0)).where(
                    LoyaltyTransaction.customer_id == customer_id,
                    LoyaltyTransaction.txn_type == "redeem",
                    LoyaltyTransaction.reference_type == "invoice",
                    LoyaltyTransaction.reference_id == invoice_id,
                    LoyaltyTransaction.is_deleted.is_(False),
                )
            )
        ).scalar_one()
    )
    redeemed = max(-redeemed, 0)
    if redeemed == 0:
        return 0

    restored = int(
        (
            await session.execute(
                select(func.coalesce(func.sum(LoyaltyTransaction.points_delta), 0)).where(
                    LoyaltyTransaction.customer_id == customer_id,
                    LoyaltyTransaction.txn_type == "adjust",
                    LoyaltyTransaction.reference_type == "invoice_redeem_reversal",
                    LoyaltyTransaction.reference_id == invoice_id,
                    LoyaltyTransaction.is_deleted.is_(False),
                )
            )
        ).scalar_one()
    )
    remaining = max(redeemed - restored, 0)
    target = int(Decimal(redeemed) * min(refunded_total, original_total) / original_total)
    points = min(max(target - restored, 0), remaining)
    if points <= 0:
        return 0
    await _apply_loyalty(
        session,
        actor=actor,
        customer=customer,
        points_delta=points,
        txn_type="adjust",
        reason=f"return redemption reversal:{return_id}",
        reference_type="invoice_redeem_reversal",
        reference_id=invoice_id,
    )
    return points


async def adjust_points(
    session: AsyncSession,
    *,
    actor: User,
    customer: Customer,
    points_delta: int,
    reason: str,
    idempotency_key: str | None = None,
) -> Customer:
    """Manual loyalty correction (customers.edit). Cannot drive the balance below
    zero. Positive or negative; recorded as an 'adjust' ledger row.

    A RETRY AWARDED THE POINTS TWICE. The ledger row and the balance moved on every call, and the
    route threw away the Idempotency-Key the client has sent since e0e1f568: 120 points became 240
    on the books with two rows for one act (measured 28 Dec 2026). The row is the effect, so the key
    lives on it - loyalty_transactions, 20261228000200 - and a retry returns the customer as they
    stand.

    THE KEY IS ANSWERED BEFORE THE STATE IS JUDGED, and the order is load-bearing here too: a retry
    of an adjustment that SUCCEEDED is applied against the NEW balance, so a -100 from 120 that left
    20 is refused on the retry with "cannot go negative" - a refusal that reports failure for a
    success. Measured on the write-offs in the same shape; the comment is here because the same
    mistake is one line away.
    """
    clean_reason = reason.strip()
    fingerprint_value = ""
    if idempotency_key is not None:
        from pharmaos_api.services import idempotency as idem

        await idem.lock_named(
            session, scope=f"idem:customer:{customer.id}", actor_id=actor.id, key=idempotency_key
        )
        fingerprint_value = idem.fingerprint(
            {
                "customer_id": str(customer.id),
                "points_delta": str(points_delta),
                "reason": clean_reason,
                "kind": "adjust",
            }
        )
        existing = await idem.replay_where(
            session,
            LoyaltyTransaction,
            where={"customer_id": customer.id},
            actor_id=actor.id,
            key=idempotency_key,
            fingerprint_value=fingerprint_value,
            conflict_message=(
                "This Idempotency-Key was already used for a different loyalty adjustment. "
                "Send a new key."
            ),
        )
        if existing is not None:
            await session.refresh(customer)
            return customer

    if points_delta == 0:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Zero adjustment.")
    if not clean_reason:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Reason is required.")
    await _apply_loyalty(
        session,
        actor=actor,
        customer=customer,
        points_delta=points_delta,
        txn_type="adjust",
        reason=clean_reason,
        reference_type="manual",
        idempotency_key=idempotency_key,
        idempotency_fingerprint=fingerprint_value or None,
    )
    await session.flush()
    await session.refresh(customer)
    return customer


async def recompute_points(session: AsyncSession, customer_id: uuid.UUID) -> int:
    """Re-derive the balance from the ledger (integrity check)."""
    total = (
        await session.execute(
            text(
                "SELECT COALESCE(SUM(points_delta), 0) FROM loyalty_transactions "
                "WHERE customer_id = :c AND NOT is_deleted"
            ).bindparams(c=customer_id)
        )
    ).scalar_one()
    return int(total)


async def list_loyalty(
    session: AsyncSession, *, customer_id: uuid.UUID, skip: int = 0, limit: int = 50
) -> tuple[list[dict[str, object]], int]:
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    conditions = [
        LoyaltyTransaction.customer_id == customer_id,
        LoyaltyTransaction.is_deleted.is_(False),
    ]
    total = (
        await session.execute(select(func.count(LoyaltyTransaction.id)).where(*conditions))
    ).scalar_one()
    rows = (
        (
            await session.execute(
                select(LoyaltyTransaction)
                .where(*conditions)
                .order_by(LoyaltyTransaction.created_at.desc(), LoyaltyTransaction.id)
                .offset(max(skip, 0))
                .limit(capped)
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": str(t.id),
            "points_delta": int(t.points_delta),
            "txn_type": t.txn_type,
            "reference_type": t.reference_type,
            "reference_id": str(t.reference_id) if t.reference_id else None,
            "reason": t.reason,
            "created_at": t.created_at.isoformat(),
        }
        for t in rows
    ], int(total)


async def customer_history(
    session: AsyncSession,
    *,
    customer_id: uuid.UUID,
    limit: int = 20,
    allowed_branch_ids: Collection[uuid.UUID] | None = None,
) -> list[dict[str, object]]:
    """Recent invoices for a customer (purchase-history foundation); a non-global
    caller (F-001) sees only invoices of its member branches."""
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    rows = (
        (
            await session.execute(
                select(Invoice)
                .where(
                    Invoice.customer_id == customer_id,
                    Invoice.is_deleted.is_(False),
                    *(
                        [Invoice.branch_id.in_(list(allowed_branch_ids))]
                        if allowed_branch_ids is not None
                        else []
                    ),
                )
                .order_by(Invoice.created_at.desc(), Invoice.id)
                .limit(capped)
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "invoice_id": str(i.id),
            "invoice_number": i.invoice_number,
            "created_at": i.created_at.isoformat(),
            "total": str(i.total),
            "currency_code": i.currency_code,
            "status": i.status,
        }
        for i in rows
    ]


# ------------------------- the lookup digest -------------------------


def national_id_lookup_hash(value: str | None) -> str | None:
    """The equality-search digest for a national ID, or None when there is none.

    Two HMACs: the field key derives a purpose-specific key from the label, and that key
    hashes the number. Binding the label means a digest from this column can never be
    mistaken for one computed elsewhere, and a database copy alone cannot be turned back
    into the fourteen digits without the device's key.
    """
    clean = (value or "").strip()
    if not clean:
        return None
    field_key = keystore.get_encryption_key()
    if field_key is None:
        # REFUSED, NOT RE-KEYED. Without the device's key there is no digest space that
        # matches the rows already stored, so answering "no match" would read as "this
        # person is not on file" and the counter would create the duplicate. The refusal
        # names what is missing and what to do about it.
        raise ApiError(
            ErrorCode.CUSTOMER_KEY_UNAVAILABLE,
            503,
            message=(
                "The device's field-encryption key is missing, so national IDs cannot be "
                "stored or searched on this device. Restore the key from the backup before "
                "using the customer record."
            ),
        )
    purpose_key = hmac.new(field_key, NATIONAL_ID_LOOKUP_LABEL, hashlib.sha256).digest()
    return hmac.new(purpose_key, clean.encode("utf-8"), hashlib.sha256).hexdigest()


# --------------------------- duplicate detection ---------------------------


async def find_duplicates(
    session: AsyncSession,
    *,
    phone: str | None = None,
    national_id: str | None = None,
    exclude_customer_id: uuid.UUID | None = None,
) -> list[dict[str, object]]:
    """Accounts that look like the same person, with what matched.

    TWO KEYS, TWO MEANINGS. A shared phone is a WARNING: families share a landline, a
    parent registers a child on their own number, and refusing outright would make the
    pharmacy invent a fake number to get past the screen. A shared national ID is the same
    person by definition, so the database refuses it outright
    (uq_data_subjects_national_id_hash) and this returns it as a candidate so the screen
    can say who already exists.

    An erased subject is never a candidate: it has no identifiers left to match, and the
    one thing the erasure promised was that it would stop being findable.
    """
    clauses = []
    clean_phone = (phone or "").strip() or None
    if clean_phone:
        clauses.append(DataSubject.phone == clean_phone)
    digest = national_id_lookup_hash(national_id)
    if digest:
        clauses.append(DataSubject.national_id_lookup_hash == digest)
    if not clauses:
        return []
    stmt = (
        select(Customer)
        .join(DataSubject)
        .where(
            Customer.is_deleted.is_(False),
            DataSubject.is_deleted.is_(False),
            DataSubject.status != "anonymised",
            or_(*clauses),
        )
        .order_by(DataSubject.full_name.nulls_last(), Customer.id)
        .limit(10)
    )
    if exclude_customer_id is not None:
        stmt = stmt.where(Customer.id != exclude_customer_id)
    rows = (await session.execute(stmt)).scalars().all()
    # WHEN WERE THEY LAST HERE. A candidate list of names and phone numbers asks the person at
    # the counter to recognise a stranger from a string; the last visit is the fact that turns
    # "same number" into "that is the man who came in on Thursday". One extra grouped query for
    # at most ten ids, not one query per candidate.
    last_visit: dict[uuid.UUID, object] = {}
    if rows:
        visits = await session.execute(
            select(Invoice.customer_id, func.max(Invoice.created_at))
            .where(
                Invoice.customer_id.in_([c.id for c in rows]),
                Invoice.is_deleted.is_(False),
            )
            .group_by(Invoice.customer_id)
        )
        last_visit = dict(visits.all())
    out: list[dict[str, object]] = []
    for customer in rows:
        matched = []
        if clean_phone and customer.subject.phone == clean_phone:
            matched.append("phone")
        if digest and customer.subject.national_id_lookup_hash == digest:
            matched.append("national_id")
        seen = last_visit.get(customer.id)
        out.append(
            {
                **summary(customer),
                "matched_on": matched,
                "last_visit_at": seen.isoformat() if seen is not None else None,
            }
        )
    return out


# ---------------------------- clinical flags ----------------------------


def _clinical_json(flag: CustomerClinicalFlag) -> dict[str, object]:
    return {
        "id": str(flag.id),
        "kind": flag.kind,
        "label": flag.label,
        "severity": flag.severity,
        "note": flag.note,
        "created_at": flag.created_at.isoformat(),
    }


async def list_clinical_flags(
    session: AsyncSession, *, customer_id: uuid.UUID
) -> list[dict[str, object]]:
    rows = (
        (
            await session.execute(
                select(CustomerClinicalFlag)
                .where(
                    CustomerClinicalFlag.customer_id == customer_id,
                    CustomerClinicalFlag.is_deleted.is_(False),
                )
                .order_by(
                    CustomerClinicalFlag.kind,
                    CustomerClinicalFlag.created_at,
                    CustomerClinicalFlag.id,
                )
            )
        )
        .scalars()
        .all()
    )
    return [_clinical_json(flag) for flag in rows]


async def add_clinical_flag(
    session: AsyncSession,
    *,
    actor: User,
    customer: Customer,
    branch_id: uuid.UUID,
    kind: str,
    label: str,
    severity: str | None = None,
    note: str | None = None,
) -> dict[str, object]:
    if customer.subject.is_anonymised:
        raise ApiError(
            ErrorCode.SUBJECT_ALREADY_ERASED,
            409,
            message="This person's identity was erased; no new health data can be attached.",
        )
    clean_label = label.strip()
    if not clean_label:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="The label is required.")
    flag = CustomerClinicalFlag(
        branch_id=branch_id,
        customer_id=customer.id,
        kind=kind,
        label=clean_label[:160],
        severity=severity if kind == "allergy" else None,
        note=(note.strip()[:500] or None) if note else None,
        created_by=actor.id,
    )
    session.add(flag)
    await session.flush()
    await audit_service.record(
        session,
        AuditAction.CUSTOMER_CLINICAL_FLAG_ADDED,
        actor=actor,
        entity_type="customer",
        entity_id=customer.id,
        metadata={"clinical_flag": kind, "flag_id": str(flag.id)},
    )
    return _clinical_json(flag)


async def delete_clinical_flag(
    session: AsyncSession, *, actor: User, customer: Customer, flag_id: uuid.UUID
) -> None:
    flag = (
        await session.execute(
            select(CustomerClinicalFlag).where(
                CustomerClinicalFlag.id == flag_id,
                CustomerClinicalFlag.customer_id == customer.id,
                CustomerClinicalFlag.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if flag is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="This record is not on this customer.")
    flag.is_deleted = True
    flag.updated_by = actor.id
    await session.flush()
    await audit_service.record(
        session,
        AuditAction.CUSTOMER_CLINICAL_FLAG_REMOVED,
        actor=actor,
        entity_type="customer",
        entity_id=customer.id,
        metadata={"clinical_flag": flag.kind, "flag_id": str(flag.id)},
    )


# ------------------- the medicine purchase history -------------------


# THE PURCHASE AGGREGATE, DEFINED ONCE.
#
# "What this person bought" is a question two reads answer: the profile's medicine history
# (a page, newest first) and the analytics rankings (the top few over EVERYTHING). If each
# wrote its own CTE the two would drift, and the drift would surface as a number nobody could
# reproduce. The aggregate lives here and both reads compose it with an f-string, which is
# the documented-safe shape for the A03 gate: a module constant, never a caller's value.
#
# Contract: the fragment takes :cid and :scope_branches.
_PURCHASE_AGG_CTE = (
    "WITH sold AS ("
    "  SELECT ii.medication_id, ii.qty_smallest, ii.line_total, ii.invoice_id, ii.id, "
    "         i.created_at, "
    "         COALESCE(ii.sold_name, m.trade_name_ar, m.trade_name) AS name, "
    "         m.trade_name AS name_en, "
    "         m.scientific_name, "
    "         m.strength, "
    "         m.dosage_form, "
    "         (ii.sold_name IS NOT NULL) AS as_sold "
    "  FROM invoice_items ii "
    "  JOIN invoices i ON i.id = ii.invoice_id AND i.is_deleted = FALSE "
    "  JOIN medications m ON m.id = ii.medication_id "
    # A VOIDED SALE IS NOT A PURCHASE. The history counted the lines of a
    # cancelled invoice, so a sale rung by mistake and cancelled a minute later
    # still told the pharmacist this person had bought the medicine - and it
    # inflated every figure derived from the history. The invoice LIST still
    # shows the cancelled document, because a reader is entitled to see that it
    # happened; the history of what they bought is not.
    "  WHERE i.customer_id = :cid AND ii.is_deleted = FALSE "
    "    AND i.status = 'completed' "
    "    AND (CAST(:scope_branches AS uuid[]) IS NULL "
    "         OR i.branch_id = ANY(CAST(:scope_branches AS uuid[]))) "
    "), agg AS ("
    "  SELECT medication_id, "
    "         sum(qty_smallest) AS quantity_smallest_total, "
    "         sum(line_total) AS value_total, "
    "         count(DISTINCT invoice_id) AS times_purchased, "
    "         count(*) AS line_count, "
    "         min(created_at) AS first_purchased_at, "
    "         max(created_at) AS last_purchased_at, "
    "         (array_agg(name ORDER BY created_at DESC, id DESC))[1] AS name, "
    "         (array_agg(name_en ORDER BY created_at DESC, id DESC))[1] AS name_en, "
    "         (array_agg(scientific_name ORDER BY created_at DESC, id DESC))[1] "
    "             AS scientific_name, "
    "         (array_agg(strength ORDER BY created_at DESC, id DESC))[1] AS strength, "
    "         (array_agg(dosage_form ORDER BY created_at DESC, id DESC))[1] AS dosage_form, "
    "         bool_and(as_sold) AS as_sold "
    "  FROM sold GROUP BY medication_id)"
)


async def medication_history(
    session: AsyncSession,
    customer: Customer,
    *,
    allowed_branch_ids: Collection[uuid.UUID] | None = None,
    limit: int = PROFILE_SECTION_LIMIT,
) -> list[dict[str, object]]:
    """What this person has bought, per medicine, newest purchase first.

    THE QUESTION THE PROFILE CANNOT ANSWER. The profile lists invoices with their lines, so a
    pharmacist can read every visit; they cannot answer "has he had this before, how many times,
    and did it come back" without reading a year of invoices by eye. This is that answer.

    QUANTITIES ARE SUMMED IN SMALLEST UNITS, NOT IN SOLD PACKS. One box plus two strips is not
    "three": the sold-level quantity lives in the unit it was sold in, and adding across levels
    is the arithmetic that produces a confident wrong number. `quantity_smallest_total` is
    additive because every level converts to it, and `smallest_unit` names what it is counted
    in. `line_quantity` stays on each invoice line, in the level that line was sold at.

    The name, strength and form are the ones the sale recorded (20261223000400), so a rename
    does not rewrite the history. Lines written before that migration fall back to the
    catalogue and the row says `as_sold: false`.
    """
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    # ONE LITERAL, ONE BOUND ARRAY. This query used to concatenate `_scope_clause`'s fragment onto
    # the SQL text. The fragment was static and its ids were bound, so nothing a caller supplied
    # ever reached the string - but a reader cannot tell that from the call site, and neither can
    # the guard in tests/test_hardening_m8.py, which flags every concatenation inside text() for
    # exactly that reason. The predicate is now always present and takes a NULL to mean "every
    # branch this caller may see": no fragment, no concatenation, and the same rows.
    scope_branches = None if allowed_branch_ids is None else [str(b) for b in allowed_branch_ids]
    rows = (
        (
            await session.execute(
                text(
                    f"{_PURCHASE_AGG_CTE} "  # noqa: S608 - module constant CTE, no user input
                    ", returned AS ("
                    "  SELECT ii.medication_id, sum(ri.qty_smallest) AS quantity_smallest "
                    "  FROM return_items ri "
                    "  JOIN invoice_items ii ON ii.id = ri.invoice_item_id "
                    "  JOIN invoices i ON i.id = ii.invoice_id "
                    "  WHERE i.customer_id = :cid AND ri.is_deleted = FALSE "
                    "    AND ii.is_deleted = FALSE "
                    "    AND (CAST(:scope_branches AS uuid[]) IS NULL "
                    "         OR i.branch_id = ANY(CAST(:scope_branches AS uuid[]))) "
                    "  GROUP BY ii.medication_id"
                    ") "
                    "SELECT a.medication_id, a.name, a.name_en, a.scientific_name, a.strength, "
                    "       a.dosage_form, a.as_sold, a.quantity_smallest_total, a.value_total, "
                    "       a.times_purchased, a.line_count, a.first_purchased_at, "
                    "       a.last_purchased_at, "
                    "       COALESCE(r.quantity_smallest, 0) AS returned_smallest_total, "
                    "       su.name_ar AS smallest_unit "
                    "FROM agg a "
                    "LEFT JOIN returned r ON r.medication_id = a.medication_id "
                    "LEFT JOIN LATERAL ("
                    # THE SMALLEST UNIT IS THE DEEPEST LEVEL, not the first one: level 1 is
                    # the box, and a quantity counted in boxes is not the quantity
                    # qty_smallest holds.
                    "  SELECT mp.name_ar FROM medication_packaging mp "
                    "  WHERE mp.medication_id = a.medication_id AND mp.is_deleted = FALSE "
                    "  ORDER BY mp.level DESC LIMIT 1"
                    ") su ON TRUE "
                    "ORDER BY a.last_purchased_at DESC, a.medication_id LIMIT :lim"
                ),
                {"cid": str(customer.id), "lim": capped, "scope_branches": scope_branches},
            )
        )
        .mappings()
        .all()
    )
    return [
        {
            "medication_id": str(row["medication_id"]),
            "name": row["name"],
            "name_en": row["name_en"],
            "scientific_name": row["scientific_name"],
            "strength": row["strength"],
            "dosage_form": row["dosage_form"],
            "as_sold": bool(row["as_sold"]),
            "quantity_smallest_total": str(row["quantity_smallest_total"]),
            "smallest_unit": row["smallest_unit"],
            "value_total": str(to_piastre(Decimal(row["value_total"]))),
            "times_purchased": int(row["times_purchased"]),
            "line_count": int(row["line_count"]),
            "returned_smallest_total": str(row["returned_smallest_total"]),
            "first_purchased_at": row["first_purchased_at"].isoformat(),
            "last_purchased_at": row["last_purchased_at"].isoformat(),
        }
        for row in rows
    ]


async def medication_rankings(
    session: AsyncSession,
    customer_id: uuid.UUID,
    *,
    allowed_branch_ids: Collection[uuid.UUID] | None = None,
    top_n: int = 5,
) -> dict[str, list[dict[str, object]]]:
    """The top medicines by value and by times bought, over EVERYTHING this person bought.

    WHY THIS IS NOT medication_history(). The history is a PAGE - newest purchase first, capped
    at PROFILE_SECTION_LIMIT - because the profile shows a list a person scrolls. Ranking a page
    answers a different question than the one asked: for a customer with more than a page of
    distinct medicines, "top by value" is the top of the most recent hundred purchases, and a
    medicine they spent a fortune on two years ago never appears. Raising the cap is the same
    defect with a bigger number, and it gets slower as the pharmacy gets older.

    So the database orders the whole aggregate, each list with its own LIMIT, and both travel in
    ONE statement: a screen cannot then show a value ranking from one moment beside a times
    ranking from another.

    The aggregate is `_PURCHASE_AGG_CTE`, shared with the history, so a cancelled invoice or a
    returned pack is treated the same way in both.
    """
    capped = min(max(top_n, 1), 50)
    scope_branches = None if allowed_branch_ids is None else [str(b) for b in allowed_branch_ids]
    rows = (
        (
            await session.execute(
                text(
                    f"{_PURCHASE_AGG_CTE}, "  # noqa: S608 - module constant CTE, no user input
                    "by_value AS ("
                    "  SELECT a.*, 'value' AS kind FROM agg a "
                    "  ORDER BY a.value_total DESC, a.medication_id LIMIT :n"
                    "), by_times AS ("
                    "  SELECT a.*, 'times' AS kind FROM agg a "
                    "  ORDER BY a.times_purchased DESC, a.value_total DESC, a.medication_id "
                    "  LIMIT :n"
                    "), ranked AS ("
                    "  SELECT * FROM by_value UNION ALL SELECT * FROM by_times"
                    ") "
                    "SELECT r.kind, r.medication_id, r.name, r.value_total, r.times_purchased, "
                    "       r.quantity_smallest_total, r.last_purchased_at, "
                    "       su.name_ar AS smallest_unit "
                    "FROM ranked r "
                    "LEFT JOIN LATERAL ("
                    "  SELECT mp.name_ar FROM medication_packaging mp "
                    "  WHERE mp.medication_id = r.medication_id AND mp.is_deleted = FALSE "
                    "  ORDER BY mp.level DESC LIMIT 1"
                    ") su ON TRUE"
                ),
                {"cid": str(customer_id), "n": capped, "scope_branches": scope_branches},
            )
        )
        .mappings()
        .all()
    )
    out: dict[str, list[dict[str, object]]] = {"by_value": [], "by_times": []}
    for row in rows:
        out["by_value" if row["kind"] == "value" else "by_times"].append(
            {
                "medication_id": str(row["medication_id"]),
                "name": row["name"],
                "times_purchased": int(row["times_purchased"]),
                "value_total": str(to_piastre(Decimal(row["value_total"]))),
                "quantity_smallest_total": str(row["quantity_smallest_total"]),
                "smallest_unit": row["smallest_unit"],
                "last_purchased_at": row["last_purchased_at"].isoformat(),
            }
        )
    return out


# ------------------------------- the profile -------------------------------


async def _returned_quantities(session: AsyncSession, line_ids: list[str]) -> dict[str, Decimal]:
    """How much of each invoice line has already come back, in the line's own unit.

    One grouped query over the lines already on the page. A correlated subquery per line would
    answer the same thing with a round trip per row, and the profile is the read that runs on
    every customer the counter opens.
    """
    if not line_ids:
        return {}
    rows = (
        await session.execute(
            text(
                "SELECT ri.invoice_item_id, SUM(ri.quantity) AS quantity "
                "FROM return_items ri "
                "WHERE ri.invoice_item_id = ANY(CAST(:ids AS uuid[])) "
                "AND ri.is_deleted = FALSE "
                "GROUP BY ri.invoice_item_id"
            ),
            {"ids": line_ids},
        )
    ).mappings()
    return {str(row["invoice_item_id"]): row["quantity"] for row in rows}


async def _ledger_total(session: AsyncSession, *, customer_id: uuid.UUID) -> Decimal:
    """The customer's receivables balance: the sum of every ledger entry they have.

    One aggregate, no page: `customer_ledger_entries` is append-only and the balance is its
    sum (receivables_service.balance reads the same way), so the profile and the statement
    cannot disagree about a number the credit limit is checked against.
    """
    total = (
        await session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM customer_ledger_entries "
                "WHERE customer_id = :cid AND is_deleted = FALSE"
            ),
            {"cid": str(customer_id)},
        )
    ).scalar_one()
    return to_piastre(Decimal(total))


async def _store_credit_total(session: AsyncSession, *, customer_id: uuid.UUID) -> Decimal:
    """Store credit the pharmacy is holding for this customer, over the whole ledger."""
    total = (
        await session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM customer_store_credit_entries "
                "WHERE customer_id = :cid AND is_deleted = FALSE"
            ),
            {"cid": str(customer_id)},
        )
    ).scalar_one()
    return to_piastre(Decimal(total))


def _scope_clause(
    column: str, allowed_branch_ids: Collection[uuid.UUID] | None
) -> tuple[str, dict[str, Any]]:
    """A branch filter for raw SQL: absent means every branch the caller may see."""
    if allowed_branch_ids is None:
        return "", {}
    ids = [str(b) for b in allowed_branch_ids]
    if not ids:
        return " AND FALSE", {}
    return f" AND {column} = ANY(CAST(:scope_branches AS uuid[]))", {"scope_branches": ids}


async def profile(
    session: AsyncSession,
    customer: Customer,
    *,
    allowed_branch_ids: Collection[uuid.UUID] | None = None,
    limit: int = PROFILE_SECTION_LIMIT,
    reveal_pii: bool = False,
    may_reveal: bool | None = None,
    include_history: bool = True,
) -> dict[str, object]:
    """Everything one screen needs to say what happened to this person.

    THE ERASED SUBJECT IS THE FIRST BRANCH, NOT AN AFTERTHOUGHT. Everything below reads
    rows that still exist after an erasure - invoices, returns, prescriptions - and each
    of them names a medicine this person took. Returning them for an anonymised account
    would rebuild, one line at a time, exactly the history the erasure removed, so the
    response stops at the fact of the erasure and the account's non-identifying state.

    Six reads, each capped: the page is a glance at a counter, not an export. Sections the
    schema cannot fill (there is no diagnosis table, no appointment log) are absent rather
    than invented.
    """
    subject = customer.subject
    base = detail(customer, reveal_pii=reveal_pii, may_reveal=may_reveal)
    # WHAT A PERSON BOUGHT IS HEALTH DATA (spec 5.6, and section 11 on least privilege). The
    # profile itself stays readable by every role that can find a customer - the counter needs
    # the name, the phone and what is owed - but the MEDICINES come out unless the caller holds
    # customers.history.view. The invoices stay, with their numbers, totals and status, because
    # a cashier taking a payment has to see what is owed; the LINES are what name a diagnosis.
    # The clinical record (allergies, conditions) stays visible: an allergy is a safety warning
    # at the point of sale, and hiding it from the person serving the queue would trade one
    # harm for a worse one.
    account = {
        "credit_limit": str(customer.credit_limit) if customer.credit_limit is not None else None,
        "balance": "0.00",
        "available_credit": None,
        "store_credit_balance": "0.00",
        "is_active": bool(customer.is_active),
    }

    if subject.is_anonymised:
        erased_at = subject.anonymised_at.isoformat() if subject.anonymised_at else None
        # THE DEBT SURVIVES THE ERASURE. Erasing a person removes who they are, not what they
        # owe: the ledger rows are financial records the pharmacy keeps on a basis of their own,
        # and this branch used to answer 0.00 for every erased account - a plausible number
        # that told a manager an erased customer owed nothing. The balance and the store credit
        # are sums of money, not identifiers, so they are read here like everywhere else.
        erased_balance = await _ledger_total(session, customer_id=customer.id)
        erased_store_credit = await _store_credit_total(session, customer_id=customer.id)
        erased_account = {
            **account,
            "balance": str(erased_balance),
            "store_credit_balance": str(erased_store_credit),
        }
        if customer.credit_limit is not None:
            erased_account["available_credit"] = str(
                to_piastre(Decimal(customer.credit_limit) - erased_balance)
            )
        # THE SAFETY WARNING SURVIVES THE ERASURE (plan 4.2, decided 30 Dec 2026). This page used
        # to answer an empty clinical record for an erased person, because the erasure deleted the
        # rows. The rows now stay as markers, and hiding them here would undo the decision at the
        # one screen that has to show it: the person at the counter may still be handed a drug
        # that harmed them, and "identity erased" does not make that safe. What is returned is the
        # marker - kind kept, label replaced, no severity, no note, no name.
        kept_flags = await list_clinical_flags(session, customer_id=customer.id)
        return {
            "customer": {
                **base,
                "name": None,
                "phone": None,
                "national_id": None,
                "insurance_number": None,
                "notes": None,
            },
            "is_anonymised": True,
            "erased_at": erased_at,
            "history_withheld": not include_history,
            "account": erased_account,
            "clinical": {
                "allergies": [f for f in kept_flags if f["kind"] == "allergy"],
                "conditions": [f for f in kept_flags if f["kind"] == "condition"],
                "identity_erased": True,
            },
            "invoices": [],
            "prescriptions": [],
            "returns": [],
            "loyalty": {"balance": 0, "transactions": []},
            "ledger": [],
            "store_credit": [],
            "last_interaction_at": None,
        }

    cid = str(customer.id)
    capped = min(max(limit, 1), MAX_PAGE_SIZE)

    inv_scope, inv_params = _scope_clause("i.branch_id", allowed_branch_ids)
    invoices = (
        (
            await session.execute(
                text(
                    f"SELECT i.id, i.invoice_number, i.created_at, i.total, i.currency_code, "  # noqa: S608 - scope fragment is an internal allowlist; every value is bound
                    f"       i.status, i.payment_method "
                    f"FROM invoices i "
                    f"WHERE i.customer_id = :cid AND i.is_deleted = FALSE{inv_scope} "
                    f"ORDER BY i.created_at DESC, i.id DESC LIMIT :lim"
                ),
                {"cid": cid, "lim": capped, **inv_params},
            )
        )
        .mappings()
        .all()
    )
    invoice_ids = [str(row["id"]) for row in invoices]
    invoice_lines: dict[str, list[dict[str, object]]] = {}
    if invoice_ids:
        raw_lines = (
            (
                await session.execute(
                    # THE SOLD NAME WINS, THE CATALOGUE IS THE FALLBACK, AND THE LINE SAYS
                    # WHICH. invoice_items.sold_name is written by the SALE path (the sales
                    # lane's 20261223000800) as exactly what the receipt printed, so renaming
                    # a medicine cannot rewrite a history that already happened. A line written
                    # before that column existed has no sold name and the truth is gone: the
                    # read answers with the catalogue and marks the line `as_sold: false`
                    # rather than passing today's name off as the name on the receipt.
                    text(
                        "SELECT ii.id, ii.invoice_id, "
                        "       COALESCE(ii.sold_name, m.trade_name_ar, m.trade_name) AS name, "
                        "       m.trade_name AS name_en, "
                        "       m.scientific_name, "
                        "       m.strength, "
                        "       m.dosage_form, "
                        "       COALESCE(p.name_ar, '') AS unit, "
                        "       ii.quantity, ii.unit_price, ii.line_total, "
                        "       (ii.sold_name IS NOT NULL) AS as_sold, "
                        "       COALESCE((SELECT SUM(ri.quantity) FROM return_items ri "
                        "                 WHERE ri.invoice_item_id = ii.id "
                        "                   AND ri.is_deleted = FALSE), 0) AS returned_quantity "
                        "FROM invoice_items ii "
                        "JOIN medications m ON m.id = ii.medication_id "
                        "LEFT JOIN medication_packaging p ON p.id = ii.packaging_id "
                        "WHERE ii.invoice_id = ANY(CAST(:ids AS uuid[])) AND ii.is_deleted = FALSE "
                        "ORDER BY ii.line_no NULLS LAST, ii.created_at, ii.id"
                    ),
                    {"ids": invoice_ids},
                )
            )
            .mappings()
            .all()
        )
        for line in raw_lines:
            invoice_lines.setdefault(str(line["invoice_id"]), []).append(
                {
                    "name": line["name"],
                    "name_en": line["name_en"],
                    "scientific_name": line["scientific_name"],
                    "strength": line["strength"],
                    "dosage_form": line["dosage_form"],
                    "unit": line["unit"],
                    "quantity": str(line["quantity"]),
                    "unit_price": str(line["unit_price"]),
                    "line_total": str(line["line_total"]),
                    # "WAS IT RETURNED" IS A FACT ABOUT THE LINE, not something the screen can
                    # work out from a separate returns list: a partial return names a line, and
                    # one query over the ids already on this page answers it without a per-line
                    # round trip.
                    # Three decimals, like every quantity column: a client that prints the
                    # string must not see "0" on one line and "0.000" on the next.
                    # Three decimals, like every quantity column: COALESCE gives an integer
                    # zero when nothing came back, and a client that printed the raw string
                    # would show "0" on one line and "0.000" on the next.
                    "returned_quantity": str(
                        Decimal(line["returned_quantity"]).quantize(
                            Decimal("0.001"), rounding=ROUND_HALF_UP
                        )
                    ),
                    "as_sold": bool(line["as_sold"]),
                }
            )

    rx_scope, rx_params = _scope_clause("p.branch_id", allowed_branch_ids)
    prescriptions = (
        (
            await session.execute(
                text(
                    f"SELECT p.id, p.reference, p.prescription_date, p.valid_until, p.status, "  # noqa: S608 - scope fragment is an internal allowlist; every value is bound
                    f"       p.doctor_name, p.created_at "
                    f"FROM prescriptions p "
                    f"WHERE p.customer_id = :cid AND p.is_deleted = FALSE{rx_scope} "
                    f"ORDER BY p.created_at DESC, p.id DESC LIMIT :lim"
                ),
                {"cid": cid, "lim": capped, **rx_params},
            )
        )
        .mappings()
        .all()
    )
    rx_ids = [str(row["id"]) for row in prescriptions]
    rx_items: dict[str, list[dict[str, object]]] = {}
    if rx_ids:
        for item in (
            await session.execute(
                text(
                    "SELECT pi.prescription_id, COALESCE(m.trade_name_ar, m.trade_name) AS name, "
                    "       m.trade_name AS name_en, pi.prescribed_qty, "
                    "       pi.prescribed_qty_smallest, "
                    "       pi.dispensed_qty_smallest "
                    "FROM prescription_items pi "
                    "JOIN medications m ON m.id = pi.medication_id "
                    "WHERE pi.prescription_id = ANY(CAST(:ids AS uuid[])) "
                    "AND pi.is_deleted = FALSE "
                    "ORDER BY pi.created_at, pi.id"
                ),
                {"ids": rx_ids},
            )
        ).mappings():
            rx_items.setdefault(str(item["prescription_id"]), []).append(
                {
                    "name": item["name"],
                    "name_en": item["name_en"],
                    "prescribed": str(item["prescribed_qty"]),
                    "prescribed_smallest": str(item["prescribed_qty_smallest"]),
                    "dispensed_smallest": str(item["dispensed_qty_smallest"]),
                    "is_dispensed": Decimal(item["dispensed_qty_smallest"]) > 0,
                }
            )

    ret_scope, ret_params = _scope_clause("r.branch_id", allowed_branch_ids)
    returns = (
        (
            await session.execute(
                # TWO INDEX-FRIENDLY HALVES, NOT ONE OR. A credit note reaches a customer
                # either directly (returns.customer_id, newer rows) or through the invoice it
                # credits. Written as one OR the planner cannot use either index and reads
                # every return the pharmacy ever issued: measured at 20,006 invoices and 2,000
                # returns, the OR form was a sequential scan plus a hash join (3.97 ms), and
                # it grows with the table rather than with the customer. The UNION of two
                # indexed reads is the same answer in the shape the indexes can serve.
                text(
                    f"SELECT * FROM ("  # noqa: S608 - scope fragment is an internal allowlist; every value is bound
                    f"  SELECT r.id, r.return_number, r.created_at, r.total, r.currency_code, "
                    f"         r.reason, r.refund_method, i.invoice_number "
                    f"  FROM returns r JOIN invoices i ON i.id = r.original_invoice_id "
                    f"  WHERE r.customer_id = :cid AND r.is_deleted = FALSE{ret_scope} "
                    f"  UNION "
                    f"  SELECT r.id, r.return_number, r.created_at, r.total, r.currency_code, "
                    f"         r.reason, r.refund_method, i.invoice_number "
                    f"  FROM returns r JOIN invoices i ON i.id = r.original_invoice_id "
                    f"  WHERE i.customer_id = :cid AND r.is_deleted = FALSE{ret_scope} "
                    f") x ORDER BY x.created_at DESC, x.id DESC LIMIT :lim"
                ),
                {"cid": cid, "lim": capped, **ret_params},
            )
        )
        .mappings()
        .all()
    )
    return_ids = [str(row["id"]) for row in returns]
    return_lines: dict[str, list[dict[str, object]]] = {}
    if return_ids:
        for line in (
            await session.execute(
                text(
                    "SELECT ri.return_id, COALESCE(m.trade_name_ar, m.trade_name) AS name, "
                    "       m.trade_name AS name_en, ri.quantity, ri.line_total "
                    "FROM return_items ri JOIN medications m ON m.id = ri.medication_id "
                    "WHERE ri.return_id = ANY(CAST(:ids AS uuid[])) AND ri.is_deleted = FALSE"
                ),
                {"ids": return_ids},
            )
        ).mappings():
            return_lines.setdefault(str(line["return_id"]), []).append(
                {
                    "name": line["name"],
                    "name_en": line["name_en"],
                    "quantity": str(line["quantity"]),
                    "line_total": str(line["line_total"]),
                }
            )

    loyalty_rows, _ = await list_loyalty(session, customer_id=customer.id, limit=capped)

    ledger = (
        (
            await session.execute(
                text(
                    # THE TOTAL IS THE WHOLE LEDGER, AND IT COSTS NO EXTRA QUERY. A window sum
                    # is computed over the filtered set BEFORE the LIMIT, so one statement gives
                    # the page and the balance together - which is also why the balance can no
                    # longer be a fact about the newest hundred entries.
                    "SELECT entry_type, amount, business_day, created_at, note, method, "
                    "       SUM(amount) OVER () AS ledger_total "
                    "FROM customer_ledger_entries "
                    "WHERE customer_id = :cid AND is_deleted = FALSE "
                    "ORDER BY created_at DESC, id DESC LIMIT :lim"
                ),
                {"cid": cid, "lim": capped},
            )
        )
        .mappings()
        .all()
    )
    # THE BALANCE IS THE WHOLE LEDGER, NOT THE PAGE ABOVE. `ledger` is capped at
    # PROFILE_SECTION_LIMIT so the page stays a glance, and summing it made the balance a
    # fact about the newest hundred entries: a customer with 130 collections read 100 of
    # them, and one with a single credit sale and 99 collections read zero. The two numbers
    # on this page disagreed with the statement screen and with the credit-limit check, on
    # the same customer, in the same second. The sum is asked of the database (one indexed
    # aggregate over customer_id) and the list stays a page.
    balance = to_piastre(Decimal(ledger[0]["ledger_total"])) if ledger else Decimal("0.00")
    if customer.credit_limit is not None:
        account["available_credit"] = str(to_piastre(Decimal(customer.credit_limit) - balance))

    store_credit = (
        (
            await session.execute(
                text(
                    "SELECT entry_type, amount, created_at, "
                    "       SUM(amount) OVER () AS store_total "
                    "FROM customer_store_credit_entries "
                    "WHERE customer_id = :cid AND is_deleted = FALSE "
                    "ORDER BY created_at DESC, id DESC LIMIT :lim"
                ),
                {"cid": cid, "lim": capped},
            )
        )
        .mappings()
        .all()
    )
    # The same rule as the ledger balance, for the same reason: the list is capped, the
    # balance is not. Store credit is money the pharmacy holds for the customer, and a
    # balance that drops the oldest hundred entries is money the customer cannot spend.
    store_balance = (
        to_piastre(Decimal(store_credit[0]["store_total"])) if store_credit else Decimal("0.00")
    )

    flags = await list_clinical_flags(session, customer_id=customer.id)

    stamps = [
        row["created_at"]
        for row in (*invoices, *prescriptions, *returns, *ledger)
        if row.get("created_at") is not None
    ]
    last_interaction = max(stamps).isoformat() if stamps else None

    return {
        "customer": base,
        "is_anonymised": False,
        "erased_at": None,
        "account": {
            **account,
            "balance": str(to_piastre(balance)),
            "store_credit_balance": str(to_piastre(store_balance)),
        },
        "clinical": {
            "allergies": [f for f in flags if f["kind"] == "allergy"],
            "conditions": [f for f in flags if f["kind"] == "condition"],
        },
        "history_withheld": not include_history,
        "invoices": [
            {
                "id": str(row["id"]),
                "invoice_number": row["invoice_number"],
                "created_at": row["created_at"].isoformat(),
                "total": str(row["total"]),
                "currency_code": row["currency_code"],
                "status": row["status"],
                "payment_method": row["payment_method"],
                "lines": invoice_lines.get(str(row["id"]), []) if include_history else [],
            }
            for row in invoices
        ],
        "prescriptions": (
            []
            if not include_history
            else [
                {
                    "id": str(row["id"]),
                    "reference": row["reference"],
                    "prescription_date": row["prescription_date"].isoformat(),
                    "valid_until": row["valid_until"].isoformat(),
                    "status": row["status"],
                    "doctor_name": row["doctor_name"],
                    "created_at": row["created_at"].isoformat(),
                    "items": rx_items.get(str(row["id"]), []),
                }
                for row in prescriptions
            ]
        ),
        "returns": [
            {
                "id": str(row["id"]),
                "return_number": row["return_number"],
                "created_at": row["created_at"].isoformat(),
                "total": str(row["total"]),
                "currency_code": row["currency_code"],
                "reason": row["reason"],
                "refund_method": row["refund_method"],
                "invoice_number": row["invoice_number"],
                "lines": return_lines.get(str(row["id"]), []) if include_history else [],
            }
            for row in returns
        ],
        "loyalty": {"balance": int(customer.loyalty_points), "transactions": loyalty_rows},
        "ledger": [
            {
                "entry_type": row["entry_type"],
                "amount": str(row["amount"]),
                "business_day": row["business_day"].isoformat(),
                "created_at": row["created_at"].isoformat(),
                "note": row["note"],
                "method": row["method"],
            }
            for row in ledger
        ],
        "store_credit": [
            {
                "entry_type": row["entry_type"],
                "amount": str(row["amount"]),
                "created_at": row["created_at"].isoformat(),
            }
            for row in store_credit
        ],
        "last_interaction_at": last_interaction,
    }
