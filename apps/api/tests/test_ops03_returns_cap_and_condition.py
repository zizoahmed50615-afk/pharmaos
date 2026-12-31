"""OPS-03: a partial return, a full return and the condition that decides the shelf.

The roadmap's acceptance line (docs/ERP-MASTER-ROADMAP-v3-ar.md, V3-5 phase 1):

    لا إرجاع أكثر من صافي المباع        no return beyond what was sold net
    كل أثر مرتبط بالأصل                  every effect tied to the original
    طرق الاسترداد صحيحة                  refund methods correct
    المخزون المرتجع غير الصالح لا يعود للبيع  returned stock that is not fit for
                                              sale does not go back on the shelf

tests/test_returns_m7.py and tests/test_exchange_w2.py prove each of those on their own; the
exchange journey has its own file and is not repeated here. This file walks one invoice through
a partial return, a refused over-return, and then a full return of the rest, reading the shelf
after every step - because "the cap" is a claim about the third request, not the first, and "not
back on the shelf" is a claim about a quantity that must NOT move.

What it does NOT prove: the exchange (test_exchange_w2.py owns it), a card or store-credit refund
(test_cashier_m10.py owns the per-method drawer cases), the mixed-invoice refund split
(test_split_payments_w2.py owns it), and the pharmacist's inspection that releases a held unit.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, MedicationPackaging, User
from pharmaos_api.services import cashier_service, inventory_service
from pharmaos_api.timeutil import pharmacy_today
from tests.test_pos_api import _login, _seed_role_user

SOLD = 5
PRICE = Decimal("30.00")


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع OPS-03 {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _item(db_session: AsyncSession) -> dict[str, str]:
    """One sellable strip of 30.00, one unit per pack, so a quantity is a strip."""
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
        trade_name=f"OPS03 {uuid.uuid4().hex[:6]}",
        trade_name_ar=f"صنف المرتجع {uuid.uuid4().hex[:6]}",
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


async def _held(db_session: AsyncSession, branch_id: uuid.UUID, med_id: str) -> Decimal:
    return Decimal(
        (
            await db_session.execute(
                text(
                    "SELECT coalesce(sum(held_quantity), 0) FROM medication_batches "
                    "WHERE branch_id = :b AND medication_id = CAST(:m AS uuid)"
                ).bindparams(b=branch_id, m=med_id)
            )
        ).scalar_one()
    )


async def _returnable(client: httpx.AsyncClient, invoice_id: str) -> tuple[Decimal, str]:
    view = await client.get(f"/api/v1/invoices/{invoice_id}/returnable")
    assert view.status_code == 200, view.text
    line = view.json()["data"]["lines"][0]
    return Decimal(line["returnable_qty"]), line["invoice_item_id"]


async def test_a_partial_return_a_full_return_and_the_cap_between_them(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    # The pharmacist sells and refunds: sales.return is theirs, not the cashier's.
    username = await _seed_role_user(db_session, "pharmacist", branch.id)
    csrf = await _login(client, username)
    headers = {"X-CSRF-Token": csrf}
    seller = (await db_session.execute(select(User).where(User.username == username))).scalar_one()

    ids = await _item(db_session)
    await inventory_service.receive_stock(
        db_session,
        actor=seller,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=f"O3-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal(20),
        purchase_price=Decimal("18.00"),
    )
    drawer = await cashier_service.open_session(
        db_session, actor=seller, branch_id=branch.id, opening_float=Decimal("200.00")
    )
    await db_session.commit()

    sale = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"ops03-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": [
                {
                    "medication_id": ids["med_id"],
                    "packaging_id": ids["strip_id"],
                    "quantity": str(SOLD),
                }
            ],
            "payment_method": "cash",
        },
    )
    assert sale.status_code == 200, sale.text
    sold = sale.json()["data"]
    invoice_id = sold["invoice_id"]
    assert Decimal(sold["total"]) == PRICE * SOLD, f"the sale totalled {sold['total']}"
    assert await _cached(db_session, branch.id, ids["med_id"]) == Decimal(20 - SOLD)

    # ONE DAMAGED UNIT AND ONE SOUND UNIT COME BACK. Only the sound one may be sold again.
    sellable_before = await _cached(db_session, branch.id, ids["med_id"])
    returnable, item_id = await _returnable(client, invoice_id)
    assert returnable == Decimal(
        SOLD
    ), f"the invoice offers {returnable} returnable against {SOLD} sold"

    partial = await client.post(
        "/api/v1/returns",
        headers={**headers, "Idempotency-Key": f"ops03-ret-{uuid.uuid4().hex}"},
        json={
            "original_invoice_id": invoice_id,
            "lines": [
                {"invoice_item_id": item_id, "quantity": "1", "condition": "damaged"},
                {"invoice_item_id": item_id, "quantity": "1", "condition": "sound"},
            ],
            "reason": "OPS-03: مرتجع جزئي",
            "refund_method": "cash",
        },
    )
    assert partial.status_code == 200, partial.text
    first = partial.json()["data"]
    assert Decimal(first["total"]) == PRICE * 2, f"the partial refund came to {first['total']}"
    assert (
        first["original_invoice_id"] == invoice_id
    ), f"the return points at {first['original_invoice_id']}, not the invoice it refunds"

    # The sound unit is back on the shelf; the damaged one is held and is NOT sellable.
    assert (
        await _cached(db_session, branch.id, ids["med_id"]) == sellable_before + 1
    ), "the shelf did not take back exactly the sound unit"
    assert await _held(db_session, branch.id, ids["med_id"]) == Decimal(
        1
    ), "the damaged unit is not held where the pharmacist can inspect it"
    assert await inventory_service.drift_check(db_session, branch.id) == []

    returnable, _ = await _returnable(client, invoice_id)
    assert returnable == Decimal(SOLD - 2), f"the invoice offers {returnable} after two returned"

    # THE CAP: three units are left, four are asked for.
    shelf_before = await _cached(db_session, branch.id, ids["med_id"])
    over = await client.post(
        "/api/v1/returns",
        headers={**headers, "Idempotency-Key": f"ops03-over-{uuid.uuid4().hex}"},
        json={
            "original_invoice_id": invoice_id,
            "lines": [{"invoice_item_id": item_id, "quantity": "4", "condition": "sound"}],
            "reason": "OPS-03: أكثر من الصافي",
            "refund_method": "cash",
        },
    )
    assert over.status_code >= 400, f"a return of 4 against 3 net sold was accepted: {over.text}"
    assert (
        await _cached(db_session, branch.id, ids["med_id"]) == shelf_before
    ), "the refused over-return moved the shelf"

    # THE FULL RETURN OF THE REST, and then the invoice is exhausted.
    rest = await client.post(
        "/api/v1/returns",
        headers={**headers, "Idempotency-Key": f"ops03-rest-{uuid.uuid4().hex}"},
        json={
            "original_invoice_id": invoice_id,
            "lines": [{"invoice_item_id": item_id, "quantity": "3", "condition": "sound"}],
            "reason": "OPS-03: مرتجع كامل",
            "refund_method": "cash",
        },
    )
    assert rest.status_code == 200, rest.text
    second = rest.json()["data"]
    assert Decimal(second["total"]) == PRICE * 3, f"the rest refunded {second['total']}"
    assert Decimal(first["total"]) + Decimal(second["total"]) == Decimal(
        sold["total"]
    ), "the two refunds do not add up to the invoice"

    returnable, _ = await _returnable(client, invoice_id)
    assert returnable == Decimal(0), f"the invoice still offers {returnable} after a full return"

    nothing_left = await client.post(
        "/api/v1/returns",
        headers={**headers, "Idempotency-Key": f"ops03-none-{uuid.uuid4().hex}"},
        json={
            "original_invoice_id": invoice_id,
            "lines": [{"invoice_item_id": item_id, "quantity": "1", "condition": "sound"}],
            "reason": "OPS-03: لا شيء متبقٍ",
            "refund_method": "cash",
        },
    )
    assert (
        nothing_left.status_code >= 400
    ), f"a return was accepted against a fully returned invoice: {nothing_left.text}"

    # The shelf ends where it started minus the one damaged unit: 20 - 5 + 1 + 3 = 19
    # sellable, 1 held, and the batch rows agree with the cache.
    assert await _cached(db_session, branch.id, ids["med_id"]) == Decimal(19)
    assert await _held(db_session, branch.id, ids["med_id"]) == Decimal(1)
    assert await inventory_service.drift_check(db_session, branch.id) == []

    # The money went back out of the drawer the sale went into: 200 float + 150 taken
    # - 150 refunded = 200.
    summary = await cashier_service.session_summary(db_session, drawer)
    assert (
        summary["expected_cash"] == "200.00"
    ), f"the drawer ended at {summary['expected_cash']} after refunds of {sold['total']}"
