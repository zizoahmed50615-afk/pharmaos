"""What a return line cost is a number some callers may not receive.

The ratchet found the field, not the rule: four purchase-return operations answered
`data.lines[].unit_cost` and no test read the body as a caller without the financial
permission, so nothing said whether the number was protected. It was not - the service
built it straight from purchase_return_items.

The proof is the body, read over HTTP as two real users: a pharmacist holds
purchases.view and not reports.financial, a branch manager holds both. Same document,
same route, two answers.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, User
from pharmaos_api.services import inventory_service, purchase_return_service
from pharmaos_api.timeutil import pharmacy_today
from tests.test_alerts_m6 import _login, _seed_role_user


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """This file runs under the REAL branch rule for every test.

    Under the compatibility shim every new user holds every branch, so "this cashier may
    sell here" and "every user may touch every branch" are indistinguishable, and an
    explicit membership would collide with the shim's own row. Each test states the
    memberships it needs; the isolation assertions then mean what they say.
    """


async def _draft(db_session: AsyncSession, branch: Branch) -> uuid.UUID:
    """A one-line return draft, created by the service so the document exists to read."""
    supplier_id = (
        await db_session.execute(
            text("INSERT INTO suppliers (name) VALUES (:n) RETURNING id").bindparams(
                n=f"مورد {uuid.uuid4().hex[:6]}"
            )
        )
    ).scalar_one()
    admin = (
        await db_session.execute(
            select(User).where(User.username == f"admin_{uuid.uuid4().hex[:10]}")
        )
    ).scalar_one_or_none()
    if admin is None:
        admin = (await db_session.execute(select(User).limit(1))).scalar_one()
    med = Medication(trade_name=f"دوا {uuid.uuid4().hex[:6]}", trade_name_ar=None)
    db_session.add(med)
    await db_session.flush()
    batch = await inventory_service.receive_stock(
        db_session,
        actor=admin,
        branch_id=branch.id,
        medication_id=med.id,
        batch_number=f"CR-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal("10"),
        purchase_price=Decimal("7.5000"),
        # The lot has to name the supplier it came from: a return lowers that
        # supplier's balance, and a lot with no provenance cannot go back.
        supplier_id=supplier_id,
    )
    draft = await purchase_return_service.create_draft(
        db_session,
        actor=admin,
        branch_id=branch.id,
        supplier_id=supplier_id,
        lines=[
            purchase_return_service.PurchaseReturnLine(batch_id=batch.id, quantity=Decimal("2"))
        ],
        return_date=pharmacy_today(),
        reason="expired box going back",
    )
    return uuid.UUID(draft["id"])


async def test_a_pharmacist_reads_the_return_without_its_cost(
    client, db_session: AsyncSession, branch: Branch
) -> None:  # type: ignore[no-untyped-def]
    """purchases.view is not reports.financial, so the cost fields come back null.

    Null rather than absent: the field is declared on the model, so a screen can tell
    "not shown to you" from "no value".
    """
    return_id = await _draft(db_session, branch)
    csrf = await _login(client, await _seed_role_user(db_session, "pharmacist", branch.id))
    response = await client.get(
        f"/api/v1/purchases/returns/{return_id}", headers={"X-CSRF-Token": csrf}
    )
    assert response.status_code == 200, response.text
    line = response.json()["data"]["lines"][0]
    assert line["unit_cost"] is None
    assert line["amount"] is None
    # The quantity is not money and stays: the screen still shows what is going back.
    assert line["quantity"] == "2.000"


async def test_a_branch_manager_reads_the_same_return_with_its_cost(
    client, db_session: AsyncSession, branch: Branch
) -> None:  # type: ignore[no-untyped-def]
    """The control: the same document, the same route, a caller who holds the permission.

    Without this the first test would pass on a route that never sends the field at all.
    """
    return_id = await _draft(db_session, branch)
    csrf = await _login(client, await _seed_role_user(db_session, "branch_manager", branch.id))
    response = await client.get(
        f"/api/v1/purchases/returns/{return_id}", headers={"X-CSRF-Token": csrf}
    )
    assert response.status_code == 200, response.text
    line = response.json()["data"]["lines"][0]
    assert line["unit_cost"] == "7.5000"
    assert Decimal(line["amount"]) == Decimal("15.00")


async def test_the_cost_cannot_be_recovered_from_what_is_left(
    client, db_session: AsyncSession, branch: Branch
) -> None:  # type: ignore[no-untyped-def]
    """The number is not recoverable, not merely unnamed.

    A redaction that blanks the field and keeps an arithmetic route to it stops only the
    lazy reader. On a single-line return the document total divided by the quantity IS the
    unit cost, so the total goes too, and this test does the division a reader could.
    """
    return_id = await _draft(db_session, branch)
    csrf = await _login(client, await _seed_role_user(db_session, "pharmacist", branch.id))
    response = await client.get(
        f"/api/v1/purchases/returns/{return_id}", headers={"X-CSRF-Token": csrf}
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total_amount"] is None
    quantities = [Decimal(line["quantity"]) for line in data["lines"]]
    assert sum(quantities) == Decimal("2.000")
    money_left = [
        value for value in (data["total_amount"], *[ln["amount"] for ln in data["lines"]])
    ]
    assert all(value is None for value in money_left)
    assert all(line["unit_cost"] is None for line in data["lines"])


async def test_the_list_blanks_the_total_for_the_same_caller(
    client, db_session: AsyncSession, branch: Branch
) -> None:  # type: ignore[no-untyped-def]
    """The list is a second door to the same number, and it is locked with the same key."""
    await _draft(db_session, branch)
    csrf = await _login(client, await _seed_role_user(db_session, "pharmacist", branch.id))
    response = await client.get(
        f"/api/v1/purchases/returns?branch_id={branch.id}", headers={"X-CSRF-Token": csrf}
    )
    assert response.status_code == 200, response.text
    rows = response.json()["data"]["returns"]
    assert rows and all(row["total_amount"] is None for row in rows)

    manager = await _login(client, await _seed_role_user(db_session, "branch_manager", branch.id))
    control = await client.get(
        f"/api/v1/purchases/returns?branch_id={branch.id}", headers={"X-CSRF-Token": manager}
    )
    assert control.status_code == 200, control.text
    assert any(row["total_amount"] is not None for row in control.json()["data"]["returns"])
