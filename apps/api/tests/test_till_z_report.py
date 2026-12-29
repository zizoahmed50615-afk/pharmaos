"""F-06 — a drawer belongs to a till, and a till's Z report is its own.

The failure this pins: two counters open at the same time on one branch used to
produce two sessions that only a cashier name could tell apart, so a report built
by adding up "the branch" mixed two drawers. A per-till report is built from that
till's own sessions, so there is no shared row to mix.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Branch, Medication, MedicationBarcode, MedicationPackaging, User
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import (
    cashier_service,
    expense_service,
    inventory_service,
    sales_service,
    till_service,
)
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def owner(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


async def _cashier(db_session: AsyncSession, branch: Branch, role: str = "cashier") -> User:
    from pharmaos_api.models import Role

    role_row = (await db_session.execute(select(Role).where(Role.code == role))).scalar_one()
    user = User(
        username=f"till_{uuid.uuid4().hex[:8]}",
        full_name="كاشير",
        password_hash=hash_password("T3st@user!"),
        role_id=role_row.id,
    )
    db_session.add(user)
    await db_session.commit()
    return user


async def _till(db_session: AsyncSession, owner: User, branch: Branch, label: str):
    till, _ = await till_service.create(
        db_session,
        actor=owner,
        branch_id=branch.id,
        address=f"10.10.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}",
        label=label,
    )
    return till


async def _stocked_item(db_session: AsyncSession, owner: User, branch: Branch) -> str:
    unit_id = (await db_session.execute(text("SELECT id FROM units LIMIT 1"))).scalar_one()
    med = Medication(
        trade_name=f"Till {uuid.uuid4().hex[:6]}", trade_name_ar="صنف", is_medicine=True
    )
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        selling_price=Decimal("10.00"),
        is_default_sale=True,
    )
    db_session.add(box)
    await db_session.flush()
    barcode = f"627{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=box.id, barcode=barcode))
    await db_session.commit()
    await inventory_service.receive_stock(
        db_session,
        actor=owner,
        branch_id=branch.id,
        medication_id=med.id,
        batch_number=f"B-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal("100"),
        purchase_price=Decimal("5.00"),
    )
    return barcode


async def _sale(db_session: AsyncSession, cashier: User, branch: Branch, barcode: str, qty: str):
    return await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(qty), barcode=barcode)],
        cashier=cashier,
    )


async def test_two_tills_open_at_once_keep_separate_z_reports(
    db_session: AsyncSession, owner: User, branch: Branch
) -> None:
    barcode = await _stocked_item(db_session, owner, branch)
    till_a = await _till(db_session, owner, branch, "كاشير ١")
    till_b = await _till(db_session, owner, branch, "كاشير ٢")
    cashier_a = await _cashier(db_session, branch)
    cashier_b = await _cashier(db_session, branch)

    await cashier_service.open_session(
        db_session,
        actor=cashier_a,
        branch_id=branch.id,
        opening_float=Decimal("100.00"),
        till_id=till_a.id,
    )
    await cashier_service.open_session(
        db_session,
        actor=cashier_b,
        branch_id=branch.id,
        opening_float=Decimal("200.00"),
        till_id=till_b.id,
    )
    await _sale(db_session, cashier_a, branch, barcode, "2")  # 20.00 on till A
    await _sale(db_session, cashier_b, branch, barcode, "5")  # 50.00 on till B

    report_a = await cashier_service.till_day_report(
        db_session, branch_id=branch.id, till_id=till_a.id, day=pharmacy_today()
    )
    report_b = await cashier_service.till_day_report(
        db_session, branch_id=branch.id, till_id=till_b.id, day=pharmacy_today()
    )

    assert report_a["till"]["id"] == str(till_a.id)
    assert report_a["session_count"] == 1
    assert report_a["cash_total"] == "20.00"
    assert report_a["expected_cash"] == "120.00"

    assert report_b["session_count"] == 1
    assert report_b["cash_total"] == "50.00"
    assert report_b["expected_cash"] == "250.00"

    # The branch-wide report still sees both — the per-till split adds a view, it
    # does not change what the day totalled.
    day = await cashier_service.day_report(db_session, branch_id=branch.id, day=pharmacy_today())
    assert Decimal(str(day["total_sales"])) >= Decimal("70.00")


async def test_a_session_without_a_till_is_never_folded_into_a_counters_report(
    db_session: AsyncSession, owner: User, branch: Branch
) -> None:
    barcode = await _stocked_item(db_session, owner, branch)
    till_a = await _till(db_session, owner, branch, "كاشير ١")
    cashier_a = await _cashier(db_session, branch)
    cashier_b = await _cashier(db_session, branch)

    await cashier_service.open_session(
        db_session,
        actor=cashier_a,
        branch_id=branch.id,
        opening_float=Decimal("100.00"),
        till_id=till_a.id,
    )
    # Opened by a client the gateway could not place: no till.
    await cashier_service.open_session(
        db_session, actor=cashier_b, branch_id=branch.id, opening_float=Decimal("300.00")
    )
    await _sale(db_session, cashier_a, branch, barcode, "1")
    await _sale(db_session, cashier_b, branch, barcode, "3")

    report_a = await cashier_service.till_day_report(
        db_session, branch_id=branch.id, till_id=till_a.id, day=pharmacy_today()
    )
    assert report_a["session_count"] == 1
    assert report_a["cash_total"] == "10.00"
    assert report_a["unattributed_sessions"] == 1


async def test_a_till_from_another_branch_cannot_open_a_drawer(
    db_session: AsyncSession, owner: User, branch: Branch
) -> None:
    other = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(other)
    await db_session.commit()
    foreign_till = await _till(db_session, owner, other, "كاشير بعيد")
    cashier = await _cashier(db_session, branch)

    with pytest.raises(ApiError) as caught:
        await cashier_service.open_session(
            db_session,
            actor=cashier,
            branch_id=branch.id,
            opening_float=Decimal("10.00"),
            till_id=foreign_till.id,
        )
    assert caught.value.code == ErrorCode.VALIDATION_FAILED


async def test_the_till_day_report_refuses_an_unknown_till(
    db_session: AsyncSession, owner: User, branch: Branch
) -> None:
    with pytest.raises(ApiError):
        await cashier_service.till_day_report(
            db_session, branch_id=branch.id, till_id=uuid.uuid4(), day=pharmacy_today()
        )


async def test_the_printed_drawer_lines_add_up_to_the_expected_cash(
    db_session: AsyncSession, owner: User, branch: Branch
) -> None:
    """The paper has to close.

    The Z block prints one line per term of the drawer equation. A cashier adding
    those lines up on paper must land on the printed total, so the report has to
    send every term — including the opening float, which is money already in the
    drawer that no sale on the paper explains. Without it the paper reads as an
    overage of exactly the float.
    """
    barcode = await _stocked_item(db_session, owner, branch)
    till = await _till(db_session, owner, branch, "كاشير ١")
    cashier = await _cashier(db_session, branch)
    cash_session = await cashier_service.open_session(
        db_session,
        actor=cashier,
        branch_id=branch.id,
        opening_float=Decimal("100.00"),
        till_id=till.id,
    )
    await _sale(db_session, cashier, branch, barcode, "25")  # 250.00 cash
    await cashier_service.record_movement(
        db_session,
        actor=cashier,
        cash_session=cash_session,
        direction="in",
        amount=Decimal("20.00"),
        reason_code="float_topup",
        note=None,
    )
    await cashier_service.record_movement(
        db_session,
        actor=cashier,
        cash_session=cash_session,
        direction="out",
        amount=Decimal("5.00"),
        reason_code="safe_drop",
        note=None,
    )
    category = await expense_service.create_category(db_session, actor=cashier, name_ar="نثريات")
    await expense_service.create_expense(
        db_session,
        actor=cashier,
        branch_id=branch.id,
        expense_category_id=category.id,
        amount=Decimal("10.00"),
        expense_date=pharmacy_today(),
        payment_method="cash",
    )

    report = await cashier_service.till_day_report(
        db_session, branch_id=branch.id, till_id=till.id, day=pharmacy_today()
    )

    assert report["opening_float_total"] == "100.00"
    assert report["cash_total"] == "250.00"
    assert report["cash_expenses_total"] == "10.00"
    assert report["cash_in_total"] == "20.00"
    assert report["cash_out_total"] == "5.00"

    # What a cashier adds up on the printed paper.
    printed_terms = (
        Decimal(str(report["opening_float_total"]))
        + Decimal(str(report["cash_total"]))
        - Decimal(str(report["cash_expenses_total"]))
        + Decimal(str(report["cash_in_total"]))
        - Decimal(str(report["cash_out_total"]))
    )
    assert printed_terms == Decimal(str(report["expected_cash"])) == Decimal("355.00")


# --- F-06b: a closed drawer's counter is frozen ------------------------------


async def test_the_till_can_be_corrected_while_the_drawer_is_open(
    db_session: AsyncSession, owner: User, branch: Branch
) -> None:
    """Legitimate correction: the gateway placed the client late, or the cashier
    was handed the wrong counter. Before close, the row may move."""
    first = await _till(db_session, owner, branch, "كاشير ١")
    second = await _till(db_session, owner, branch, "كاشير ٢")
    cashier = await _cashier(db_session, branch)
    drawer = await cashier_service.open_session(
        db_session, actor=cashier, branch_id=branch.id, opening_float=Decimal("50.00")
    )
    await db_session.execute(
        text("UPDATE cash_sessions SET till_id = :t WHERE id = :s"),
        {"t": first.id, "s": drawer.id},
    )
    await db_session.execute(
        text("UPDATE cash_sessions SET till_id = :t WHERE id = :s"),
        {"t": second.id, "s": drawer.id},
    )
    await db_session.commit()
    moved = (
        await db_session.execute(
            text("SELECT till_id FROM cash_sessions WHERE id = :s"), {"s": drawer.id}
        )
    ).scalar_one()
    assert moved == second.id


async def test_a_closed_drawer_cannot_be_moved_to_another_counter(
    db_session: AsyncSession, owner: User, branch: Branch
) -> None:
    """The Z report was printed and filed against that counter.

    Re-pointing the session afterwards re-shuffles two counters' takings with
    nothing on the row saying it moved — so the guard fires for every role, the
    owner included.
    """
    first = await _till(db_session, owner, branch, "كاشير ١")
    second = await _till(db_session, owner, branch, "كاشير ٢")
    cashier = await _cashier(db_session, branch)
    drawer = await cashier_service.open_session(
        db_session,
        actor=cashier,
        branch_id=branch.id,
        opening_float=Decimal("100.00"),
        till_id=first.id,
    )
    await cashier_service.close_session(
        db_session, actor=cashier, cash_session=drawer, counted_cash=Decimal("100.00")
    )

    with pytest.raises(DBAPIError) as refused:
        await db_session.execute(
            text("UPDATE cash_sessions SET till_id = :t WHERE id = :s"),
            {"t": second.id, "s": drawer.id},
        )
        await db_session.commit()
    assert "cannot change" in str(refused.value)
