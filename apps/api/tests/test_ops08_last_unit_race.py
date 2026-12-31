"""OPS-08: the last unit, two cashiers, and exactly one of them sells it.

The roadmap's acceptance line (docs/ERP-MASTER-ROADMAP-v3-ar.md, V3-5 phase 1):

    لا يصبح الرصيد سالبًا ولا يخصم مرتين   the balance never goes negative and is never deducted
                                          twice
    كل عملية لها نتيجة واضحة               every operation has a clear result

tests/test_inventory_fixes_m1.py proves the row lock against an adjustment (a lost update), and
tests/test_sale_race_m12.py proves a sale racing a close. Neither is this case: ONE unit on the
shelf and TWO cashiers ringing it at the same instant, which is the only journey in phase 1 where
two people act at once.

Two real pooled connections, not one session pretending to be two - a single session would
serialise the requests and prove nothing. Each cashier has their own open drawer, because a sale
without one is refused before it reaches the stock (E-CSH-005).

What it does NOT prove: two different tills placed by address (the gateway's till placement is
test_cashier_m10.py's subject), a race against a stocktake or a branch transfer (OPS-07's
neighbours), and the client's own double-tap, which is the same row lock one layer up.
"""

import asyncio
import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharmaos_api.models import Branch, Invoice, Medication, MedicationPackaging, Role, User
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
    b = Branch(name=f"فرع OPS-08 {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _cashier(db_session: AsyncSession, branch_id: uuid.UUID, tag: str) -> User:
    role = (await db_session.execute(select(Role).where(Role.code == "cashier"))).scalar_one()
    user = User(
        username=f"ops08_{tag}_{uuid.uuid4().hex[:6]}",
        full_name=f"م {tag}",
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


async def _one_unit(db_session: AsyncSession, actor: User, branch_id: uuid.UUID) -> dict[str, str]:
    """ONE sellable strip of 30.00 and one unit of stock. The whole point is that there is one."""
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
        trade_name=f"OPS08 {uuid.uuid4().hex[:6]}", trade_name_ar=f"آخر وحدة {uuid.uuid4().hex[:6]}"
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
    await db_session.flush()
    await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch_id,
        medication_id=med.id,
        batch_number=f"O8-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal(1),
        purchase_price=Decimal("18.00"),
    )
    await db_session.commit()
    return {"med_id": str(med.id), "strip_id": str(strip.id)}


async def test_two_cashiers_race_for_the_last_unit(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    first = await _cashier(db_session, branch.id, "a")
    second = await _cashier(db_session, branch.id, "b")
    # The name is taken now, while the row is loaded: the race below commits and rolls
    # back on other sessions, and a later attribute read is not worth the risk.
    second_username = second.username
    ids = await _one_unit(db_session, first, branch.id)
    assert await _cached(db_session, branch.id, ids["med_id"]) == Decimal(
        1
    ), "the shelf must hold exactly one unit before the race"
    await open_drawer(db_session, first, branch.id)
    await open_drawer(db_session, second, branch.id)

    sessions = async_sessionmaker(bind=db_session.bind, expire_on_commit=False)
    s1, s2 = sessions(), sessions()

    async def sell(session: AsyncSession, cashier: User) -> object:
        try:
            invoice = await sales_service.create_sale(
                session,
                branch_id=branch.id,
                lines=[
                    SaleLine(
                        quantity=Decimal(1),
                        medication_id=uuid.UUID(ids["med_id"]),
                        packaging_id=uuid.UUID(ids["strip_id"]),
                    )
                ],
                cashier=cashier,
            )
            await session.commit()
            return ("sold", invoice.invoice_number)
        except Exception as exc:  # the refusal is the result for one of the two
            await session.rollback()
            return ("refused", getattr(exc, "code", type(exc).__name__))

    try:
        outcomes = await asyncio.gather(sell(s1, first), sell(s2, second))
    finally:
        await s1.close()
        await s2.close()

    sold = [o for o in outcomes if o[0] == "sold"]
    refused = [o for o in outcomes if o[0] == "refused"]
    assert len(sold) == 1, f"two cashiers both sold the last unit: {outcomes}"
    assert len(refused) == 1, f"nobody was refused: {outcomes}"
    assert (
        refused[0][1] == "E-STK-001"
    ), f"the loser was refused for the wrong reason: {refused[0][1]}"

    # THE BALANCE IS NOT NEGATIVE AND WAS NOT DEDUCTED TWICE.
    shelf = await _cached(db_session, branch.id, ids["med_id"])
    assert shelf == Decimal(0), f"the shelf reads {shelf} after one unit was sold once"
    batches = (
        await db_session.execute(
            text(
                "SELECT coalesce(sum(quantity), 0), coalesce(min(quantity), 0) "
                "FROM medication_batches "
                "WHERE branch_id = :b AND medication_id = CAST(:m AS uuid) AND NOT is_deleted"
            ).bindparams(b=branch.id, m=ids["med_id"])
        )
    ).one()
    assert Decimal(batches[0]) == Decimal(0), f"the batches hold {batches[0]} units"
    assert Decimal(batches[1]) >= Decimal(0), "a batch quantity went negative"
    assert await inventory_service.drift_check(db_session, branch.id) == []

    invoices = (
        await db_session.execute(
            select(func.count())
            .select_from(Invoice)
            .where(
                Invoice.branch_id == branch.id,
                func.date(Invoice.created_at) == pharmacy_today(),
            )
        )
    ).scalar_one()
    assert invoices == 1, f"{invoices} invoices exist for one unit sold once"

    # AND THE LOSER'S NEXT ATTEMPT IS REFUSED TOO, with the same clear reason: an empty
    # shelf stays empty. (Through HTTP, so the refusal is the one the till would see.)
    csrf = await _login(client, second_username)
    again = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": f"ops08-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": [
                {"medication_id": ids["med_id"], "packaging_id": ids["strip_id"], "quantity": "1"}
            ],
            "payment_method": "cash",
        },
    )
    assert again.status_code == 409, f"a sale of a unit that is gone was accepted: {again.text}"
    assert again.json()["error"]["code"] == "E-STK-001", again.text
    assert await _cached(db_session, branch.id, ids["med_id"]) == Decimal(0)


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
