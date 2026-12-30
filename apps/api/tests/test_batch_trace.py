"""Forward traceability: where the SOLD units of a batch or a lot went.

The other half of the recall story. Every other batch route is about the box on the shelf; these
two ask about the boxes that left the building. `invoice_items.batch_id` already names the batch
each sold slice came from, so the answer is a join - but the questions have two shapes and they are
not the same question:

* a batch id is what the rows carry;
* a lot number is what a recall notice says, and one lot can arrive in two deliveries with two
  expiries.

Both must count INVOICES, not lines: one receipt that carried two batches of the same lot is one
receipt, and "17 receipts" repeated into a phone call has to mean 17 people's receipts.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.services import inventory_service
from pharmaos_api.timeutil import pharmacy_today
from tests import test_batch_tracking_m4 as _tracking
from tests.customer_support import new_customer
from tests.test_batch_tracking_m4 import _make_sellable_med
from tests.test_inventory_api import _login, _seed_user

# THE FIXTURES ARE RE-EXPORTED, NOT IMPORTED. Every test in this file takes `actor`, `branch` or
# `_memberships_are_explicit` as parameters, and a parameter whose name is also an imported name
# is a redefinition - which ruff reports, correctly, as F811. Binding the fixture objects to the
# same names gives pytest the same fixtures with the same dependencies and the same autouse
# reach, without a name that is both imported and redefined. The objects are the ones defined in
# tests/test_batch_tracking_m4.py; nothing is duplicated here.  `_drawer` IS DELIBERATELY NOT
# RE-EXPORTED. That fixture opens a cash session for every test in its module, invisibly, and
# this file's sale would then depend on a precondition neither a reader nor
# apps/api/scripts/check-sale-session.py can see - which is how this file rang sales with no
# drawer visible anywhere in it. The drawer is opened in `sales_service_sell` instead, where the
# sale is.
actor = _tracking.actor
branch = _tracking.branch
_memberships_are_explicit = _tracking._memberships_are_explicit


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
    return {
        "med_id": med_id,
        "barcode": barcode,
        "number": number,
        "first": first,
        "second": second,
    }


async def test_lot_trace_returns_every_batch_and_counts_invoices(
    db_session: AsyncSession, actor: User, branch: Branch, lot: dict
) -> None:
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


async def test_a_sale_with_a_customer_names_them(
    db_session: AsyncSession, actor: User, branch: Branch, lot: dict
) -> None:
    """THE PATH WITH NO TEST BEHIND IT WAS THE FEATURE ITSELF. The difference between a list of
    receipts and a list of people is the outer join to `customers` -> `data_subjects`, and until
    this test existed it had never run: every sale in the file was a walk-in, so `with_customer`
    was asserted to be zero and the join could have been wrong in either direction without a red
    test."""
    person = await new_customer(db_session, "سارة أحمد", "01000000001")
    await sales_service_sell(db_session, actor, branch, lot["barcode"], "1", customer_id=person.id)
    result = await inventory_service.trace_lot_forward(
        db_session, branch_id=branch.id, batch_number=lot["number"]
    )
    assert result is not None
    assert result["totals"]["with_customer"] == 1
    assert result["totals"]["walk_in"] == 0
    assert result["invoices"][0]["customer_name"] == "سارة أحمد"
    # THE ID AND THE NUMBER BOTH. One opens the receipt, the other is what a person reads aloud.
    assert result["invoices"][0]["invoice_id"]
    assert result["invoices"][0]["invoice_number"]


async def test_an_unknown_lot_is_none_and_not_an_empty_answer(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """'No batch carries this number' and 'this lot sold nothing' are different sentences, and only
    the first one means the person holding the notice mistyped it."""
    assert (
        await inventory_service.trace_lot_forward(
            db_session, branch_id=branch.id, batch_number="NOT-A-LOT"
        )
        is None
    )


@pytest.fixture
async def signed_in(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> httpx.AsyncClient:
    """THE ROUTE TEST NEEDS A SESSION, NOT A DEPENDENCY OVERRIDE.

    The first version of this test used the suite's bare `client` and got 401 E-AUTH-001: the
    refusal comes from middleware before any dependency, so overriding `get_current_user` changes
    nothing. The login helper the other route tests use is the pattern that reaches the route."""
    await _login(client, await _seed_user(db_session, "super_admin", branch.id))
    return client


async def test_the_lot_route_answers_and_404s(
    db_session: AsyncSession, actor: User, branch: Branch, lot: dict, signed_in: httpx.AsyncClient
) -> None:
    client = signed_in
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


async def test_the_batch_route_404s_for_a_batch_that_is_gone(
    db_session: AsyncSession, actor: User, branch: Branch, signed_in: httpx.AsyncClient
) -> None:
    """THE PATH NOTHING TOUCHED. The lot route's not-found was exercised and went red on a real
    bug; the batch route's was reached by no test at all, so it would have been discovered by a
    pharmacist who typed a batch id that had been deleted - as a 500, not a 404."""
    gone = await signed_in.get(
        "/api/v1/inventory/batches/00000000-0000-0000-0000-000000000000/trace",
        params={"branch_id": str(branch.id)},
    )
    assert gone.status_code == 404, gone.text


async def sales_service_sell(db_session, actor, branch, barcode: str, qty: str, customer_id=None):
    from pharmaos_api.services import sales_service
    from pharmaos_api.services.sales_service import SaleLine
    from tests.drawer_support import open_drawer

    # A SALE BELONGS TO AN OPEN DRAWER (17 Dec, E-CSH-005), so the drawer is opened here, beside the
    # sale, rather than by an autouse fixture imported from another module. The session has to be
    # open before create_sale or the service refuses the sale with E-CSH-005 and every assertion
    # about the trace is made against a sale that never happened. Opening it in the helper also
    # means the fact is in the file for the static check in apps/api/scripts/check-sale-session.py,
    # which reads files and cannot follow a fixture.
    await open_drawer(db_session, actor, branch.id)
    return await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(qty), barcode=barcode)],
        cashier=actor,
        customer_id=customer_id,
    )
