"""OPS-07: FEFO, a quarantined lot, an expired lot, and a stocktake that leaves a trail.

The roadmap's acceptance line (docs/ERP-MASTER-ROADMAP-v3-ar.md, V3-5 phase 1):

    الأقرب انتهاءً يصرف أولًا              the nearest expiry is dispensed first
    لا بيع منتهي/محجور/مسحوب               no sale of an expired, quarantined or written-off lot
    كل تسوية بحركة وسبب ومنفذ              every adjustment carries a movement, a reason and an
                                           actor

tests/test_inventory_fixes_m1.py proves the batch arithmetic and the row lock,
test_near_expiry_warning.py the alert bands, and the stocktake screens have their own files. This
file walks one product through two lots, a sale that must cross them in expiry order, a hold, an
expiry and a count - and then reads the movement log, because "every adjustment has a trail" is a
claim about rows, not about a response.

What it does NOT prove: the shelf-count screen (the count is applied through the service here), the
expiry alert thresholds, a write-off of damaged goods (write_off_damaged has its own file), and the
concurrency of a count against a sale (test_inventory_fixes_m1.py owns that).
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, MedicationPackaging, Role, User
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import inventory_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer
from tests.test_pos_api import _login

PASSWORD = "T3st@user!"
PRICE = Decimal("30.00")


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع OPS-07 {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _seller(db_session: AsyncSession, branch_id: uuid.UUID) -> User:
    role = (await db_session.execute(select(Role).where(Role.code == "pharmacist"))).scalar_one()
    user = User(
        username=f"ops07_{uuid.uuid4().hex[:6]}",
        full_name="م صيدلي",
        password_hash=hash_password(PASSWORD),
        role_id=role.id,
    )
    db_session.add(user)
    await db_session.flush()
    await db_session.execute(
        text(
            "INSERT INTO user_branches (user_id, branch_id) VALUES (:u, :b) "
            "ON CONFLICT (user_id, branch_id) DO NOTHING"
        ),
        {"u": user.id, "b": branch_id},
    )
    await db_session.commit()
    return user


async def _item(db_session: AsyncSession) -> dict[str, str]:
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
        trade_name=f"OPS07 {uuid.uuid4().hex[:6]}",
        trade_name_ar=f"صنف الصلاحية {uuid.uuid4().hex[:6]}",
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


async def _batch_qty(db_session: AsyncSession, batch_id: str) -> Decimal:
    return Decimal(
        (
            await db_session.execute(
                text(
                    "SELECT quantity FROM medication_batches WHERE id = CAST(:b AS uuid)"
                ).bindparams(b=batch_id)
            )
        ).scalar_one()
    )


async def _cached(db_session: AsyncSession, branch_id: uuid.UUID, med_id: str) -> Decimal:
    return Decimal(
        (
            await db_session.execute(
                text(
                    "SELECT cached_quantity FROM branch_inventory "
                    "WHERE branch_id = :b AND medication_id = CAST(:m AS uuid)"
                ).bindparams(b=branch_id, m=med_id)
            )
        ).scalar_one()
    )


async def test_fefo_a_hold_an_expiry_and_a_count_that_leaves_a_trail(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    seller = await _seller(db_session, branch.id)
    # Taken now, while the row is loaded: every commit below expires this instance, and an
    # expired attribute read in async SQLAlchemy is IO outside the greenlet.
    seller_username, seller_id = seller.username, seller.id
    ids = await _item(db_session)

    near = await inventory_service.receive_stock(
        db_session,
        actor=seller,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=f"NEAR-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=20),
        quantity=Decimal(3),
        purchase_price=Decimal("18.00"),
    )
    far = await inventory_service.receive_stock(
        db_session,
        actor=seller,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=f"FAR-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=300),
        quantity=Decimal(3),
        purchase_price=Decimal("18.00"),
    )
    # The ids are taken BEFORE the commit: the commit expires the instances, and reading
    # an expired attribute in async SQLAlchemy is IO outside the greenlet (MissingGreenlet).
    near_id, far_id = str(near.id), str(far.id)
    await db_session.commit()
    assert await _cached(db_session, branch.id, ids["med_id"]) == Decimal(6)

    await open_drawer(db_session, seller, branch.id)

    # FEFO: four units sold out of 3 near-expiry and 3 far, so the near lot empties first.
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[
            SaleLine(
                quantity=Decimal(4),
                medication_id=uuid.UUID(ids["med_id"]),
                packaging_id=uuid.UUID(ids["strip_id"]),
            )
        ],
        cashier=seller,
    )
    total = invoice.total
    await db_session.commit()
    assert total == PRICE * 4

    near_qty = await _batch_qty(db_session, near_id)
    assert near_qty == Decimal(
        0
    ), f"the near-expiry lot still holds {near_qty}: FEFO did not take it first"
    assert await _batch_qty(db_session, far_id) == Decimal(
        2
    ), f"the far lot holds {await _batch_qty(db_session, far_id)}: expected 3 - 1"
    assert await _cached(db_session, branch.id, ids["med_id"]) == Decimal(2)
    assert await inventory_service.drift_check(db_session, branch.id) == []

    # THE HOLD, THE EXPIRY AND THE COUNT GO THROUGH THE API THE SCREEN USES, so the test
    # exercises the route's own row lock and not only the service. (The service calls in
    # this file would read attributes the previous commit expired; the route owns its
    # session, which is also how the counter does it.)
    csrf = await _login(client, seller_username)
    headers = {"X-CSRF-Token": csrf, "Idempotency-Key": f"ops07-{uuid.uuid4().hex}"}

    held = await client.post(
        f"/api/v1/inventory/batches/{far_id}/status",
        headers=headers,
        json={"status": "quarantined", "reason": "شك في سلسلة التبريد"},
    )
    assert held.status_code == 200, held.text
    assert await _cached(db_session, branch.id, ids["med_id"]) == Decimal(
        0
    ), "a quarantined lot is still counted as sellable"

    # A SALE AGAINST THE HELD LOT, through the counter's own route: refused, and for the
    # reason that names the hold rather than a missing quantity.
    def _sale_body() -> dict[str, object]:
        return {
            "branch_id": str(branch.id),
            "lines": [
                {"medication_id": ids["med_id"], "packaging_id": ids["strip_id"], "quantity": "1"}
            ],
            "payment_method": "cash",
        }

    refused = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"ops07-held-{uuid.uuid4().hex}"},
        json=_sale_body(),
    )
    assert refused.status_code == 409, f"a sale against a held lot was accepted: {refused.text}"
    assert (
        refused.json()["error"]["code"] == "E-STK-002"
    ), f"the held lot was refused as {refused.json()['error']['code']}, not E-STK-002"

    # AN EXPIRED LOT IS NOT SELLABLE EITHER.
    expired = await client.post(
        f"/api/v1/inventory/batches/{far_id}/status",
        headers=headers,
        json={"status": "expired", "reason": "انتهت صلاحيته"},
    )
    assert expired.status_code == 200, expired.text
    assert await _cached(db_session, branch.id, ids["med_id"]) == Decimal(0)
    expired_refusal = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"ops07-exp-{uuid.uuid4().hex}"},
        json=_sale_body(),
    )
    assert (
        expired_refusal.status_code == 409
    ), f"a sale against an expired lot was accepted: {expired_refusal.text}"
    assert expired_refusal.json()["error"]["code"] == "E-STK-002", expired_refusal.text

    # A COUNT: the shelf is re-counted to 2 on the near lot, with a reason.
    counted = await client.post(
        f"/api/v1/inventory/batches/{near_id}/adjust",
        headers={**headers, "Idempotency-Key": f"ops07-count-{uuid.uuid4().hex}"},
        json={"quantity_delta": "2", "reason": "جرد: وُجد شريطان على الرف"},
    )
    assert counted.status_code == 200, counted.text
    assert await _cached(db_session, branch.id, ids["med_id"]) == Decimal(2)
    assert await inventory_service.drift_check(db_session, branch.id) == []

    # THE TRAIL: every one of those moves is a row with a type, a reason and the person.
    rows = (
        await db_session.execute(
            text(
                "SELECT movement_type, reason, created_by FROM stock_movements "
                "WHERE branch_id = :b AND batch_id IN (CAST(:n AS uuid), CAST(:f AS uuid)) "
                "ORDER BY created_at"
            ).bindparams(b=branch.id, n=near_id, f=far_id)
        )
    ).all()
    kinds = [r[0] for r in rows]
    for expected in ("purchase_in", "sale_out", "quarantine", "adjustment"):
        assert expected in kinds, f"no {expected} movement in the trail: {kinds}"
    adjustments = [r for r in rows if r[0] in ("quarantine", "adjustment", "write_off", "expired")]
    assert adjustments, f"no adjustment rows at all: {kinds}"
    for movement_type, reason, created_by in adjustments:
        assert reason and str(reason).strip(), f"a {movement_type} movement carries no reason"
        assert (
            created_by == seller_id
        ), f"a {movement_type} movement names {created_by}, not the person who made it"
