"""A shift close needs a written reason for any cash difference.

The owner's rule, accepted 2026-12-14 23:50 EET with «خلاص ضيف كل حاجة بالصور»:
"shift close (cash reconciliation, written reason for any difference)". Source:
/memory/knowledge/decisions/pharmaos-ui-pharma-sync-structure.md.

Before this change the service computed expected/counted/discrepancy, froze them
and stored a note only if one happened to be supplied, so a drawer could close
with a difference of any size and no explanation.

What is asserted here, in order:
  1. a difference with no note is refused, and nothing is frozen;
  2. the session stays open and the count is still the cashier's to explain;
  3. the same count with a note closes, with the discrepancy frozen;
  4. the refusal names the DIRECTION (short / over), not only the size;
  5. a zero difference still closes with no note at all.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Branch, CashSession, User
from pharmaos_api.services import cashier_service
from tests.drawer_support import open_drawer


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


async def _open(db_session: AsyncSession, actor: User, branch: Branch, opening: str):
    return await open_drawer(db_session, actor, branch.id, Decimal(opening))


async def test_a_difference_without_a_reason_is_refused_and_nothing_is_frozen(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    session = await _open(db_session, actor, branch, "100.00")
    # 90 counted against 100 expected: the drawer is short 10.00.
    with pytest.raises(ApiError) as exc:
        await cashier_service.close_session(
            db_session, actor=actor, cash_session=session, counted_cash=Decimal("90.00")
        )
    assert exc.value.code == ErrorCode.CLOSE_DISCREPANCY_REASON_REQUIRED
    assert exc.value.http_status == 422
    # The sentence names the direction and the size.
    assert "short" in exc.value.message and "10.00" in exc.value.message
    assert exc.value.details == {"direction": "short", "amount": "10.00"}

    # Nothing was frozen, and the session is still the cashier's to explain.
    row = (
        await db_session.execute(select(CashSession).where(CashSession.id == session.id))
    ).scalar_one()
    await db_session.refresh(row)
    assert row.status == "open"
    assert row.closed_at is None
    assert row.counted_cash is None
    assert row.expected_cash is None
    assert row.discrepancy is None
    assert row.closing_notes is None

    # The retry carries the same count, now explained, and it closes.
    closed = await cashier_service.close_session(
        db_session,
        actor=actor,
        cash_session=session,
        counted_cash=Decimal("90.00"),
        notes="  فكة ناقصة عند الصيدلي  ",
    )
    assert closed.status == "closed"
    assert closed.expected_cash == Decimal("100.00")
    assert closed.counted_cash == Decimal("90.00")
    assert closed.discrepancy == Decimal("-10.00")
    assert closed.closing_notes == "فكة ناقصة عند الصيدلي"


async def test_an_overage_names_over_and_also_needs_a_reason(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    session = await _open(db_session, actor, branch, "100.00")
    with pytest.raises(ApiError) as exc:
        await cashier_service.close_session(
            db_session, actor=actor, cash_session=session, counted_cash=Decimal("112.50")
        )
    assert exc.value.code == ErrorCode.CLOSE_DISCREPANCY_REASON_REQUIRED
    assert exc.value.details == {"direction": "over", "amount": "12.50"}
    assert "over" in exc.value.message

    closed = await cashier_service.close_session(
        db_session,
        actor=actor,
        cash_session=session,
        counted_cash=Decimal("112.50"),
        notes="customer left 12.50 change behind",
    )
    assert closed.discrepancy == Decimal("12.50")
    assert closed.closing_notes == "customer left 12.50 change behind"


async def test_a_zero_difference_closes_with_no_note(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The rule is about a difference, not about every close: requiring a note
    every time is how a note field becomes a formality people type 'x' into."""
    session = await _open(db_session, actor, branch, "100.00")
    closed = await cashier_service.close_session(
        db_session, actor=actor, cash_session=session, counted_cash=Decimal("100.00")
    )
    assert closed.status == "closed"
    assert closed.discrepancy == Decimal("0.00")
    assert closed.closing_notes is None


async def test_a_blank_note_is_not_a_reason(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """Whitespace is what a hurried cashier types; it must not pass as an
    explanation."""
    session = await _open(db_session, actor, branch, "100.00")
    with pytest.raises(ApiError) as exc:
        await cashier_service.close_session(
            db_session,
            actor=actor,
            cash_session=session,
            counted_cash=Decimal("95.00"),
            notes="   ",
        )
    assert exc.value.code == ErrorCode.CLOSE_DISCREPANCY_REASON_REQUIRED
    row = (
        await db_session.execute(select(CashSession).where(CashSession.id == session.id))
    ).scalar_one()
    await db_session.refresh(row)
    assert row.status == "open"
