"""What the orders row says is still owed, and where that answer comes from.

The row carries no payment state anyone types in. `attach_settlement` reads the
supplier ledger — the billed figure from this order's `purchase_invoice` entries,
the paid figure from the supplier's recorded `supplier_payment` entries — so a
corrected ledger corrects the row and there is no second version of the truth.

One convention is applied and these tests pin it: a supplier payment is recorded
against the SUPPLIER, not against an invoice (the payment screen has no order
field), so money paid settles the oldest thing owed first — the switch-day
opening balance, then invoices in order-date order.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

from pharmaos_api.models import Branch, Supplier, User
from pharmaos_api.services import pilot_import, purchase_service
from tests.test_reports_m5 import _make_med, _po, _receive_lines, pharmacy_today


@pytest.fixture
async def supplier(db_session) -> Supplier:  # type: ignore[no-untyped-def]
    s = Supplier(name=f"مورد {uuid.uuid4().hex[:8]}", is_active=True)
    db_session.add(s)
    await db_session.commit()
    return s


@pytest.fixture
async def branch(db_session) -> Branch:  # type: ignore[no-untyped-def]
    row = (
        await db_session.execute(
            text(
                "INSERT INTO branches (name, country_code, currency_code) "
                "VALUES (:n, 'EG', 'EGP') RETURNING id"
            ).bindparams(n=f"فرع {uuid.uuid4().hex[:6]}")
        )
    ).scalar_one()
    await db_session.commit()
    return await db_session.get(Branch, row)


async def _order_rows(db_session, branch: Branch) -> dict[str, dict[str, object]]:  # type: ignore[no-untyped-def]
    """The orders list as the screen asks for it, keyed by order number."""
    rows, _ = await purchase_service.list_purchase_orders(db_session, branch_id=branch.id)
    await purchase_service.attach_settlement(db_session, rows)
    return {str(row["po_number"]): row for row in rows}


async def _delivered_order(
    db_session,  # type: ignore[no-untyped-def]
    actor: User,
    branch: Branch,
    supplier: Supplier,
    *,
    qty: str = "10",
    cost: str = "25",
) -> object:
    """A purchase order taken all the way to goods-in, which is what posts the
    payable this row reads."""
    _, med_id, packaging_id = await _make_med(db_session, branch.id)
    po, items = await _po(
        db_session, actor, branch, supplier, med_id, packaging_id, lines=[(qty, cost)]
    )
    await purchase_service.submit(db_session, actor=actor, po=po)
    await purchase_service.approve(db_session, actor=actor, po=po)
    await _receive_lines(db_session, actor, po, items, receipts=[(0, qty)])
    return po


async def _pay(db_session, actor: User, branch: Branch, supplier: Supplier, amount: str) -> None:  # type: ignore[no-untyped-def]
    await pilot_import.post_supplier_payment(
        db_session,
        actor=actor,
        branch_id=branch.id,
        supplier_id=supplier.id,
        amount=Decimal(amount),
        method="cash",
    )
    await db_session.commit()


async def test_an_order_nothing_was_delivered_on_owes_nothing(
    db_session, seeded_user, branch, supplier
) -> None:
    """`uninvoiced` is not a quiet `unpaid`: a draft has no payable behind it, and
    a row that said "غير مدفوع" on it would invent a debt."""
    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    _, med_id, packaging_id = await _make_med(db_session, branch.id)
    po, _ = await _po(
        db_session, actor, branch, supplier, med_id, packaging_id, lines=[("10", "25")]
    )

    row = (await _order_rows(db_session, branch))[po.po_number]

    assert row["settlement"] == {
        "state": "uninvoiced",
        "invoiced": "0.00",
        "settled": "0.00",
        "outstanding": "0.00",
    }


async def test_a_delivered_order_nobody_paid_says_unpaid(
    db_session, seeded_user, branch, supplier
) -> None:
    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    po = await _delivered_order(db_session, actor, branch, supplier)

    settlement = (await _order_rows(db_session, branch))[po.po_number]["settlement"]  # type: ignore[index]

    # 10 tablets at 25 = 250 billed by the goods-in, and nothing paid against it.
    assert settlement == {
        "state": "unpaid",
        "invoiced": "250.00",
        "settled": "0.00",
        "outstanding": "250.00",
    }


async def test_a_partial_payment_leaves_the_rest_outstanding(
    db_session, seeded_user, branch, supplier
) -> None:
    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    po = await _delivered_order(db_session, actor, branch, supplier)
    await _pay(db_session, actor, branch, supplier, "100")

    settlement = (await _order_rows(db_session, branch))[po.po_number]["settlement"]  # type: ignore[index]

    assert settlement == {
        "state": "part_paid",
        "invoiced": "250.00",
        "settled": "100.00",
        "outstanding": "150.00",
    }


async def test_paying_the_whole_invoice_settles_the_order(
    db_session, seeded_user, branch, supplier
) -> None:
    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    po = await _delivered_order(db_session, actor, branch, supplier)
    await _pay(db_session, actor, branch, supplier, "250")

    settlement = (await _order_rows(db_session, branch))[po.po_number]["settlement"]  # type: ignore[index]

    assert settlement == {
        "state": "paid",
        "invoiced": "250.00",
        "settled": "250.00",
        "outstanding": "0.00",
    }


async def test_a_payment_settles_the_oldest_invoice_first(
    db_session, seeded_user, branch, supplier
) -> None:
    """The convention, made visible: one payment against a supplier with two
    delivered orders settles the older one and leaves the newer one unpaid."""
    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    older = await _delivered_order(db_session, actor, branch, supplier, qty="10", cost="25")
    newer = await _delivered_order(db_session, actor, branch, supplier, qty="4", cost="25")
    # The list orders by creation, not by order date; give the second order a
    # later order_date so "oldest" means what the convention says it means.
    await db_session.execute(
        text("UPDATE purchase_orders SET order_date = :d WHERE id = :i").bindparams(
            d=pharmacy_today() - dt.timedelta(days=10), i=older.id
        )
    )
    await db_session.commit()

    await _pay(db_session, actor, branch, supplier, "250")

    rows = await _order_rows(db_session, branch)
    assert rows[older.po_number]["settlement"]["state"] == "paid"  # type: ignore[index]
    assert rows[newer.po_number]["settlement"]["state"] == "unpaid"  # type: ignore[index]
    assert rows[newer.po_number]["settlement"]["outstanding"] == "100.00"  # type: ignore[index]


async def test_an_opening_balance_takes_the_payment_before_any_invoice(
    db_session, seeded_user, branch, supplier
) -> None:
    """The switch-day balance is the oldest debt there is, so it is settled
    before an invoice written afterwards — otherwise the pharmacy would read an
    order as paid while the balance it started with is still open."""
    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    await db_session.execute(
        text(
            "INSERT INTO supplier_ledger_entries"
            " (branch_id, supplier_id, entry_type, amount, note, business_day, created_by)"
            " VALUES (:b, :s, 'opening_balance', :a, :n, CURRENT_DATE, :u)"
        ).bindparams(b=branch.id, s=supplier.id, a=Decimal("100"), n="رصيد افتتاحي", u=actor.id)
    )
    await db_session.commit()
    po = await _delivered_order(db_session, actor, branch, supplier)
    await _pay(db_session, actor, branch, supplier, "150")

    settlement = (await _order_rows(db_session, branch))[po.po_number]["settlement"]  # type: ignore[index]

    # 150 paid: 100 closes the opening balance, 50 reaches the invoice.
    assert settlement == {
        "state": "part_paid",
        "invoiced": "250.00",
        "settled": "50.00",
        "outstanding": "200.00",
    }


async def test_a_supplier_in_credit_does_not_mark_a_later_invoice_paid(
    db_session, seeded_user, branch, supplier
) -> None:
    """A negative opening balance is money the pharmacy already had with the
    distributor. Nobody paid this invoice, so the row must not say they did; the
    credit stays visible on the supplier's own balance."""
    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    await db_session.execute(
        text(
            "INSERT INTO supplier_ledger_entries"
            " (branch_id, supplier_id, entry_type, amount, note, business_day, created_by)"
            " VALUES (:b, :s, 'opening_balance', :a, :n, CURRENT_DATE, :u)"
        ).bindparams(
            b=branch.id, s=supplier.id, a=Decimal("-500"), n="رصيد افتتاحي (دائن)", u=actor.id
        )
    )
    await db_session.commit()
    po = await _delivered_order(db_session, actor, branch, supplier)

    settlement = (await _order_rows(db_session, branch))[po.po_number]["settlement"]  # type: ignore[index]

    assert settlement == {
        "state": "unpaid",
        "invoiced": "250.00",
        "settled": "0.00",
        "outstanding": "250.00",
    }


async def test_settlement_is_read_for_the_page_not_the_whole_history(
    db_session, seeded_user, branch, supplier
) -> None:
    """The list asks for its own orders; an order outside the page must not
    change what the page's rows say."""
    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    inside = await _delivered_order(db_session, actor, branch, supplier, qty="10", cost="25")
    other_branch = await db_session.execute(
        text(
            "INSERT INTO branches (name, country_code, currency_code) "
            "VALUES (:n, 'EG', 'EGP') RETURNING id"
        ).bindparams(n=f"فرع {uuid.uuid4().hex[:6]}")
    )
    elsewhere = await db_session.get(Branch, other_branch.scalar_one())
    await db_session.commit()
    await _delivered_order(db_session, actor, elsewhere, supplier, qty="40", cost="25")

    rows, _ = await purchase_service.list_purchase_orders(db_session, branch_id=branch.id)
    await purchase_service.attach_settlement(db_session, rows)

    assert [row["po_number"] for row in rows] == [inside.po_number]
    assert rows[0]["settlement"]["invoiced"] == "250.00"  # type: ignore[index]
