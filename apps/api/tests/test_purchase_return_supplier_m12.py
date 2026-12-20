"""A purchase return may only move the balance of the distributor who supplied it.

A batch knows which supplier delivered it (`medication_batches.supplier_id`), and a
purchase return is the document that lowers that supplier's payable. Nothing tied
the two together: `create_draft` took `supplier_id` from the caller and looked the
batch up by id + branch only, so goods bought from supplier A could be returned
against supplier B's account — B's balance falls for a delivery it never made,
and A's balance keeps a debt for goods that went back. That is invisible until a
distributor disagrees with the pharmacy's statement.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

from pharmaos_api.models import Branch, Supplier, User
from pharmaos_api.services import purchase_return_service as svc
from pharmaos_api.services import purchase_service
from tests.test_reports_m5 import _make_med, _po, _receive_lines


@pytest.fixture
async def supplier(db_session):  # type: ignore[no-untyped-def]
    s = Supplier(name=f"مورد {uuid.uuid4().hex[:8]}", is_active=True)
    db_session.add(s)
    await db_session.commit()
    return s


@pytest.fixture
async def other_supplier(db_session):  # type: ignore[no-untyped-def]
    s = Supplier(name=f"مورد آخر {uuid.uuid4().hex[:8]}", is_active=True)
    db_session.add(s)
    await db_session.commit()
    return s


@pytest.fixture
async def branch(db_session):  # type: ignore[no-untyped-def]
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


async def _payable(db_session, supplier_id) -> Decimal:  # type: ignore[no-untyped-def]
    return Decimal(
        str(
            (
                await db_session.execute(
                    text(
                        "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries "
                        "WHERE supplier_id = :s AND NOT is_deleted"
                    ).bindparams(s=supplier_id)
                )
            ).scalar_one()
        )
    )


async def test_a_return_against_the_wrong_supplier_is_refused(
    db_session, seeded_user, branch, supplier, other_supplier
) -> None:
    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    _, med_id, packaging_id = await _make_med(db_session, branch.id)
    po, items = await _po(
        db_session, actor, branch, supplier, med_id, packaging_id, lines=[("10", "25")]
    )
    await purchase_service.submit(db_session, actor=actor, po=po)
    await purchase_service.approve(db_session, actor=actor, po=po)
    await _receive_lines(db_session, actor, po, items, receipts=[(0, "10")])

    batch_id = (
        await db_session.execute(
            text(
                "SELECT id FROM medication_batches WHERE branch_id = :b "
                "AND medication_id = :m AND NOT is_deleted ORDER BY received_at DESC LIMIT 1"
            ).bindparams(b=branch.id, m=med_id)
        )
    ).scalar_one()

    owed_to_the_real_one = await _payable(db_session, supplier.id)
    assert owed_to_the_real_one == Decimal("250.00"), owed_to_the_real_one

    # The goods came from `supplier`; the return names `other_supplier`.
    with pytest.raises(Exception) as refused:
        await svc.create_draft(
            db_session,
            actor=actor,
            branch_id=branch.id,
            supplier_id=other_supplier.id,
            lines=[svc.PurchaseReturnLine(batch_id=batch_id, quantity=Decimal("5"))],
            return_date=dt.date.today(),
            reason="بضاعة راجعة",
        )
    message = str(refused.value)
    assert "supplier" in message.lower(), message
    assert supplier.name in message, message  # names the supplier the lot came from

    assert await _payable(db_session, other_supplier.id) == Decimal(
        "0.00"
    ), "the wrong distributor's balance was reduced"
    assert await _payable(db_session, supplier.id) == Decimal("250.00")


async def test_a_return_of_a_lot_with_no_supplier_is_refused(
    db_session, seeded_user, branch, supplier
) -> None:
    """A return moves money against a named distributor, so a lot with no recorded
    supplier cannot go back until somebody says where it came from."""
    from pharmaos_api.models import Medication
    from pharmaos_api.services import inventory_service
    from pharmaos_api.timeutil import pharmacy_today

    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    med = Medication(trade_name=f"دوا {uuid.uuid4().hex[:6]}", trade_name_ar=None)
    db_session.add(med)
    await db_session.flush()
    batch = await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=med.id,
        batch_number=f"NS-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal("10"),
        purchase_price=Decimal("7.5000"),
    )
    assert batch.supplier_id is None

    with pytest.raises(Exception) as refused:
        await svc.create_draft(
            db_session,
            actor=actor,
            branch_id=branch.id,
            supplier_id=supplier.id,
            lines=[svc.PurchaseReturnLine(batch_id=batch.id, quantity=Decimal("2"))],
            return_date=dt.date.today(),
            reason="بضاعة بدون مصدر",
        )
    message = str(refused.value)
    assert "supplier" in message.lower(), message
    assert str(batch.id) in message, message  # names the lot to fix
