"""An approved opening balance is a fact at the database, not only in the router.

THE DEFECT THIS COVERS. `opening_balances` carried no trigger at all, and `app_user` held INSERT,
SELECT, UPDATE and DELETE on it. The router exposes state, export, draft, approve and reverse and
no edit or delete route, so the API path was closed - and the guarantee was application-level
only. Measured on the migrated database: `pg_trigger` had nothing for the table, and
`information_schema.role_table_grants` still gave the application role DELETE.

What that left open: an approved balance - the first term of every statement that follows it - and
the reversal computed from its stored lines could be rewritten or deleted by direct SQL, and the
ledger entries it posted would then describe a claim nobody approved.

THE PATTERN IS THE ONE `supplier_ledger_entries` ALREADY CARRIES (20261230000100): a trigger pair
that fires for every role including the owner, and a privilege the least-privilege application role
no longer holds. What is asserted here is both layers, plus the one thing a guard must not do -
refuse the product's own workflows, which are a draft replaced in place, an approval, and a
reversal.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.services import opening_balance_service as svc


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _customer(db_session: AsyncSession) -> uuid.UUID:
    return (
        await db_session.execute(
            text(
                "WITH s AS (INSERT INTO data_subjects (full_name) VALUES (:n) RETURNING id) "
                "INSERT INTO customers (subject_id) SELECT id FROM s RETURNING id"
            ),
            {"n": f"عميل {uuid.uuid4().hex[:6]}"},
        )
    ).scalar_one()


async def _approved(db_session: AsyncSession, actor: User, branch: Branch) -> uuid.UUID:
    party = await _customer(db_session)
    draft = await svc.save_draft(
        db_session,
        actor=actor,
        branch_id=branch.id,
        side="customer",
        lines=[svc.OpeningLine(party_id=party, amount=Decimal("120.00"))],
        switch_date=dt.date(2026, 12, 18),
        currency_code="EGP",
        note="cutover",
    )
    approved = await svc.approve(db_session, actor=actor, balance_id=uuid.UUID(draft["id"]))
    assert approved["state"] == "approved"
    return uuid.UUID(draft["id"])


async def _row(db_session: AsyncSession, balance_id: uuid.UUID) -> dict[str, object]:
    row = (
        (
            await db_session.execute(
                text(
                    "SELECT status, total_amount, lines, reversed_at"
                    " FROM opening_balances WHERE id = :i"
                ).bindparams(i=balance_id)
            )
        )
        .mappings()
        .one()
    )
    return dict(row)


async def test_an_approved_balance_cannot_be_rewritten(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    balance_id = await _approved(db_session, actor, branch)

    # Each probe is a whole statement, scoped to the row this test seeded: the shared-state scan
    # (scripts/check-test-isolation.py) reads a statement's literal text, and an interpolated one
    # hides its own WHERE from it.
    probes = (
        (
            "total_amount",
            "UPDATE opening_balances SET total_amount = 9999.00 WHERE id = :i",
        ),
        ("lines", "UPDATE opening_balances SET lines = '[]'::JSONB WHERE id = :i"),
        (
            "switch_date",
            "UPDATE opening_balances SET switch_date = DATE '2020-01-01' WHERE id = :i",
        ),
        ("status", "UPDATE opening_balances SET status = 'draft' WHERE id = :i"),
    )
    for column, statement in probes:
        with pytest.raises(DBAPIError) as refused:
            async with db_session.begin_nested():
                await db_session.execute(text(statement), {"i": balance_id})
        detail = f"opening_balances accepted an UPDATE of {column}: {refused.value}"
        assert "append-only" in str(refused.value), detail

    row = await _row(db_session, balance_id)
    assert row["status"] == "approved", f"the approved row was moved to {row['status']}"
    detail = f"the approved total moved to {row['total_amount']}"
    assert Decimal(str(row["total_amount"])) == Decimal("120.00"), detail


async def test_an_approved_balance_cannot_be_deleted(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    balance_id = await _approved(db_session, actor, branch)

    with pytest.raises(DBAPIError) as refused:
        async with db_session.begin_nested():
            await db_session.execute(
                text("DELETE FROM opening_balances WHERE id = :i"), {"i": balance_id}
            )
    detail = f"opening_balances accepted a DELETE: {refused.value}"
    assert "append-only" in str(refused.value), detail

    row = await _row(db_session, balance_id)
    assert row["status"] == "approved", "the approved row is gone or moved"


async def test_the_application_role_can_no_longer_delete_an_opening_balance(
    db_session: AsyncSession,
) -> None:
    """The second layer: a compromised application credential cannot even ask."""
    grants = (
        await db_session.execute(
            text(
                "SELECT privilege_type FROM information_schema.role_table_grants"
                " WHERE grantee = 'app_user' AND table_name = 'opening_balances'"
                "   AND privilege_type = 'DELETE'"
            )
        )
    ).all()
    assert grants == [], f"app_user still holds DELETE on opening_balances: {grants}"


async def test_the_product_workflows_still_move(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A guard that refuses the product's own transitions is a broken product, not a lock.

    The three the service makes: a draft replaced in place, the approval, and the reversal.
    """
    party = await _customer(db_session)
    first = await svc.save_draft(
        db_session,
        actor=actor,
        branch_id=branch.id,
        side="customer",
        lines=[svc.OpeningLine(party_id=party, amount=Decimal("120.00"))],
        switch_date=dt.date(2026, 12, 18),
        currency_code="EGP",
        note="cutover",
    )
    # The draft is a claim: it is replaced in place, version up.
    second = await svc.save_draft(
        db_session,
        actor=actor,
        branch_id=branch.id,
        side="customer",
        lines=[svc.OpeningLine(party_id=party, amount=Decimal("150.00"))],
        switch_date=dt.date(2026, 12, 18),
        currency_code="EGP",
        note="corrected at cutover",
    )
    assert second["total_amount"] == "150.00", f"the draft would not take a correction: {second}"

    approved = await svc.approve(db_session, actor=actor, balance_id=uuid.UUID(first["id"]))
    assert approved["state"] == "approved"

    reversed_state = await svc.reverse(
        db_session, actor=actor, balance_id=uuid.UUID(first["id"]), reason="wrong figure"
    )
    detail = f"after a reversal the side should read as reversed, and it reads {reversed_state}"
    assert reversed_state["state"] == "reversed", detail
    row = await _row(db_session, uuid.UUID(first["id"]))
    assert row["status"] == "superseded" and row["reversed_at"] is not None
