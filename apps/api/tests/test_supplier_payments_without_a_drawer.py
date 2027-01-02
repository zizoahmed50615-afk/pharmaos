"""The hole-measuring route counts the hole and names it, and counts nothing else.

WHY THIS FILE EXISTS. `GET /purchases/supplier-payments/without-a-drawer` was written with the
drawer fix and had no test at all, so "zero rows, so every cash payment in this pharmacy went
through a drawer" was an assumption about the owner's data rather than a measurement of it. An
instrument nobody has pointed at a known answer is a query with a nice name.

What the tests pin, each against a case that would otherwise read as a pass:

  * a legacy row (a cash supplier payment with no cash_movements row behind it) is counted, and the
    row the route returns is THAT row - id, amount, day - because "count 1" without the id is a
    number the owner cannot act on;
  * a payment posted through the fixed path - ledger row AND movement - is NOT counted. This is the
    assertion that keeps the instrument honest after the fix: if the route counted every cash
    supplier payment it would report the whole month's distributor payments as a hole;
  * a bank or cheque payment is not a drawer hole at all: no notes left the till, so no movement was
    ever owed;
  * an empty branch reports zero rather than an error, because zero is the good answer and it has
    to be printable;
  * the route WRITES NOTHING. It is read-only by design - the sessions behind those rows are
    closed and their expected/discrepancy are frozen - so a call must not create the movement it
    reports the absence of. A backfill hidden inside a reporting route is the worst of both.
"""

import uuid
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from pharmaos_api.services import cashier_service
from tests.test_receivables_w2 import Env, _env, actor, branch  # noqa: F401
from tests.test_supplier_payment_drawer import _pay, _supplier_owed


async def _legacy_payment(
    db_session: AsyncSession, branch_id: uuid.UUID, supplier_id: uuid.UUID, amount: str, method: str
) -> uuid.UUID:
    """A supplier payment written the way the product wrote them before 20261225000400.

    One ledger row, negative amount, no cash_movements row - which is exactly the shape the route
    exists to count.
    """
    return (
        await db_session.execute(
            text(
                "INSERT INTO supplier_ledger_entries (branch_id, supplier_id, entry_type, amount,"
                " method, note, business_day, reference)"
                " VALUES (:b, :s, 'supplier_payment', :a, :m, 'دفعة قبل الإصلاح', CURRENT_DATE,"
                " 'LEGACY-1') RETURNING id"
            ).bindparams(b=branch_id, s=supplier_id, a=Decimal(amount), m=method)
        )
    ).scalar_one()


async def _without_a_drawer(client, branch_id: uuid.UUID):  # type: ignore[no-untyped-def]
    return await client.get(
        f"/api/v1/purchases/supplier-payments/without-a-drawer?branch_id={branch_id}"
    )


async def test_the_route_counts_a_legacy_payment_and_names_it(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """One legacy row is one hole, and the answer carries the row the owner has to go and read."""
    await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)
    legacy = await _legacy_payment(db_session, branch.id, supplier.id, "-30.00", "cash")
    await db_session.commit()

    response = await _without_a_drawer(client, branch.id)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["count"] == 1
    assert data["total"] == "30.00", "the hole is money that left, so it reads positive"
    assert [row["ledger_entry_id"] for row in data["rows"]] == [str(legacy)]
    assert data["rows"][0]["supplier_id"] == str(supplier.id)
    assert data["rows"][0]["amount"] == "30.00"
    assert data["rows"][0]["reference"] == "LEGACY-1"
    assert data["first_day"] == data["last_day"]


async def test_a_payment_that_went_through_the_drawer_is_not_a_hole(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """The fix's own payments must not be counted, or the instrument calls the cure the disease."""
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)

    paid = await _pay(client, env, branch.id, supplier.id, "40.00")
    assert paid.status_code == 200, paid.text
    assert paid.json()["data"]["movement_id"], "a cash payment must carry its movement"

    response = await _without_a_drawer(client, branch.id)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["count"] == 0
    assert data["total"] == "0.00"
    assert data["rows"] == []


async def test_a_bank_payment_is_not_a_drawer_hole(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """No notes left the till, so no movement was ever owed and there is nothing to report."""
    await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)
    await _legacy_payment(db_session, branch.id, supplier.id, "-500.00", "bank")
    await db_session.commit()

    response = await _without_a_drawer(client, branch.id)
    assert response.status_code == 200, response.text
    assert response.json()["data"]["count"] == 0


async def test_an_empty_branch_reports_zero_rather_than_an_error(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """Zero is the good answer, so it has to be a printable one - not a 500 and not a null."""
    await _env(client, db_session, branch)

    response = await _without_a_drawer(client, branch.id)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data == {"count": 0, "total": "0.00", "first_day": None, "last_day": None, "rows": []}


async def test_the_route_reports_the_absence_and_does_not_repair_it(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """A backfill hidden inside a reporting route would rewrite closes that are a record.

    The session that held the money is not derivable from the ledger row, and the session that
    would receive it is closed with its expected cash frozen - so the route may only say how big
    the hole is. Calling it twice must therefore leave the ledger and the drawer exactly as it
    found them.
    """
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)
    legacy = await _legacy_payment(db_session, branch.id, supplier.id, "-30.00", "cash")
    await db_session.commit()

    first = await _without_a_drawer(client, branch.id)
    second = await _without_a_drawer(client, branch.id)
    assert first.status_code == second.status_code == 200
    assert first.json()["data"] == second.json()["data"]

    movements = (
        await db_session.execute(
            text("SELECT count(*) FROM cash_movements WHERE supplier_ledger_entry_id = :e"),
            {"e": legacy},
        )
    ).scalar_one()
    assert movements == 0, "the reporting route created the movement it exists to report missing"
    summary = await cashier_service.session_summary(db_session, env.drawer)
    assert summary["expected_cash"] == "100.00", "the open drawer's expected cash must not move"
