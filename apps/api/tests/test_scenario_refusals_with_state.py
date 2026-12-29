"""The five rows where the inventory's test proves the refusal and nothing else.

Ranked first by the rule set on 22 Dec: highest are the rows where the existing test
would pass on an empty result, a wrong row count or a swallowed exception, and money and
stock come before the rest. Each of these five asserts only that a call raised — the
existing tests are named in each docstring — so none of them would notice the state on
either side of the refusal being wrong, and none of them proves the refusal is about the
thing it names.

Every test here is therefore a CONTRAST: the refusal, then the same request with the one
condition changed, which must succeed. That is what makes the refusal attributable
instead of merely present.

  M4  a branch with no discount policy allows no manual discount   (money)
  M5  a discount larger than the sale total is refused              (money)
  M21 selling above recorded stock without the acknowledgement      (money and stock)
  S3  a quarantined batch never sells                               (stock)
  D3  a closed drawer does not take a sale                          (money)
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import CashSession, User
from pharmaos_api.services import config_service, inventory_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
from tests.drawer_support import open_drawer
from tests.scenario_support import make_med, new_branch, stock, user_with_role


async def _books(db_session: AsyncSession, branch_id: uuid.UUID) -> tuple[int, int]:
    invoices = (
        await db_session.execute(
            text("SELECT COUNT(*) FROM invoices WHERE branch_id = :b").bindparams(b=branch_id)
        )
    ).scalar_one()
    payments = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM payments p JOIN invoices i ON i.id = p.invoice_id"
                " WHERE i.branch_id = :b"
            ).bindparams(b=branch_id)
        )
    ).scalar_one()
    return invoices, payments


async def _shelf(db_session: AsyncSession, branch_id: uuid.UUID) -> str:
    return str(
        (
            await db_session.execute(
                text(
                    "SELECT COALESCE(SUM(quantity), 0) FROM medication_batches"
                    " WHERE branch_id = :b AND is_deleted = FALSE"
                ).bindparams(b=branch_id)
            )
        ).scalar_one()
    )


async def _ready(
    db_session: AsyncSession, *, tablets: int = 30, role: str = "cashier", drawer: bool = True
) -> dict[str, Any]:
    """A branch, a stocked product and a seller. Plain ids only: a refusal aborts the
    session, and an expired ORM instance cannot be read from inside the next call."""
    branch = await new_branch(db_session)
    ids = await make_med(db_session)
    await stock(db_session, branch.id, ids["med_id"], tablets)
    seller: User = await user_with_role(db_session, role, branch.id)
    if drawer:
        await open_drawer(db_session, seller, branch.id)
    return {"branch_id": branch.id, "ids": ids, "seller_id": seller.id}


async def _seller(db_session: AsyncSession, env: dict[str, Any]) -> User:
    return (await db_session.execute(select(User).where(User.id == env["seller_id"]))).scalar_one()


def _line(env: dict[str, Any], quantity: str = "1", **extra: Any) -> SaleLine:
    return SaleLine(
        medication_id=uuid.UUID(env["ids"]["med_id"]),
        packaging_id=uuid.UUID(env["ids"]["strip_id"]),
        quantity=Decimal(quantity),
        **extra,
    )


async def _sell(db_session: AsyncSession, env: dict[str, Any], **kwargs: Any):  # type: ignore[no-untyped-def]
    kwargs.setdefault("lines", [_line(env)])
    return await sales_service.create_sale(
        db_session,
        branch_id=env["branch_id"],
        cashier=await _seller(db_session, env),
        **kwargs,
    )


# --------------------------------------------------------------------------- M4


async def test_a_branch_with_no_discount_policy_refuses_a_discount_and_a_policy_admits_it(
    db_session: AsyncSession,
) -> None:
    """M4. The existing test (test_pos_discount_vat.py ::
    test_a_branch_without_a_discount_policy_allows_no_manual_discount) asserts the raise and
    stops. Fail-closed is only half the claim: the same discount must be admitted once a
    policy exists, or the refusal could be any bug at all."""
    env = await _ready(db_session, role="branch_manager")

    with pytest.raises(ApiError) as refused:
        await _sell(db_session, env, manual_discount=Decimal("5.00"))
    # E-POS-001 is the refusal for "this branch has no discount policy", which is a
    # different answer from "above the cap" (E-VAL-001, M5's case below).
    assert refused.value.code == "E-POS-001", refused.value.code
    await db_session.rollback()
    assert await _books(db_session, env["branch_id"]) == (0, 0)
    assert await _shelf(db_session, env["branch_id"]) == "30.000"

    # The one condition changed: a policy that allows 20%.
    await config_service.upsert_settings(
        db_session,
        actor=await _seller(db_session, env),
        branch_id=env["branch_id"],
        values={"pharmacy_name": "صيدلية السيناريو", "max_discount_percent": Decimal("20")},
    )
    await db_session.commit()

    invoice = await _sell(db_session, env, manual_discount=Decimal("5.00"))
    total = invoice.total
    await db_session.commit()
    assert total == Decimal("25.00"), "30.00 less the 5.00 the policy allows"
    assert await _books(db_session, env["branch_id"]) == (1, 1)


# --------------------------------------------------------------------------- M5


async def test_a_discount_above_the_sale_total_is_refused_and_one_equal_to_it_is_not(
    db_session: AsyncSession,
) -> None:
    """M5. The existing test asserts the raise for 200.00 against a 114.00 sale. It never
    tests the boundary, so a rule refusing any discount above a piastre would pass it, and
    neither side asserts what the refusal left behind."""
    env = await _ready(db_session, role="branch_manager")
    await config_service.upsert_settings(
        db_session,
        actor=await _seller(db_session, env),
        branch_id=env["branch_id"],
        values={"pharmacy_name": "صيدلية السيناريو", "max_discount_percent": Decimal("100")},
    )
    await db_session.commit()

    with pytest.raises(ApiError) as refused:
        await _sell(db_session, env, manual_discount=Decimal("30.01"))
    assert refused.value.code == ErrorCode.VALIDATION_FAILED, refused.value.code
    await db_session.rollback()
    assert await _books(db_session, env["branch_id"]) == (0, 0)
    assert await _shelf(db_session, env["branch_id"]) == "30.000"

    # Exactly the total is not "larger than the total": the sale is free, and it books.
    invoice = await _sell(db_session, env, manual_discount=Decimal("30.00"))
    total = invoice.total
    await db_session.commit()
    assert total == Decimal("0.00")
    assert await _books(db_session, env["branch_id"]) == (1, 1)


# -------------------------------------------------------------------------- M21


async def test_overselling_without_the_flag_is_refused_and_with_it_writes_the_variance(
    db_session: AsyncSession,
) -> None:
    """M21. The existing test asserts E-STK-001 and rolls back. Nothing says the shelf was
    untouched by the refusal, and nothing proves the flag is what changes the answer."""
    env = await _ready(db_session, tablets=10)  # one strip on the shelf

    with pytest.raises(ApiError) as refused:
        await _sell(db_session, env, lines=[_line(env, "3")])
    assert refused.value.code == ErrorCode.STOCK_INSUFFICIENT, refused.value.code
    await db_session.rollback()
    assert (
        await _shelf(db_session, env["branch_id"]) == "10.000"
    ), "the refused oversell moved the shelf"
    assert await _books(db_session, env["branch_id"]) == (0, 0)
    assert (
        await db_session.execute(
            text("SELECT COUNT(*) FROM oversell_variances WHERE branch_id = :b").bindparams(
                b=env["branch_id"]
            )
        )
    ).scalar_one() == 0

    acknowledged = await _sell(
        db_session,
        env,
        lines=[_line(env, "3", acknowledge_oversell=True, quantity_on_hand=Decimal("1"))],
    )
    total = acknowledged.total
    await db_session.commit()
    assert total == Decimal("90.00"), "three strips charged, one off the shelf"
    assert await _shelf(db_session, env["branch_id"]) == "0.000", "never below zero"
    assert (
        await db_session.execute(
            text("SELECT COUNT(*) FROM oversell_variances WHERE branch_id = :b").bindparams(
                b=env["branch_id"]
            )
        )
    ).scalar_one() == 1, "the acknowledged oversell did not record its variance"


# --------------------------------------------------------------------------- S3


async def test_a_quarantined_batch_does_not_sell_and_the_same_batch_sells_when_released(
    db_session: AsyncSession,
) -> None:
    """S3. The existing test asserts E-STK-002 and stops. The batch's own quantity through
    the refusal is unasserted, and nothing shows the status is what blocked the sale."""
    env = await _ready(db_session, tablets=10)
    batch_id = (
        await db_session.execute(
            text(
                "SELECT id FROM medication_batches WHERE branch_id = :b AND is_deleted = FALSE"
            ).bindparams(b=env["branch_id"])
        )
    ).scalar_one()
    batch = await inventory_service.get_batch(db_session, batch_id)
    await inventory_service.set_batch_status(
        db_session,
        actor=await _seller(db_session, env),
        batch=batch,
        status="quarantined",
        reason="سحب",
    )
    await db_session.commit()

    with pytest.raises(ApiError) as refused:
        await _sell(db_session, env)
    assert refused.value.code == ErrorCode.BATCH_EXPIRED, refused.value.code
    await db_session.rollback()
    assert (
        await _shelf(db_session, env["branch_id"]) == "10.000"
    ), "the quarantined stock moved on a refused sale"
    status = (
        await db_session.execute(
            text("SELECT status FROM medication_batches WHERE id = :i").bindparams(i=batch_id)
        )
    ).scalar_one()
    assert status == "quarantined", "the refusal changed the batch's status"
    assert await _books(db_session, env["branch_id"]) == (0, 0)

    # The one condition changed: the batch is released back to the shelf.
    batch = await inventory_service.get_batch(db_session, batch_id)
    await inventory_service.set_batch_status(
        db_session,
        actor=await _seller(db_session, env),
        batch=batch,
        status="active",
        reason="إفراج",
    )
    await db_session.commit()
    invoice = await _sell(db_session, env)
    total = invoice.total
    await db_session.commit()
    assert total == Decimal("30.00")
    assert await _shelf(db_session, env["branch_id"]) == "0.000"


# --------------------------------------------------------------------------- D3


async def test_a_closed_drawer_does_not_take_a_sale_and_the_next_drawer_does(
    db_session: AsyncSession,
) -> None:
    """D3. The existing test asserts the raise. It never checks that the closed drawer's
    frozen figures stayed frozen, and it cannot show the refusal was about the drawer's
    state rather than about the cashier having no drawer at all."""
    env = await _ready(db_session, tablets=10, drawer=False)

    closed = CashSession(
        branch_id=env["branch_id"],
        cashier_id=env["seller_id"],
        status="closed",
        opening_float=Decimal("100.00"),
        business_day=dt.date(2026, 12, 22),
        closed_at=dt.datetime(2026, 12, 22, 14, 0, tzinfo=dt.UTC),
        counted_cash=Decimal("100.00"),
        expected_cash=Decimal("100.00"),
        discrepancy=Decimal("0.00"),
    )
    db_session.add(closed)
    await db_session.commit()
    closed_id = closed.id

    with pytest.raises(ApiError) as refused:
        await _sell(db_session, env)
    assert refused.value.code == "E-CSH-005", refused.value.code
    await db_session.rollback()
    assert await _books(db_session, env["branch_id"]) == (0, 0)
    assert await _shelf(db_session, env["branch_id"]) == "10.000"

    frozen = (
        await db_session.execute(
            text(
                "SELECT expected_cash, counted_cash, discrepancy FROM cash_sessions WHERE id = :i"
            ).bindparams(i=closed_id)
        )
    ).one()
    assert [str(v) for v in frozen] == [
        "100.00",
        "100.00",
        "0.00",
    ], "the refused sale changed a closed drawer's frozen figures"

    # The one condition changed: an open drawer for the same cashier.
    await open_drawer(db_session, await _seller(db_session, env), env["branch_id"])
    invoice = await _sell(db_session, env)
    total = invoice.total
    await db_session.commit()
    assert total == Decimal("30.00")
    assert await _books(db_session, env["branch_id"]) == (1, 1)
