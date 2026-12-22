"""C7 — two cashiers selling the last unit of one item.

The batch rows are locked FOR UPDATE in the sale path, and that lock is proven next
door against an adjust. Nothing raced two SALES for the last unit, which is the shape
that produces stock below zero and a drawer nobody can explain.

WHAT THIS TEST DOES NOT PROVE, recorded here because the name invites the wrong reading:
removing `.with_for_update()` from the batch select leaves this test GREEN. The second
sale reaches its batch read after the first has committed, sees no stock and is refused
by the sufficiency check, so one invoice and a shelf of zero hold either way. What stops
the second sale here is the read-then-refuse path, not the row lock. The lock is real
(the neighbouring adjust test pins it); this scenario does not isolate it. Pinning the
lock itself needs the second backend's wait observed in pg_locks, which fought the
session pool when tried on 22 Dec and was reverted rather than shipped flaky.

Two real pooled connections, one strip on the shelf (10 tablets, one sale's worth).
The first sale takes the row lock; the second must WAIT on it and then be refused for
stock it no longer has. Exactly one invoice exists afterwards and the shelf is at
zero, never below it.
"""

import asyncio
import uuid
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import User
from pharmaos_api.services import inventory_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
from tests.drawer_support import open_drawer
from tests.scenario_support import make_med, new_branch, stock, user_with_role


async def _shelf(db_session: AsyncSession, branch_id: uuid.UUID, med_id: str) -> str:
    on_hand = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(quantity), 0) FROM medication_batches"
                " WHERE branch_id = :b AND is_deleted = FALSE"
            ).bindparams(b=branch_id)
        )
    ).scalar_one()
    return str(on_hand)


async def test_two_cashiers_selling_the_last_unit(
    db_session: AsyncSession, client
) -> None:
    from sqlalchemy.ext.asyncio import AsyncSession as SessionAlias

    from pharmaos_api.db import get_engine

    branch = await new_branch(db_session)
    ids = await make_med(db_session)
    await stock(db_session, branch.id, ids["med_id"], 10)  # exactly one strip
    cashier_id = (await user_with_role(db_session, "cashier", branch.id)).id
    # Re-read on this session: the sale runs on OTHER connections, and an instance the
    # commit expired would lazy-load its role from inside the wrong session.
    cashier: User = (
        await db_session.execute(select(User).where(User.id == cashier_id))
    ).scalar_one()
    await open_drawer(db_session, cashier, branch.id)

    first = SessionAlias(get_engine())
    second = SessionAlias(get_engine())
    try:
        # Cashier one rings the last strip and holds the batch row until their request ends.
        task_one = asyncio.create_task(
            sales_service.create_sale(
                first,
                branch_id=branch.id,
                lines=[SaleLine(barcode=ids["barcode"], quantity=Decimal(1))],
                cashier=cashier,
            )
        )
        invoice_one = await asyncio.wait_for(task_one, timeout=10)
        # Read before the commit below expires the instance: after it, this attribute is a
        # lazy load on a session the test no longer owns.
        total_one = invoice_one.total

        # Cashier two rings the same strip on another till while the first still holds the row.
        task_two = asyncio.create_task(
            sales_service.create_sale(
                second,
                branch_id=branch.id,
                lines=[SaleLine(barcode=ids["barcode"], quantity=Decimal(1))],
                cashier=cashier,
            )
        )
        await asyncio.sleep(0.5)
        assert not task_two.done(), (
            "the second sale was not held behind the first one's batch row lock"
        )

        await first.commit()  # the first request ends; the lock is released

        with_exc: BaseException | None = None
        try:
            await asyncio.wait_for(task_two, timeout=10)
        except ApiError as exc:
            with_exc = exc
        assert with_exc is not None, (
            "the second sale sold the last unit a second time instead of being refused"
        )
        assert with_exc.code == "E-STK-001", with_exc
        assert total_one == Decimal("30.00")
    finally:
        await first.close()
        await second.close()

    invoices = (
        await db_session.execute(
            text("SELECT COUNT(*) FROM invoices WHERE branch_id = :b").bindparams(b=branch.id)
        )
    ).scalar_one()
    assert invoices == 1, f"{invoices} invoices for one strip on the shelf"

    on_hand = await _shelf(db_session, branch.id, ids["med_id"])
    assert on_hand == "0.000", f"the shelf holds {on_hand} after selling its last unit"

    cached = await inventory_service.get_cached_quantity(
        db_session, branch_id=branch.id, medication_id=uuid.UUID(ids["med_id"])
    )
    assert cached is not None and Decimal(cached) == Decimal("0"), (
        f"the branch cache says {cached} while the shelf is at zero"
    )
    assert await inventory_service.drift_check(db_session, branch.id) == []
