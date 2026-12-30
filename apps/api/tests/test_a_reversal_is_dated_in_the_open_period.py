"""Plan ٥.٣ — a reversal is dated in the OPEN period, never back into a signed month.

THE RULE THIS FILE HOLDS. 20261230000400 let a reversal carry the original's own date, so the pair
netted to zero inside the closed month. That makes a signature meaningless: the figure somebody
signed on the last day of the month can still move afterwards. So the correction is a reversing
entry in the OPEN month, and the closed month's total is exactly what was signed, forever.

WHAT IS ASSERTED, in the order a person meets it:

* a reversal of a row in a closed month LANDS, dated today, in the open month;
* the closed month's total, as the SCREEN reads it, is the same before and after - the number a
  person signed does not move;
* the open month carries both rows, so the correction is visible where it was posted;
* the database refuses a reversal dated into a closed month for a write path that never calls the
  service - `forbid_financial_update` freezes the date, so an INSERT is the only door;
* a CASH reversal of a closed month's row needs a drawer that is open now, and the refusal names
  what is missing and what to do; when one is open, the closed shift's frozen expected_cash and its
  live recomputation stay identical, and the open drawer's expected cash rises by exactly the
  reversal;
* signing a month is a manager's act (`finance.periods`, not `finance.expenses`) and it is in the
  audit trail.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import Branch, Role, User
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import cashier_service, expense_service, period_service
from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """The real branch rule: a membership is stated by the test, never assumed."""


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع ع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def owner(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def category(db_session: AsyncSession, owner: User):
    return await expense_service.create_category(
        db_session, actor=owner, name_ar=f"فئة ع {uuid.uuid4().hex[:6]}"
    )


def _last_month(today: dt.date) -> dt.date:
    """A day in the month before `today` - the month a correction is dated out of."""
    return today.replace(day=1) - dt.timedelta(days=1)


async def _card_expense(
    db_session: AsyncSession, *, owner: User, branch: Branch, category, day: dt.date, amount="75.00"
):
    return await expense_service.create_expense(
        db_session,
        actor=owner,
        branch_id=branch.id,
        expense_category_id=category.id,
        amount=Decimal(amount),
        expense_date=day,
        payment_method="card",
    )


async def _seed_user(db_session: AsyncSession, role_code: str, branch_id: uuid.UUID) -> str:
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    username = f"{role_code}_{uuid.uuid4().hex[:8]}"
    db_session.add(
        User(
            username=username,
            full_name=f"م {role_code}",
            password_hash=hash_password("T3st@user!"),
            role_id=role.id,
        )
    )
    await db_session.flush()
    await db_session.execute(
        text(
            "INSERT INTO user_branches (user_id, branch_id) "
            "SELECT id, :b FROM users WHERE username = :u "
            "ON CONFLICT (user_id, branch_id) DO NOTHING"
        ),
        {"b": branch_id, "u": username},
    )
    await db_session.commit()
    return username


async def _login(client: httpx.AsyncClient, username: str) -> str:
    r = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "T3st@user!"}
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]["csrf_token"]


async def _screen_total(
    client: httpx.AsyncClient, csrf: str, branch: Branch, month: dt.date
) -> Decimal:
    """What the period screen reads for one month - the figure a person signs."""
    r = await client.get(
        f"/api/v1/finance/periods/{month.year}/{month.month}/reading",
        params={"branch_id": str(branch.id)},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    return Decimal(r.json()["data"]["expenses_total"])


async def test_a_reversal_of_a_closed_months_row_lands_in_the_open_month(
    db_session: AsyncSession, owner: User, branch: Branch, category
) -> None:
    today = pharmacy_today()
    closed_day = _last_month(today)
    original = await _card_expense(
        db_session, owner=owner, branch=branch, category=category, day=closed_day
    )
    await db_session.commit()

    await period_service.close_period(db_session, actor=owner, branch_id=branch.id, day=closed_day)
    await db_session.commit()

    reversal = await expense_service.reverse_expense(
        db_session, actor=owner, expense=original, reason="فئة خاطئة"
    )
    await db_session.commit()

    assert reversal.reverses_expense_id == original.id
    assert reversal.amount == -original.amount
    assert reversal.expense_date == today, "the correction is dated in the open month"
    assert reversal.expense_date != original.expense_date


async def test_the_closed_months_total_does_not_move_and_the_open_month_carries_both(
    client: httpx.AsyncClient, db_session: AsyncSession, owner: User, branch: Branch, category
) -> None:
    """The figure a person signed, read from the screen, before and after the correction."""
    today = pharmacy_today()
    closed_day = _last_month(today)
    original = await _card_expense(
        db_session, owner=owner, branch=branch, category=category, day=closed_day, amount="120.00"
    )
    await db_session.commit()
    await period_service.close_period(db_session, actor=owner, branch_id=branch.id, day=closed_day)
    await db_session.commit()

    username = await _seed_user(db_session, "branch_manager", branch.id)
    csrf = await _login(client, username)
    before = await _screen_total(client, csrf, branch, closed_day)

    await expense_service.reverse_expense(
        db_session, actor=owner, expense=original, reason="سعر خاطئ"
    )
    await db_session.commit()

    after = await _screen_total(client, csrf, branch, closed_day)
    assert before == after == Decimal("120.00"), "the signed month's total never moves again"

    # And the correction is where it was posted: the open month carries the reversal and, when the
    # pharmacy re-enters it, the replacement.
    open_month = await _screen_total(client, csrf, branch, today)
    assert open_month == Decimal("-120.00"), "the open month carries the reversal"

    replacement = await _card_expense(
        db_session, owner=owner, branch=branch, category=category, day=today, amount="120.00"
    )
    await db_session.commit()
    assert replacement.expense_date == today
    assert await _screen_total(client, csrf, branch, today) == Decimal("0.00")


async def test_the_database_refuses_a_reversal_dated_into_a_closed_month(
    db_session: AsyncSession, owner: User, branch: Branch, category
) -> None:
    """The second layer: a write path that never loads the service cannot date it back either."""
    today = pharmacy_today()
    closed_day = _last_month(today)
    original = await _card_expense(
        db_session, owner=owner, branch=branch, category=category, day=closed_day
    )
    await db_session.commit()
    await period_service.close_period(db_session, actor=owner, branch_id=branch.id, day=closed_day)
    await db_session.commit()

    with pytest.raises(DBAPIError) as refused:
        async with db_session.begin_nested():
            await db_session.execute(
                text(
                    "INSERT INTO expenses (branch_id, expense_category_id, amount, currency_code,"
                    " expense_date, payment_method, reverses_expense_id, reversal_reason,"
                    " created_by, updated_by)"
                    " VALUES (:b, :c, -75.00, 'EGP', :d, 'card', :orig, 'تصحيح', :u, :u)"
                ),
                {
                    "b": branch.id,
                    "c": category.id,
                    "d": closed_day,
                    "orig": original.id,
                    "u": owner.id,
                },
            )
    assert "closed" in str(refused.value)


async def test_a_cash_reversal_of_a_closed_month_needs_a_drawer_that_is_open_now(
    db_session: AsyncSession, owner: User, branch: Branch, category
) -> None:
    """Cash that comes back goes into a drawer that is open, and the refusal says so.

    Two figures are asserted after the drawer exists, because the phantom this prevents is what
    happens when only one of them is checked: the closed shift's frozen expected_cash and its live
    recomputation must stay identical, and the open drawer must rise by exactly the reversal.
    """
    today = pharmacy_today()
    closed_day = _last_month(today)
    old_drawer = await open_drawer(db_session, owner, branch.id, Decimal("100.00"))
    original = await expense_service.create_expense(
        db_session,
        actor=owner,
        branch_id=branch.id,
        expense_category_id=category.id,
        amount=Decimal("40.00"),
        expense_date=closed_day,
        payment_method="cash",
    )
    # THE DRAWER LINK IS NOT A PARAMETER. create_expense derives it: a cash expense links the
    # ACTOR's open session (expense_service.py, the C5 block), so passing cash_session_id was a
    # TypeError, not a behaviour - the original still lands in old_drawer because that is the drawer
    # open to this actor at this moment.
    await db_session.commit()

    await cashier_service.close_session(
        db_session, actor=owner, cash_session=old_drawer, counted_cash=Decimal("60.00")
    )
    await db_session.commit()
    await period_service.close_period(db_session, actor=owner, branch_id=branch.id, day=closed_day)
    await db_session.commit()

    # No drawer is open: the money has nowhere to go, and the refusal names both halves.
    with pytest.raises(ApiError) as refused:
        await expense_service.reverse_expense(
            db_session, actor=owner, expense=original, reason="مرتجع مورد"
        )
    assert refused.value.http_status == 409
    assert "No drawer is open to receive this cash" in refused.value.message
    assert "open a shift" in refused.value.message

    # Open one, and the reversal lands in it.
    new_drawer = await open_drawer(db_session, owner, branch.id, Decimal("0.00"))
    reversal = await expense_service.reverse_expense(
        db_session, actor=owner, expense=original, reason="مرتجع مورد"
    )
    await db_session.commit()
    assert reversal.cash_session_id == new_drawer.id
    assert reversal.expense_date == today

    # The closed shift is untouched: frozen and live agree, and they agree on the same number.
    await db_session.refresh(old_drawer)
    old_summary = await cashier_service.session_summary(db_session, old_drawer)
    assert Decimal(str(old_summary["expected_cash"])) == Decimal(str(old_drawer.expected_cash))

    # The open drawer rose by exactly the reversal.
    await db_session.refresh(new_drawer)
    new_summary = await cashier_service.session_summary(db_session, new_drawer)
    assert Decimal(str(new_summary["expected_cash"])) == Decimal("40.00")


async def test_a_cashier_cannot_sign_a_month_and_the_close_is_in_the_audit_trail(
    client: httpx.AsyncClient, db_session: AsyncSession, owner: User, branch: Branch, category
) -> None:
    today = pharmacy_today()
    await _card_expense(db_session, owner=owner, branch=branch, category=category, day=today)
    await db_session.commit()

    # THE FIGURE IS READ BY SOMEBODY WHO MAY READ IT. The reading route asks for finance.expenses,
    # and a cashier does not hold it - that is the same permission this test proves cannot SIGN the
    # month. Asking the cashier for the total made the setup fail with 403 before the close was ever
    # reached, which reported as a product failure at the wrong line.
    manager = await _seed_user(db_session, "branch_manager", branch.id)
    manager_csrf = await _login(client, manager)
    # THE CLIENT IS ONE COOKIE JAR, SO THE CASHIER'S LOGIN BELOW SIGNS THE MANAGER OUT. The CSRF
    # header
    # names a token, not a person: after the cashier logs in, a request carrying the manager's csrf
    # is
    # still sent as the cashier, and the close was refused with 403 finance.periods - which read as
    # the
    # product refusing a manager, and was this test talking to itself. The manager's cookies are
    # kept
    # here and put back before the signed close.
    manager_cookies = dict(client.cookies)
    reading = await _screen_total(client, manager_csrf, branch, today)

    cashier = await _seed_user(db_session, "cashier", branch.id)
    cashier_csrf = await _login(client, cashier)
    refused = await client.post(
        "/api/v1/finance/periods/close",
        headers={"X-CSRF-Token": cashier_csrf},
        json={
            "branch_id": str(branch.id),
            "year": today.year,
            "month": today.month,
            "expected_total": str(reading),
        },
    )
    assert refused.status_code == 403, refused.text

    # BACK TO THE MANAGER'S OWN SESSION, not just the manager's csrf token.
    client.cookies.clear()
    client.cookies.update(manager_cookies)
    signed = await client.post(
        "/api/v1/finance/periods/close",
        headers={"X-CSRF-Token": manager_csrf},
        json={
            "branch_id": str(branch.id),
            "year": today.year,
            "month": today.month,
            "expected_total": str(reading),
        },
    )
    assert signed.status_code == 200, signed.text

    actions = (
        (
            await db_session.execute(
                # THE TABLE IS audit_logs. This read `audit_log` - singular - and nobody saw it
                # because the close above answered 403 and the test stopped before reaching this
                # (measured 30 Dec 2026, run 52776983932, chunk 24: "relation \"audit_log\" does not
                # exist"). Fixing the session that made the 403 exposed it: the assertion the
                # named for had never run.
                text("SELECT action FROM audit_logs WHERE entity_id = :p"),
                {"p": signed.json()["data"]["period_id"]},
            )
        )
        .scalars()
        .all()
    )
    assert "period.closed" in actions
