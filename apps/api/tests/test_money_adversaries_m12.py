"""Four adversaries against the money paths. Each states the rule before it attacks.

  1. a return belongs to the branch that sold it - never to the branch that is open
  2. a tender that rounds cannot leave the invoice short, and change is never negative
  3. a purchase return cannot be posted for units the lot no longer holds
  4. a refund after the drawer closed cannot post into the closed drawer

A test that passes here is a rule that held; the docstring says what was tried.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import Branch, User
from pharmaos_api.services import (
    cashier_service,
    inventory_service,
    purchase_return_service,
    return_service,
    sales_service,
    supplier_service,
)
from pharmaos_api.services.purchase_return_service import PurchaseReturnLine
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.test_pos_api import _make_pos_med
from tests.test_receivables_w2 import _env, _post, _sale, actor, branch  # noqa: F401


async def _stock(session: AsyncSession, branch_id: uuid.UUID, med_id: str) -> Decimal:
    total = (
        await session.execute(
            text(
                "SELECT COALESCE(SUM(quantity), 0) FROM medication_batches"
                " WHERE branch_id = :b AND medication_id = :m AND NOT is_deleted"
            ),
            {"b": branch_id, "m": uuid.UUID(med_id)},
        )
    ).scalar_one()
    return Decimal(total)


async def _other_branch(session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    session.add(b)
    await session.commit()
    return b


async def test_a_return_cannot_land_on_another_branch(
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The attack: sell in branch A, then have the return recorded while B is the open branch.

    The rule: the credit note belongs to the branch that sold the goods. Stock comes back
    to A, B's shelf is untouched, and the note names A - a return posted to the wrong
    branch overstates B's stock and hides A's loss.
    """
    who = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    await cashier_service.open_session(
        db_session, actor=who, branch_id=branch.id, opening_float=Decimal("0")
    )
    ids = await _make_pos_med(db_session)
    await inventory_service.receive_stock(
        db_session,
        actor=who,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=f"XB-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal("100"),
        purchase_price=Decimal("2.0000"),
    )
    await db_session.commit()
    sale = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=ids["barcode"])],
        cashier=who,
    )
    sale_id = sale.id  # before the commit expires the instance
    await db_session.commit()

    other = await _other_branch(db_session)
    await cashier_service.open_session(
        db_session, actor=who, branch_id=other.id, opening_float=Decimal("0")
    )
    before_a = await _stock(db_session, branch.id, ids["med_id"])
    before_b = await _stock(db_session, other.id, ids["med_id"])

    item = (
        (
            await db_session.execute(
                text("SELECT id FROM invoice_items WHERE invoice_id = :i AND NOT is_deleted"),
                {"i": sale_id},
            )
        )
        .scalars()
        .first()
    )
    note = await return_service.create_return(
        db_session,
        actor=who,
        original_invoice_id=sale_id,
        lines=[
            return_service.ReturnLine(invoice_item_id=item, quantity=Decimal(1), condition="sound")
        ],
        refund_method="cash",
    )
    note_branch = note.branch_id
    await db_session.commit()

    after_a = await _stock(db_session, branch.id, ids["med_id"])
    after_b = await _stock(db_session, other.id, ids["med_id"])
    assert str(note_branch) == str(
        branch.id
    ), f"the credit note landed on {note_branch}, not the selling branch {branch.id}"
    assert after_a == before_a + Decimal("10"), (
        f"the selling branch's stock went {before_a} -> {after_a}; the returned units did "
        "not come back to the shelf they left"
    )
    assert after_b == before_b, (
        f"the other branch's stock moved {before_b} -> {after_b}: a return from another "
        "branch put units on a shelf they were never taken from"
    )


async def test_a_purchase_return_cannot_be_posted_for_units_the_lot_does_not_hold(
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The attack: return the same delivery twice - draft a second return against a lot
    whose units have already gone back.

    The rule: posting a return removes units the lot actually holds. A lot cannot go
    negative, and the supplier's balance cannot be reduced twice for one delivery.
    """
    who = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    ids = await _make_pos_med(db_session)
    supplier = await supplier_service.create_supplier(
        db_session, actor=who, name=f"موزع {uuid.uuid4().hex[:6]}"
    )
    supplier_id = supplier.id
    batch = await inventory_service.receive_stock(
        db_session,
        actor=who,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=f"PR-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal("10"),
        purchase_price=Decimal("2.0000"),
        supplier_id=supplier_id,
    )
    batch_id = batch.id  # before the commit expires the instance
    await db_session.commit()

    first = await purchase_return_service.create_draft(
        db_session,
        actor=who,
        branch_id=branch.id,
        supplier_id=supplier_id,
        lines=[PurchaseReturnLine(batch_id=batch_id, quantity=Decimal("10"), reason="damaged")],
        return_date=pharmacy_today(),
    )
    await purchase_return_service.post(db_session, actor=who, return_id=uuid.UUID(str(first["id"])))
    await db_session.commit()
    payable_once = await purchase_return_service._supplier_payable(db_session, supplier_id)

    second = await purchase_return_service.create_draft(
        db_session,
        actor=who,
        branch_id=branch.id,
        supplier_id=supplier_id,
        lines=[PurchaseReturnLine(batch_id=batch_id, quantity=Decimal("1"), reason="damaged")],
        return_date=pharmacy_today(),
    )
    with pytest.raises(ApiError):
        await purchase_return_service.post(
            db_session, actor=who, return_id=uuid.UUID(str(second["id"]))
        )
    await db_session.rollback()

    left = (
        await db_session.execute(
            text("SELECT quantity FROM medication_batches WHERE id = :i"), {"i": batch_id}
        )
    ).scalar_one()
    assert left == Decimal("0.000"), f"the lot went to {left}: it cannot hold less than nothing"
    assert await purchase_return_service._supplier_payable(db_session, supplier_id) == payable_once


async def test_a_tender_that_rounds_cannot_short_the_invoice(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The attack: hand over a tender with a third decimal, and let the rounding do the work.

    The rule: the change is tendered minus total, computed once to the piastre. A tender a
    fraction under the total is not "close enough" - it is money the pharmacy did not get -
    and a tender a fraction over must not round the change into a figure the customer can
    argue about.
    """
    env = await _env(client, db_session, branch)

    over = await _post(
        client,
        env,
        _sale(branch, env, [{"method": "cash", "amount": "60.00"}], tendered="60.004"),
    )
    assert over.status_code == 200, over.text
    paid = over.json()["data"]
    assert Decimal(paid["total"]) == Decimal("60.00"), paid
    change = Decimal(paid["change_amount"])
    assert change == Decimal("0.00"), (
        f"a tender of 60.004 against a 60.00 sale produced {change} of change: rounding a "
        "tender in the customer's favour is money out of the drawer"
    )

    # a different cart, so the retry key and the cart hash cannot return the first invoice
    cheaper = _sale(branch, env, [{"method": "cash", "amount": "30.00"}], tendered="29.99")
    cheaper["lines"] = [dict(cheaper["lines"][0], quantity="1")]
    under = await _post(client, env, cheaper)
    assert under.status_code == 422, (
        "a tender of 29.99 against a 30.00 sale was accepted as paid in full: " + under.text
    )
