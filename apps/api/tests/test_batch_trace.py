"""Forward traceability: where the SOLD units of a batch or a lot went.

The other half of the recall story. Every other batch route is about the box on the shelf; these two ask
about the boxes that left the building. `invoice_items.batch_id` already names the batch each sold slice
came from, so the answer is a join - but the questions have two shapes and they are not the same question:

* a batch id is what the rows carry;
* a lot number is what a recall notice says, and one lot can arrive in two deliveries with two expiries.

Both must count INVOICES, not lines: one receipt that carried two batches of the same lot is one receipt,
and "17 receipts" repeated into a phone call has to mean 17 people's receipts.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.services import inventory_service
from pharmaos_api.timeutil import pharmacy_today

from tests.test_batch_tracking_m4 import (  # noqa: F401  (fixtures are used by name)
    _drawer,
    _make_sellable_med,
    _memberships_are_explicit,
    actor,
    branch,
)


@pytest.fixture
async def lot(db_session: AsyncSession, actor: User, branch: Branch) -> dict[str, object]:
    """Two deliveries of ONE lot number, and three sales: two walk-in, one with a customer."""
    med_id, barcode = await _make_sellable_med(db_session)
    number = f"LOT-{uuid.uuid4().hex[:6]}"
    first = await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=uuid.UUID(med_id),
        batch_number=number,
        expiry_date=pharmacy_today() + dt.timedelta(days=90),
        quantity=Decimal("10"),
        purchase_price=Decimal("2.00"),
    )
    second = await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=uuid.UUID(med_id),
        batch_number=number,
        expiry_date=pharmacy_today() + dt.timedelta(days=180),
        quantity=Decimal("10"),
        purchase_price=Decimal("2.00"),
    )
    return {"med_id": med_id, "barcode": barcode, "number": number, "first": first, "second": second}


async def test_lot_trace_returns_every_batch_and_counts_invoices(
    db_session: AsyncSession, actor: User, branch: Branch, lot: dict
) -> None:
    from pharmaos_api.services.sales_service import SaleLine

    await sales_service_sell(db_session, actor, branch, lot["barcode"], "2")
    result = await inventory_service.trace_lot_forward(
        db_session, branch_id=branch.id, batch_number=lot["number"]
    )
    assert result is not None
    assert result["totals"]["batches"] == 2
    assert result["totals"]["invoices"] == 1
    # A walk-in sale names nobody, and the payload says so as a count rather than a blank column.
    assert result["totals"]["walk_in"] == 1
    assert result["totals"]["with_customer"] == 0
    assert result["invoices"][0]["quantity"] == Decimal("2")


async def test_batch_trace_returns_only_that_batch(
    db_session: AsyncSession, actor: User, branch: Branch, lot: dict
) -> None:
    await sales_service_sell(db_session, actor, branch, lot["barcode"], "1")
    result = await inventory_service.trace_batch_forward(
        db_session, branch_id=branch.id, batch_id=lot["first"].id
    )
    assert result is not None
    assert result["batch"]["batch_number"] == lot["number"]
    assert result["totals"]["invoices"] == 1
    assert result["totals"]["walk_in"] == 1


async def test_an_unknown_lot_is_none_and_not_an_empty_answer(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """'No batch carries this number' and 'this lot sold nothing' are different sentences, and only the
    first one means the person holding the notice mistyped it."""
    assert (
        await inventory_service.trace_lot_forward(
            db_session, branch_id=branch.id, batch_number="NOT-A-LOT"
        )
        is None
    )


async def test_the_lot_route_answers_and_404s(
    db_session: AsyncSession, actor: User, branch: Branch, lot: dict, client: httpx.AsyncClient
) -> None:
    ok = await client.get(
        "/api/v1/inventory/lots/trace",
        params={"batch_number": lot["number"], "branch_id": str(branch.id)},
    )
    assert ok.status_code == 200, ok.text
    body = ok.json()["data"]
    assert body["totals"]["batches"] == 2
    missing = await client.get(
        "/api/v1/inventory/lots/trace",
        params={"batch_number": "NOT-A-LOT", "branch_id": str(branch.id)},
    )
    assert missing.status_code == 404


async def sales_service_sell(db_session, actor, branch, barcode: str, qty: str):
    from pharmaos_api.services import sales_service
    from pharmaos_api.services.sales_service import SaleLine

    return await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(qty), barcode=barcode)],
        cashier=actor,
    )
