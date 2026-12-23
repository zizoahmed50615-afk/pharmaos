"""Consolidating two customer accounts into one (spec 5.1, "دمج السجلات المكررة").

WHY THIS IS A SERVICE AND NOT A FEW UPDATES IN A ROUTE. A merge touches nine tables, two money
ledgers that the database refuses to let anyone rewrite, and a loyalty balance that is derived
from its own ledger. Half of it succeeding is worse than none of it: an invoice pointing at the
survivor with the debt still on the source is a customer who owes money nobody can see.

THE RULES, each one a refusal rather than a repair:

* the two records must be two records, neither deleted, neither already merged;
* an erased person is not merged - there is no identity left to consolidate, and moving their
  history onto a living account would rebuild exactly what the erasure removed;
* two different national IDs are two different people. A shared phone is what usually causes a
  duplicate, so the national ID is the one field that can say "this is not a duplicate";
* the balance moves by TRANSFER ENTRIES, because both money ledgers are append-only at the
  database level. One row per open document (so the debt still names the invoice that created
  it), plus one residual row for credit no document can claim, and the exact negation on the
  source. The sum is conserved and the source reads zero;
* the source is KEPT and pointed at the survivor. Its invoices still resolve, and a search that
  finds it can say where the person went.

IDEMPOTENT BY STATE, NOT BY A KEY. A merge that has already happened answers with the same
summary and `already_merged: true` instead of moving the money a second time - the second call
is a client retry, and a retry that doubles a balance is the failure this whole module exists
to prevent.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    Customer,
    CustomerBranch,
    CustomerClinicalFlag,
    CustomerLedgerEntry,
    CustomerStoreCreditEntry,
    DataSubject,
    LoyaltyTransaction,
    User,
)
from pharmaos_api.money import to_piastre
from pharmaos_api.services import audit_service
from pharmaos_api.timeutil import pharmacy_today

#: The tables that point at a customer, and the ones a merge repoints. Named here rather than
#: inline so the set is one list a reviewer can check against the schema.
_REPOINT = (
    ("invoices", "customer_id"),
    ("returns", "customer_id"),
    ("prescriptions", "customer_id"),
    ("parked_sales", "customer_id"),
)


async def _locked(session: AsyncSession, customer_id: uuid.UUID) -> Customer:
    customer = (
        await session.execute(
            select(Customer).where(Customer.id == customer_id).with_for_update()
        )
    ).scalar_one_or_none()
    if customer is None or customer.is_deleted:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Customer not found.")
    return customer


def _transfer_branch(customer: Customer, branch_ids: list[uuid.UUID]) -> uuid.UUID:
    """Which branch a transfer row is recorded in.

    A ledger row needs a branch, and a merge is an act, not a sale: it happened wherever the
    person doing it works. The target's own membership is the honest answer, and a customer with
    no branch at all cannot carry money - which is a refusal, not a default of "some branch".
    """
    if not branch_ids:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                "Neither account belongs to a branch, so the balance cannot be recorded. "
                "Assign the surviving customer to a branch first."
            ),
        )
    return sorted(branch_ids)[0]


async def _branch_ids(session: AsyncSession, customer_id: uuid.UUID) -> list[uuid.UUID]:
    return list(
        (
            await session.execute(
                select(CustomerBranch.branch_id).where(
                    CustomerBranch.customer_id == customer_id,
                    CustomerBranch.is_deleted.is_(False),
                )
            )
        ).scalars()
    )


async def _move_balance(
    session: AsyncSession,
    *,
    actor: User,
    source: Customer,
    target: Customer,
    reason: str,
) -> dict[str, str]:
    """Carry the receivables balance across, document by document.

    The documents come from the receivables ageing read, which is the same rule the statement
    screen uses - so the split the merge writes is the split a manager already sees. A row per
    document keeps "which invoice is this debt" answerable on the survivor; a single lump would
    have lost it.
    """
    from pharmaos_api.services import receivables_service

    balance = await receivables_service.balance(session, source.id)
    ageing = await receivables_service.ageing(session, customer_id=source.id)
    documents = [d for d in ageing["documents"] if Decimal(d["outstanding"]) > 0]
    branch_ids = await _branch_ids(session, target.id) or await _branch_ids(session, source.id)
    branch_id = _transfer_branch(target, branch_ids)
    today = pharmacy_today()

    moved = Decimal("0.00")
    for document in documents:
        amount = Decimal(document["outstanding"])
        moved += amount
        session.add(
            CustomerLedgerEntry(
                branch_id=branch_id,
                customer_id=target.id,
                entry_type="merge_transfer",
                business_day=today,
                amount=amount,
                invoice_id=uuid.UUID(document["invoice_id"]) if document["invoice_id"] else None,
                note=f"رصيد مدموج من حساب آخر: {reason}"[:200],
                created_by=actor.id,
            )
        )
        session.add(
            CustomerLedgerEntry(
                branch_id=branch_id,
                customer_id=source.id,
                entry_type="merge_transfer",
                business_day=today,
                amount=-amount,
                invoice_id=uuid.UUID(document["invoice_id"]) if document["invoice_id"] else None,
                note=f"رصيد منقول إلى الحساب المدموج: {reason}"[:200],
                created_by=actor.id,
            )
        )
    # Whatever the documents could not claim - a customer in credit - moves as one row with no
    # document, because no invoice can own it.
    residual = to_piastre(balance - moved)
    if residual != 0:
        session.add(
            CustomerLedgerEntry(
                branch_id=branch_id,
                customer_id=target.id,
                entry_type="merge_transfer",
                business_day=today,
                amount=residual,
                note=f"رصيد مدموج من حساب آخر: {reason}"[:200],
                created_by=actor.id,
            )
        )
        session.add(
            CustomerLedgerEntry(
                branch_id=branch_id,
                customer_id=source.id,
                entry_type="merge_transfer",
                business_day=today,
                amount=-residual,
                note=f"رصيد منقول إلى الحساب المدموج: {reason}"[:200],
                created_by=actor.id,
            )
        )
    await session.flush()

    source_after = await receivables_service.balance(session, source.id)
    target_after = await receivables_service.balance(session, target.id)
    if source_after != 0:
        # A merge that leaves a balance behind is a defect in this function, and it must not
        # commit: the two accounts would both claim the same money or lose some of it.
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            500,
            message=(
                "The merge left a balance on the source account; nothing was saved. "
                f"source={source_after} target={target_after}"
            ),
        )
    return {
        "balance_moved": str(balance),
        "documents_moved": str(len(documents)),
    }


async def _move_store_credit(
    session: AsyncSession, *, actor: User, source: Customer, target: Customer, reason: str
) -> Decimal:
    balance = Decimal(
        (
            await session.execute(
                select(func.coalesce(func.sum(CustomerStoreCreditEntry.amount), 0)).where(
                    CustomerStoreCreditEntry.customer_id == source.id,
                    CustomerStoreCreditEntry.is_deleted.is_(False),
                )
            )
        ).scalar_one()
    )
    if balance == 0:
        return balance
    branch_ids = await _branch_ids(session, target.id) or await _branch_ids(session, source.id)
    branch_id = _transfer_branch(target, branch_ids)
    session.add(
        CustomerStoreCreditEntry(
            branch_id=branch_id,
            customer_id=target.id,
            entry_type="merge_transfer",
            amount=balance,
            created_by=actor.id,
        )
    )
    session.add(
        CustomerStoreCreditEntry(
            branch_id=branch_id,
            customer_id=source.id,
            entry_type="merge_transfer",
            amount=-balance,
            created_by=actor.id,
        )
    )
    await session.flush()
    return balance


async def _move_loyalty(
    session: AsyncSession, *, actor: User, source: Customer, target: Customer, reason: str
) -> int:
    """Move the points, and move the LEDGER with them.

    customers.loyalty_points is derived from loyalty_transactions, so the points move by writing
    the two ledger rows and then setting the derived balances in the same transaction - the same
    discipline every other loyalty movement uses.
    """
    points = int(source.loyalty_points)
    if points == 0:
        return 0
    session.add(
        LoyaltyTransaction(
            customer_id=source.id,
            points_delta=-points,
            txn_type="adjust",
            reason=f"نقل نقاط إلى الحساب المدموج: {reason}"[:200],
            created_by=actor.id,
        )
    )
    session.add(
        LoyaltyTransaction(
            customer_id=target.id,
            points_delta=points,
            txn_type="adjust",
            reason=f"نقاط مدموجة من حساب آخر: {reason}"[:200],
            created_by=actor.id,
        )
    )
    source.loyalty_points = 0
    target.loyalty_points = int(target.loyalty_points) + points
    await session.flush()
    return points


async def merge(
    session: AsyncSession,
    *,
    actor: User,
    target: Customer,
    duplicate_id: uuid.UUID,
    reason: str,
) -> dict[str, Any]:
    """Consolidate `duplicate_id` into `target`. Caller commits."""
    if duplicate_id == target.id:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="A customer cannot be merged into itself.",
        )
    # LOCK IN A STABLE ORDER, or two merges of the same pair deadlock each other.
    # The two rows are then fetched BY THEIR OWN IDS: sorting says which lock comes first, not
    # which record is the source, and taking the second of the sorted pair as "the source"
    # silently made the target its own duplicate whenever the target's id sorted lower.
    first, second = sorted((target.id, duplicate_id), key=str)
    await _locked(session, first)
    await _locked(session, second)
    source = await _locked(session, duplicate_id)
    target = await _locked(session, target.id)

    if source.merged_into_id == target.id:
        # A retry, not a second merge. The money already moved once.
        return {
            "target_id": str(target.id),
            "duplicate_id": str(source.id),
            "already_merged": True,
            "balance_moved": "0.00",
            "documents_moved": "0",
            "points_moved": 0,
            "store_credit_moved": "0.00",
            "records_moved": 0,
        }
    if source.merged_into_id is not None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                "This account was already merged into another one; merge that one instead, "
                "or undo it there."
            ),
        )
    if target.merged_into_id is not None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message="The surviving account is itself merged into another one.",
        )
    if source.subject.is_anonymised:
        raise ApiError(
            ErrorCode.CUSTOMER_ERASED,
            409,
            message=(
                "This person's data was erased, so there is no identity to consolidate. "
                "Merging it would rebuild the history the erasure removed."
            ),
        )
    # TWO NATIONAL IDS THAT DIFFER ARE TWO PEOPLE. A shared phone is the usual cause of a
    # duplicate, so this is the one field that can contradict the merge outright.
    from pharmaos_api.services.customer_service import _safe_decrypt, NATIONAL_ID_CONTEXT

    source_nid = _safe_decrypt(source.subject.national_id_encrypted, context=NATIONAL_ID_CONTEXT)
    target_nid = _safe_decrypt(target.subject.national_id_encrypted, context=NATIONAL_ID_CONTEXT)
    if source_nid and target_nid and source_nid != target_nid:
        raise ApiError(
            ErrorCode.CUSTOMER_DUPLICATE,
            409,
            message=(
                "These two accounts carry different national IDs, so they are different "
                "people. Nothing was merged."
            ),
        )

    moved = 0
    for table, column in _REPOINT:
        result = await session.execute(
            text(f"UPDATE {table} SET {column} = :target WHERE {column} = :source"),  # noqa: S608
            {"target": str(target.id), "source": str(source.id)},
        )
        moved += result.rowcount or 0

    # Branch membership: the union, because a customer readable at two branches stays readable.
    existing = set(await _branch_ids(session, target.id))
    for branch_id in await _branch_ids(session, source.id):
        if branch_id not in existing:
            session.add(
                CustomerBranch(
                    customer_id=target.id, branch_id=branch_id, created_by=actor.id
                )
            )

    # The clinical record moves with the person: an allergy is about the body, not the account.
    await session.execute(
        text(
            "UPDATE customer_clinical_flags SET customer_id = :target WHERE customer_id = :source"
        ),
        {"target": str(target.id), "source": str(source.id)},
    )

    balances = await _move_balance(
        session, actor=actor, source=source, target=target, reason=reason
    )
    store_credit = await _move_store_credit(
        session, actor=actor, source=source, target=target, reason=reason
    )
    points = await _move_loyalty(
        session, actor=actor, source=source, target=target, reason=reason
    )

    # THE LIMIT IS A FACT ABOUT THE PERSON, so it survives if only the duplicate carried one.
    if target.credit_limit is None and source.credit_limit is not None:
        target.credit_limit = source.credit_limit

    source.merged_into_id = target.id
    source.merged_at = dt.datetime.now(dt.UTC)
    source.merge_reason = reason[:200]
    source.is_active = False
    source.updated_by = actor.id
    target.updated_by = actor.id
    await session.flush()

    await audit_service.record(
        session,
        AuditAction.CUSTOMER_MERGED,
        actor=actor,
        entity_type="customer",
        entity_id=target.id,
        metadata={
            "merged_customer_id": str(source.id),
            "reason": reason,
            "records_moved": moved,
            "balance_moved": balances["balance_moved"],
            "documents_moved": balances["documents_moved"],
            "points_moved": points,
            "store_credit_moved": str(store_credit),
        },
    )
    return {
        "target_id": str(target.id),
        "duplicate_id": str(source.id),
        "already_merged": False,
        "balance_moved": balances["balance_moved"],
        "documents_moved": balances["documents_moved"],
        "points_moved": points,
        "store_credit_moved": str(store_credit),
        "records_moved": moved,
    }


async def assert_not_merged(customer: Customer, *, action: str) -> None:
    """Refuse a WRITE on an account that has been consolidated into another.

    A merged account is a historical record. Taking money against it, or adjusting its loyalty,
    would put value on a record no screen shows and no statement reads.
    """
    if customer.merged_into_id is not None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                f"This customer was merged into another account, so it cannot be used for "
                f"{action}. Use the surviving account."
            ),
            details={"merged_into_id": str(customer.merged_into_id)},
        )
