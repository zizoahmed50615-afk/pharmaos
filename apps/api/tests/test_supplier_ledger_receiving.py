"""Receiving a purchase order creates a payable, not stock that arrived free.

Before this, purchase receiving wrote a batch and a movement and nothing else, so
the product believed every delivery was free and a supplier balance could only
ever be the switch-day opening figure. This test proves the debt follows the
stock through the same transaction.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

from pharmaos_api.models import Branch, Supplier, User
from pharmaos_api.services import purchase_service
from tests.test_reports_m5 import _make_med, _po, _receive_lines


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


async def test_receiving_posts_a_payable_for_the_delivery(
    db_session, seeded_user, branch, supplier
) -> None:
    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    _, med_id, packaging_id = await _make_med(db_session, branch.id)
    po, items = await _po(
        db_session, actor, branch, supplier, med_id, packaging_id, lines=[("10", "25")]
    )

    await purchase_service.submit(db_session, actor=actor, po=po)
    await purchase_service.approve(db_session, actor=actor, po=po)
    await _receive_lines(db_session, actor, po, items, receipts=[(0, "10")])

    balance = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries "
                "WHERE supplier_id = :s"
            ).bindparams(s=supplier.id)
        )
    ).scalar_one()
    # 10 tablets at 25 = 250 owed, written in the same transaction as the stock
    assert balance == Decimal("250")

    entries = (
        await db_session.execute(
            text(
                "SELECT entry_type, purchase_order_id FROM supplier_ledger_entries "
                "WHERE supplier_id = :s"
            ).bindparams(s=supplier.id)
        )
    ).all()
    assert len(entries) == 1
    assert entries[0][0] == "purchase_invoice"
    assert entries[0][1] == po.id


async def test_a_supplier_payment_is_the_negative_entry_that_makes_the_balance_fall(
    db_session, seeded_user, branch, supplier
) -> None:
    """A ledger that only grows is a running total, not a debt."""

    from pharmaos_api.services import pilot_import as pi

    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    await pi.post_supplier_payment(
        db_session,
        actor=actor,
        branch_id=branch.id,
        supplier_id=supplier.id,
        amount=Decimal("150"),
        method="bank",
        note="transfer",
        reference="شيك 4451",
    )
    await db_session.commit()

    stored_reference = (
        await db_session.execute(
            text(
                "SELECT reference FROM supplier_ledger_entries WHERE supplier_id = :s"
            ).bindparams(s=supplier.id)
        )
    ).scalar_one()
    assert stored_reference == "شيك 4451"

    balance = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries "
                "WHERE supplier_id = :s"
            ).bindparams(s=supplier.id)
        )
    ).scalar_one()
    assert balance == Decimal("-150")


async def test_a_payment_without_a_method_is_refused(
    db_session, seeded_user, branch, supplier
) -> None:
    from pharmaos_api.services import pilot_import as pi

    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    with pytest.raises(ValueError):
        await pi.post_supplier_payment(
            db_session,
            actor=actor,
            branch_id=branch.id,
            supplier_id=supplier.id,
            amount=Decimal("100"),
            method="",
        )


async def test_the_payment_endpoint_records_a_payment_and_reports_the_balance(
    client, db_session, seeded_user, branch, supplier
) -> None:
    """The everyday act: a pharmacist pays a distributor and the debt falls."""


    from pharmaos_api.models import User as UserModel

    actor = await db_session.get(UserModel, uuid.UUID(seeded_user["id"]))
    await pi_post_payable(db_session, actor, branch.id, supplier.id)

    login = await client.post(
        "/api/v1/auth/login",
        json={"username": seeded_user["username"], "password": seeded_user["password"]},
    )
    assert login.status_code == 200, login.text
    csrf = login.json()["data"]["csrf_token"]
    before = await client.get(
        f"/api/v1/purchases/suppliers/{supplier.id}/balance",
        headers={"x-csrf-token": csrf},
    )
    assert before.status_code == 200, before.text
    assert before.json()["data"]["balance"] == "250.00"
    assert before.json()["data"]["payments_recorded"] == 0

    paid = await client.post(
        f"/api/v1/purchases/suppliers/{supplier.id}/payments",
        json={
            "amount": "100",
            "method": "bank",
            "reference": "فاتورة 1234",
            "branch_id": str(branch.id),
            "note": "تحويل بنكي",
        },
        headers={"x-csrf-token": csrf},
    )
    assert paid.status_code == 200, paid.text
    assert paid.json()["data"]["balance"] == "150.00"

    after = await client.get(
        f"/api/v1/purchases/suppliers/{supplier.id}/balance",
        headers={"x-csrf-token": csrf},
    )
    assert after.json()["data"]["payments_recorded"] == 1


async def pi_post_payable(db_session, actor, branch_id, supplier_id) -> None:
    from pharmaos_api.services import pilot_import

    await db_session.execute(
        text(
            "INSERT INTO purchase_orders (branch_id, supplier_id, status, po_number, currency_code)"
            " VALUES (:b, :s, 'received', :n, 'EGP') RETURNING id"
        ).bindparams(b=branch_id, s=supplier_id, n=f"PO-{uuid.uuid4().hex[:8]}")
    )
    po_id = (
        await db_session.execute(
            text("SELECT id FROM purchase_orders WHERE supplier_id = :s LIMIT 1").bindparams(
                s=supplier_id
            )
        )
    ).scalar_one()
    await pilot_import.post_supplier_payable(
        db_session,
        actor=actor,
        branch_id=branch_id,
        supplier_id=supplier_id,
        amount=Decimal("250"),
        purchase_order_id=po_id,
        note="delivery",
    )
    await db_session.commit()
