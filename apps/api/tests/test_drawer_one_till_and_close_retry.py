"""One open drawer per till, and a close that can be retried.

Three defects this file pins, all found by reading the drawer rather than by scoring a frame:

1. Uniqueness was per CASHIER (`uq_cash_sessions_open_per_cashier`), so two cashiers could open
   two sessions on the SAME till. `resolve_sale_drawer` takes the LATEST open session on the till,
   so every sale then landed in the newer session while the cash went into the same physical
   drawer, and the older session closed short against a summary that never saw it - a Z report
   showing a variance that is not real.
2. A close retried after a lost response answered 409 SESSION_NOT_OPEN, which is the same answer
   a manager closing the drawer underneath you gets. The screen showed an error for its own
   success.
3. The close audit named the actor and the session, but not the drawer's owner or its counter, so
   "which cashier's drawer did this manager close" needed a join to a table that can change.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import Branch, CashSession, Role, Till, User
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import cashier_service
from pharmaos_api.timeutil import pharmacy_local


async def _seed_role_user(
    db_session: AsyncSession, role_code: str, branch_id: uuid.UUID | None = None
) -> User:
    """A user with `role_code` and, when given, a REAL membership of `branch_id`."""
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    user = User(
        username=f"{role_code}_{uuid.uuid4().hex[:8]}",
        full_name=f"م {role_code}",
        password_hash=hash_password("T3st@user!"),
        role_id=role.id,
    )
    db_session.add(user)
    if branch_id is not None:
        await db_session.flush()
        await db_session.execute(
            text(
                "INSERT INTO user_branches (user_id, branch_id) "
                "SELECT id, :b FROM users WHERE username = :u "
                "ON CONFLICT (user_id, branch_id) DO NOTHING"
            ),
            {"b": branch_id, "u": user.username},
        )
    await db_session.commit()
    return user


async def _login(client: httpx.AsyncClient, user: User) -> str:
    r = await client.post(
        "/api/v1/auth/login", json={"username": user.username, "password": "T3st@user!"}
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]["csrf_token"]


async def _till(db_session: AsyncSession, branch: Branch, code: str = "T1") -> Till:
    # A till's address is unique across the whole install (`uq_tills_address`), not per branch, and
    # the QA database is not reset between runs - 250 possible last octets collide in a week of
    # runs. Four octets from one uuid keep every till this file creates addressable and distinct.
    octets = uuid.uuid4().int
    address = f"10.{(octets >> 16) % 256}.{(octets >> 8) % 256}.{octets % 254 + 1}"
    till = Till(
        branch_id=branch.id,
        code=code,
        label=f"كاشير {code}",
        client_address=address,
    )
    db_session.add(till)
    await db_session.commit()
    return till


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """This file runs under the REAL branch rule for every test.

    Under the compatibility shim every new user holds every branch, so "this role may read
    this branch" and "every user may read every branch" are indistinguishable, and a 403
    would only prove that a user with no branch is refused. Each test states the
    memberships it needs, so the permission verdicts and the isolation assertions mean
    what they say.
    """


# ---------------------------------------------------------------- 1: one drawer per till


async def test_the_database_refuses_two_open_sessions_on_one_till(
    db_session: AsyncSession, branch: Branch
) -> None:
    """The constraint, not the courtesy: a till is a physical drawer."""
    till = await _till(db_session, branch)
    first = await _seed_role_user(db_session, "cashier", branch.id)
    second = await _seed_role_user(db_session, "cashier", branch.id)

    db_session.add(
        CashSession(
            branch_id=branch.id,
            cashier_id=first.id,
            till_id=till.id,
            opening_float=Decimal("0"),
            business_day=dt.date(2026, 12, 21),
        )
    )
    await db_session.commit()

    db_session.add(
        CashSession(
            branch_id=branch.id,
            cashier_id=second.id,
            till_id=till.id,
            opening_float=Decimal("0"),
            business_day=dt.date(2026, 12, 21),
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


async def test_a_second_open_on_one_till_names_the_drawer_that_is_already_open(
    db_session: AsyncSession, branch: Branch
) -> None:
    """The refusal has to tell the cashier WHICH drawer is in the way, not only that one is."""
    till = await _till(db_session, branch)
    first = await _seed_role_user(db_session, "cashier", branch.id)
    second = await _seed_role_user(db_session, "cashier", branch.id)

    opened = await cashier_service.open_session(
        db_session,
        actor=first,
        branch_id=branch.id,
        opening_float=Decimal("100.00"),
        till_id=till.id,
    )
    await db_session.commit()

    with pytest.raises(ApiError) as exc:
        await cashier_service.open_session(
            db_session,
            actor=second,
            branch_id=branch.id,
            opening_float=Decimal("50.00"),
            till_id=till.id,
        )
    assert exc.value.code == "E-CSH-001"
    details = exc.value.details or []
    assert details and details[0]["open_session_id"] == str(opened.id)
    assert details[0]["reason"] == "till"
    await db_session.rollback()


# ---------------------------------------------------------------- 2: a close that can be retried


async def test_a_close_retried_with_its_key_answers_the_frozen_figures(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    cashier = await _seed_role_user(db_session, "cashier", branch.id)
    manager = await _seed_role_user(db_session, "branch_manager", branch.id)
    # ONE CLIENT, ONE SESSION. The CSRF token and the session cookie belong together, so the
    # cashier has to act before the manager signs in on the same client - otherwise the open
    # request carries the cashier's token with the manager's cookie and is refused as a CSRF
    # failure, which reads as "the route has no data envelope" from the outside.
    cashier_csrf = await _login(client, cashier)

    opened = await client.post(
        "/api/v1/cashier/sessions/open",
        headers={"X-CSRF-Token": cashier_csrf},
        json={"branch_id": str(branch.id), "opening_float": "60.00"},
    )
    assert opened.status_code == 200, opened.text
    session_id = opened.json()["data"]["id"]
    manager_csrf = await _login(client, manager)

    key = f"close-{uuid.uuid4().hex[:12]}"
    body = {"counted_cash": "60.00", "idempotency_key": key}
    first = await client.post(
        f"/api/v1/cashier/sessions/{session_id}/close",
        headers={"X-CSRF-Token": manager_csrf},
        json=body,
    )
    assert first.status_code == 200, first.text

    # The retry is the same request after a lost response: it must answer the same drawer.
    retry = await client.post(
        f"/api/v1/cashier/sessions/{session_id}/close",
        headers={"X-CSRF-Token": manager_csrf},
        json=body,
    )
    assert retry.status_code == 200, retry.text
    assert retry.json()["data"]["status"] == "closed"
    assert retry.json()["data"]["counted_cash"] == first.json()["data"]["counted_cash"]
    assert retry.json()["data"]["expected_cash"] == first.json()["data"]["expected_cash"]

    # The same key with a different count is a conflict, not a second close.
    conflict = await client.post(
        f"/api/v1/cashier/sessions/{session_id}/close",
        headers={"X-CSRF-Token": manager_csrf},
        json={"counted_cash": "59.00", "idempotency_key": key},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "E-SYN-001"


# ---------------------------------------------------------------- 3: who closes, and what the audit says


async def test_the_drawers_own_cashier_closes_it_and_the_audit_names_owner_and_counter(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """A one-person night shift has no manager present. The drawer must still close - and the
    audit must say who counted and whose drawer it was."""
    till = await _till(db_session, branch)
    owner = await _seed_role_user(db_session, "cashier", branch.id)
    other = await _seed_role_user(db_session, "cashier", branch.id)
    owner_csrf = await _login(client, owner)

    opened = await client.post(
        "/api/v1/cashier/sessions/open",
        headers={"X-CSRF-Token": owner_csrf},
        json={"branch_id": str(branch.id), "opening_float": "25.00"},
    )
    assert opened.status_code == 200, opened.text
    session_id = opened.json()["data"]["id"]
    # the drawer this session sits on, set the way the gateway sets it
    await db_session.execute(
        text("UPDATE cash_sessions SET till_id = :t WHERE id = :s").bindparams(
            t=till.id, s=uuid.UUID(session_id)
        )
    )
    await db_session.commit()

    # Another cashier cannot close a drawer that is not theirs.
    other_csrf = await _login(client, other)
    denied = await client.post(
        f"/api/v1/cashier/sessions/{session_id}/close",
        headers={"X-CSRF-Token": other_csrf},
        json={"counted_cash": "25.00"},
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "E-AUTH-002"

    owner_csrf = await _login(client, owner)
    closed = await client.post(
        f"/api/v1/cashier/sessions/{session_id}/close",
        headers={"X-CSRF-Token": owner_csrf},
        json={"counted_cash": "25.00"},
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["data"]["status"] == "closed"

    metadata = (
        await db_session.execute(
            text(
                "SELECT metadata FROM audit_logs WHERE action = 'cash_session.closed' "
                "AND entity_id = :e ORDER BY created_at DESC LIMIT 1"
            ).bindparams(e=uuid.UUID(session_id))
        )
    ).scalar_one()
    assert metadata["drawer_owner_id"] == str(owner.id)
    assert metadata["closed_by"] == str(owner.id)
    assert metadata["self_closed"] is True
    assert metadata["till_id"] == str(till.id)
    assert metadata["opened_at"]


# ---------------------------------------------------------------- 4: cash after the close


async def test_a_cash_refund_after_the_close_belongs_to_the_closed_drawer_and_leaves_it_frozen(
    db_session: AsyncSession, branch: Branch
) -> None:
    """Cash that leaves the building after the drawer was counted is attributed to that drawer,
    the frozen figures do not move, and the session report says what moved afterwards and when it
    was asked."""
    from pharmaos_api.services import return_service, sales_service
    from pharmaos_api.services.sales_service import SaleLine
    from tests.test_cashier_m10 import _make_med  # the same stocked strip

    actor = await _seed_role_user(db_session, "branch_manager", branch.id)
    cash_session = await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("50.00")
    )
    barcode = await _make_med(db_session, branch.id)
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(3), barcode=barcode)],  # 90.00 cash
        cashier=actor,
        tendered=Decimal("100.00"),
    )
    closed = await cashier_service.close_session(
        db_session, actor=actor, cash_session=cash_session, counted_cash=Decimal("140.00")
    )
    assert closed.expected_cash == Decimal("140.00") and closed.discrepancy == Decimal("0.00")
    # THE CLOSE IS COMMITTED BEFORE THE REFUND, because they are two requests. Inside one
    # transaction `payments.created_at` (DEFAULT NOW(), the transaction's start) would predate
    # `closed_at` (the moment the close was written), and a refund taken minutes later would look
    # as though it had happened before the count.
    await db_session.commit()

    # A customer comes back after the drawer is closed.
    item = (
        await db_session.execute(
            text("SELECT id FROM invoice_items WHERE invoice_id = :i LIMIT 1").bindparams(
                i=invoice.id
            )
        )
    ).scalar_one()
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=uuid.UUID(str(item)), quantity=Decimal(1), condition="sound"
            )
        ],
        refund_method="cash",
    )

    # The refund is attributed to the closed drawer, not dropped.
    attributed = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM payments WHERE cash_session_id = :s AND return_id IS NOT NULL"
            ).bindparams(s=closed.id)
        )
    ).scalar_one()
    assert int(attributed) == 1

    # And the close is still the close.
    await db_session.refresh(closed)
    assert closed.expected_cash == Decimal("140.00")
    assert closed.counted_cash == Decimal("140.00")

    post = await cashier_service.post_close_refunds(db_session, closed)
    assert post["applies"] is True
    assert post["count"] == 1 and post["cash_total"] == "30.00"
    assert post["as_of"] and post["closed_at"]


# ---------------------------------------------------------------- 5: a closed drawer's expected


async def test_a_closed_drawer_reports_the_expected_it_was_closed_against(
    db_session: AsyncSession, branch: Branch
) -> None:
    """counted minus expected must be the difference printed beside them.

    The till's day report rebuilt a row's expected from the payments ledger and printed it beside
    the discrepancy frozen at close. The two part company the first time a cash refund lands on a
    closed drawer - which this service attributes to that drawer on purpose, so the money is not
    dropped - and the row then prints three figures that do not add up. A shortfall the owner reads
    at closing is money, and it has to be the shortfall that is in the drawer.
    """
    from pharmaos_api.services import return_service, sales_service
    from pharmaos_api.services.sales_service import SaleLine
    from tests.test_cashier_m10 import _make_med

    till = await _till(db_session, branch)
    actor = await _seed_role_user(db_session, "branch_manager", branch.id)
    cash_session = await cashier_service.open_session(
        db_session,
        actor=actor,
        branch_id=branch.id,
        opening_float=Decimal("50.00"),
        till_id=till.id,
    )
    barcode = await _make_med(db_session, branch.id)
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(3), barcode=barcode)],  # 90.00 cash
        cashier=actor,
        tendered=Decimal("100.00"),
    )
    closed = await cashier_service.close_session(
        db_session, actor=actor, cash_session=cash_session, counted_cash=Decimal("140.00")
    )
    assert closed.expected_cash == Decimal("140.00") and closed.discrepancy == Decimal("0.00")
    await db_session.commit()

    item = (
        await db_session.execute(
            text("SELECT id FROM invoice_items WHERE invoice_id = :i LIMIT 1").bindparams(
                i=invoice.id
            )
        )
    ).scalar_one()
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=uuid.UUID(str(item)), quantity=Decimal(1), condition="sound"
            )
        ],
        refund_method="cash",
    )
    await db_session.commit()

    # THE DAY THE TILL REPORTS ON IS THE PHARMACY'S DAY, NOT THE UTC DATE OF opened_at. opened_at
    # is a timestamp with an offset, and .date() reads it in UTC; the report filters sessions by
    # the device timezone's day, so between 00:00 and 02:00 Cairo the two are different days and
    # this row was simply absent from the report - StopIteration, measured in the certification
    # run at 00:50 Cairo on 22 Dec. Asked for the way the product defines a day.
    report = await cashier_service.till_day_report(
        db_session,
        branch_id=branch.id,
        till_id=till.id,
        day=pharmacy_local(closed.opened_at).date(),
    )
    row = next(r for r in report["sessions"] if r["session_id"] == str(closed.id))
    # The frozen record, not a recomputation: the refund lowered the live drawer, not the record.
    assert row["expected_cash"] == "140.00"
    assert row["counted_cash"] == "140.00"
    assert row["discrepancy"] == "0.00"
    # And the movement is named rather than hidden, so the printed equation still closes.
    assert row["post_close_cash"] == "-30.00"
    assert report["expected_cash"] == "140.00"
    assert report["post_close_cash"] == "-30.00"
