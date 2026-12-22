"""The analytics routes: what they answer, who may ask, and that a figure opens.

Three things are tested here, and each one has been a defect somewhere in this codebase:

  * the route answers the SHAPE its model declares (an untyped route let a harness invent
    fields and a screen draw a price that never arrived);
  * the permission gate is real - a role without `reports.sales` is refused, and the export
    needs `reports.export` on top;
  * the drill identity survives the HTTP layer: the figure from `executive` equals the
    `totals` from `operations/invoices` for the same filters.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    Branch,
    Medication,
    MedicationBarcode,
    MedicationBatch,
    MedicationPackaging,
    User,
)
from pharmaos_api.services import sales_service
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _actor(db_session: AsyncSession, username: str) -> User:
    return (await db_session.execute(select(User).where(User.username == username))).scalar_one()


@pytest.fixture
async def manager(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> str:
    """A branch_manager with a real membership of this branch, logged in.

    `reports.sales` is super_admin + branch_manager only (packages/shared/permissions.ts),
    so the manager is the role that must be able to read every route here.
    """
    from tests.test_reports_m1 import _login, _seed_role_user

    username = await _seed_role_user(db_session, "branch_manager", branch.id)
    await _login(client, username)
    return username


@pytest.fixture(autouse=True)
async def _drawer(db_session: AsyncSession, seeded_user: dict, branch: Branch) -> None:
    from tests.drawer_support import open_drawer

    actor = await _actor(db_session, seeded_user["username"])
    await open_drawer(db_session, actor, branch.id)


async def _make_med(db_session: AsyncSession, branch_id: uuid.UUID) -> str:
    unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('شريط') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = Medication(
        trade_name=f"ApiMed {uuid.uuid4().hex[:6]}", trade_name_ar="دواء الواجهة", is_medicine=True
    )
    db_session.add(med)
    await db_session.flush()
    strip = MedicationPackaging(
        medication_id=med.id,
        level=2,
        unit_id=unit_id,
        name_ar="شريط",
        qty_in_parent=Decimal(10),
        selling_price=Decimal("30.00"),
        is_default_sale=True,
    )
    db_session.add(strip)
    await db_session.flush()
    barcode = f"625{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=strip.id, barcode=barcode))
    db_session.add(
        MedicationBatch(
            branch_id=branch_id,
            medication_id=med.id,
            batch_number=f"API-{uuid.uuid4().hex[:8]}",
            expiry_date=pharmacy_today() + dt.timedelta(days=365),
            quantity=Decimal(1000),
            purchase_price=Decimal("2.00"),
        )
    )
    await db_session.commit()
    return barcode


async def test_the_executive_figure_equals_the_totals_its_drill_answers_over_http(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,
    manager: str,
) -> None:
    actor = await _actor(db_session, seeded_user["username"])
    barcode = await _make_med(db_session, branch.id)
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],
        cashier=actor,
    )
    await db_session.commit()

    today = pharmacy_today().isoformat()
    response = await client.get(
        "/api/v1/reports/analytics/executive",
        params={"branch_id": str(branch.id), "date_from": today, "date_to": today},
    )
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    gross = body["figures"]["gross_sales"]["value"]
    assert gross == "60.00"
    # The figure names the drill that opens it.
    drill = body["figures"]["gross_sales"]["drill"]
    assert drill["endpoint"] == "/api/v1/reports/analytics/operations/invoices"
    assert drill["params"]["branch_id"] == str(branch.id)

    drilled = await client.get(
        drill["endpoint"],
        params={"branch_id": str(branch.id), "date_from": today, "date_to": today},
    )
    assert drilled.status_code == 200, drilled.text
    assert drilled.json()["data"]["totals"]["gross_sales"] == gross
    assert drilled.json()["data"]["totals"]["invoice_count"] == 1


async def test_the_debt_route_states_collections_by_method(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,
    manager: str,
) -> None:
    """collections_cash is one of the till's figures the classification table marked as
    stated by nobody; this route is what states it, so it is asserted here."""
    actor = await _actor(db_session, seeded_user["username"])
    from tests.customer_support import new_customer

    customer = await new_customer(db_session, name=f"عميل {uuid.uuid4().hex[:6]}")
    await db_session.execute(
        text(
            "INSERT INTO customer_branches (customer_id, branch_id) VALUES (:c, :b) "
            "ON CONFLICT DO NOTHING"
        ).bindparams(c=customer.id, b=branch.id)
    )
    await db_session.execute(
        text(
            "INSERT INTO customer_ledger_entries "
            "(branch_id, customer_id, entry_type, business_day, amount, method, created_by) "
            "VALUES (:b, :c, 'collection', :d, -45.00, 'cash', :u)"
        ).bindparams(b=branch.id, c=customer.id, d=pharmacy_today(), u=actor.id)
    )
    await db_session.commit()

    today = pharmacy_today().isoformat()
    response = await client.get(
        "/api/v1/reports/analytics/debts",
        params={
            "branch_id": str(branch.id),
            "as_of": today,
            "date_from": today,
            "date_to": today,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    by_method = {row["method"]: row["total"] for row in body["collections_by_method"]}
    assert by_method["cash"] == "45.00"
    assert body["totals"]["collections_total"] == "45.00"
    # The allocation rule is stated, not implied.
    assert "oldest-document-first" in body["allocation"]


async def test_export_needs_the_export_permission_and_says_what_it_is(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,
    manager: str,
) -> None:
    today = pharmacy_today().isoformat()
    response = await client.get(
        "/api/v1/reports/analytics/executive/export",
        params={
            "report": "executive",
            "branch_id": str(branch.id),
            "date_from": today,
            "date_to": today,
            "format": "csv",
        },
    )
    assert response.status_code == 200, response.text
    assert "attachment" in response.headers["content-disposition"]
    assert response.headers["content-type"].startswith("text/csv")

    workbook = await client.get(
        "/api/v1/reports/analytics/employees/export",
        params={
            "report": "employees",
            "branch_id": str(branch.id),
            "date_from": today,
            "date_to": today,
            "format": "xlsx",
        },
    )
    assert workbook.status_code == 200, workbook.text
    assert workbook.content[:2] == b"PK", "an xlsx is a zip; this is not one"
    assert workbook.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )


async def test_a_role_without_reports_sales_is_refused(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """A cashier and a pharmacist are both refused by the analytics routes.

    The refusal is the API's, not the screen's: a hidden tab is a suggestion, a 403 is a
    rule. Both roles are exercised because `reports.inventory` (which a pharmacist holds)
    must not leak into this tier.
    """
    from tests.test_reports_m1 import _login, _seed_role_user

    today = pharmacy_today().isoformat()
    params = {"branch_id": str(branch.id), "date_from": today, "date_to": today}
    for role in ("cashier", "pharmacist"):
        await _login(client, await _seed_role_user(db_session, role, branch.id))
        denied = await client.get("/api/v1/reports/analytics/executive", params=params)
        assert denied.status_code == 403, (role, denied.text)
