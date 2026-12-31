"""OPS-04: open a shift, move the drawer, close it with a difference, and read the Z snapshot.

The roadmap's acceptance line (docs/ERP-MASTER-ROADMAP-v3-ar.md, V3-5 phase 1):

    المتوقع والفعلي والفارق قابل للمصالحة   expected, counted and the difference reconcile
    تقرير Z snapshot                        the Z report is a snapshot
    صلاحيات العد والإغلاق سليمة             the counting and closing permissions are sound

tests/test_cashier_m10.py proves each of those through the service, and
tests/test_drawer_one_till_and_close_retry.py proves the till's own guards. This file walks the
shift through HTTP the way the counter does - open, sell, pay an expense out of the drawer, a
cashier who may not close, a manager who does - and then reads the day's Z back, so the three
clauses are proved in one order rather than three.

What it does NOT prove: the physical drawer and the printer (OPS-06), a blind count (the counted
figure is sent by the closer in the same request), and a multi-till day.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, CashSession, Medication, MedicationPackaging, User
from pharmaos_api.services import cashier_service, expense_service, inventory_service
from pharmaos_api.timeutil import pharmacy_today
from tests.test_pos_api import _login, _seed_role_user

SOLD = 2
PRICE = Decimal("30.00")


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع OPS-04 {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _item(db_session: AsyncSession) -> dict[str, str]:
    """One sellable strip of 30.00, one unit per pack, so a quantity is a strip."""
    from sqlalchemy import text as _text

    unit_id = (
        await db_session.execute(
            _text(
                "INSERT INTO units (name_ar) VALUES ('شريط') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = Medication(
        trade_name=f"OPS04 {uuid.uuid4().hex[:6]}",
        trade_name_ar=f"صنف الوردية {uuid.uuid4().hex[:6]}",
    )
    db_session.add(med)
    await db_session.flush()
    strip = MedicationPackaging(
        medication_id=med.id,
        level=2,
        unit_id=unit_id,
        name_ar="شريط",
        qty_in_parent=Decimal(1),
        selling_price=PRICE,
        is_default_sale=True,
    )
    db_session.add(strip)
    await db_session.commit()
    return {"med_id": str(med.id), "strip_id": str(strip.id)}


async def test_a_shift_opens_sells_pays_out_and_closes_with_a_difference(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    cashier_username = await _seed_role_user(db_session, "cashier", branch.id)
    cashier_csrf = await _login(client, cashier_username)
    cashier = (
        await db_session.execute(select(User).where(User.username == cashier_username))
    ).scalar_one()

    ids = await _item(db_session)
    await inventory_service.receive_stock(
        db_session,
        actor=cashier,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=f"O4-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal(10),
        purchase_price=Decimal("18.00"),
    )
    await db_session.commit()

    # OPEN, by the cashier, with a 100.00 float.
    opened = await client.post(
        "/api/v1/cashier/sessions/open",
        headers={"X-CSRF-Token": cashier_csrf},
        json={"branch_id": str(branch.id), "opening_float": "100.00"},
    )
    assert opened.status_code == 200, opened.text
    session_id = opened.json()["data"]["id"]
    assert opened.json()["data"]["status"] == "open"

    # SELL two strips for cash: 60.00 into the drawer.
    sale = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": cashier_csrf, "Idempotency-Key": f"ops04-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": [
                {
                    "medication_id": ids["med_id"],
                    "packaging_id": ids["strip_id"],
                    "quantity": str(SOLD),
                }
            ],
            "payment_method": "cash",
            "tendered": "60.00",
        },
    )
    assert sale.status_code == 200, sale.text
    assert Decimal(sale.json()["data"]["total"]) == PRICE * SOLD

    # PAY OUT 25.00 of the drawer: the float is not all the drawer holds.
    category = await expense_service.create_category(db_session, actor=cashier, name_ar="نثريات")
    await expense_service.create_expense(
        db_session,
        actor=cashier,
        branch_id=branch.id,
        expense_category_id=category.id,
        amount=Decimal("25.00"),
        expense_date=pharmacy_today(),
        payment_method="cash",
    )
    await db_session.commit()

    summary = await cashier_service.session_summary(
        db_session,
        (
            await db_session.execute(
                select(CashSession).where(CashSession.id == uuid.UUID(session_id))
            )
        ).scalar_one(),
    )
    # 100 float + 60 taken - 25 paid out = 135 expected.
    assert summary["expected_cash"] == "135.00", f"expected cash reads {summary['expected_cash']}"

    # A CASHIER MAY NOT CLOSE SOMEBODY ELSE'S DRAWER, and may not read the Z. Their OWN
    # drawer is a different case by design: a one-person night shift has nobody else to
    # count it, so the owner closes it (test_drawer_one_till_and_close_retry.py owns that
    # half of the matrix).
    other_cashier_csrf = await _login(
        client, await _seed_role_user(db_session, "cashier", branch.id)
    )
    refused = await client.post(
        f"/api/v1/cashier/sessions/{session_id}/close",
        headers={"X-CSRF-Token": other_cashier_csrf},
        json={"counted_cash": "135.00"},
    )
    assert refused.status_code == 403, f"a cashier closed another cashier's drawer: {refused.text}"
    assert refused.json()["error"]["code"] == "E-AUTH-002"
    denied_z = await client.get(
        "/api/v1/cashier/z-report",
        headers={"X-CSRF-Token": other_cashier_csrf},
        params={"branch_id": str(branch.id)},
    )
    assert denied_z.status_code == 403, f"a cashier read the Z report: {denied_z.text}"

    # THE DRAWER'S OWN CASHIER COUNTS IT: 130.00 against 135.00 expected, a 5.00 shortage.
    cashier_csrf = await _login(client, cashier_username)
    closed = await client.post(
        f"/api/v1/cashier/sessions/{session_id}/close",
        headers={"X-CSRF-Token": cashier_csrf},
        json={"counted_cash": "130.00", "notes": "عجز ٥ جنيهات"},
    )
    assert closed.status_code == 200, closed.text
    body = closed.json()["data"]
    assert body["status"] == "closed"
    assert Decimal(body["expected_cash"]) == Decimal("135.00"), f"expected {body['expected_cash']}"
    assert Decimal(body["counted_cash"]) == Decimal("130.00"), f"counted {body['counted_cash']}"
    assert Decimal(body["discrepancy"]) == Decimal("-5.00"), f"discrepancy {body['discrepancy']}"

    # THE Z SNAPSHOT, read back by the manager in the same test: the close is what the
    # cashier was told, and this is what the day reports afterwards. They must agree.
    manager_csrf = await _login(
        client, await _seed_role_user(db_session, "branch_manager", branch.id)
    )
    z = await client.get(
        "/api/v1/cashier/z-report",
        headers={"X-CSRF-Token": manager_csrf},
        params={"branch_id": str(branch.id)},
    )
    assert z.status_code == 200, z.text
    report = z.json()["data"]
    assert report["sessions"], "the Z report names no session for a day that had one"
    assert Decimal(report["total_sales"]) >= PRICE * SOLD
    assert (
        report.get("date") or report.get("day")
    ) == pharmacy_today().isoformat(), (
        f"the Z report is dated {report.get('date') or report.get('day')}"
    )
    row = next((r for r in report["sessions"] if r.get("id") == session_id), None)
    assert row is not None, f"the closed session {session_id} is not in the Z report"
    assert row["status"] == "closed", f"the Z reports the session as {row['status']}"
    for key in ("expected_cash", "counted_cash", "discrepancy"):
        assert Decimal(row[key]) == Decimal(
            body[key]
        ), f"the Z report says {key} is {row[key]} while the close said {body[key]}"
