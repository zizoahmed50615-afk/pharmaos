"""A price below the cost the stock carried: refused once, acknowledged, recorded.

The rule (20261222120000) exists because nothing compared a line's price with the cost the sale
itself freezes into `invoice_items.unit_cost`. A 10.00 sale of an item that cost 12.00 was accepted
at the counter and the loss surfaced - if at all - in a report read days later, by somebody who
could no longer remember the sale. The person holding the box is the only one who knows whether
that price is a deliberate loss leader or a stale label.

Four things are held here, and each is a different way for the feature to be wrong:

  * the sale is REFUSED when the price is below cost and the line is not acknowledged, and
    NOTHING of it is written (an invoice that exists after a refusal is money taken);
  * the acknowledged sale COMPLETES and the acknowledgement row carries the numbers, so the loss
    is a fact rather than a conversation;
  * the cost figure is NOT in the refusal for a cashier who may not see cost - only that the
    price is below it and which line it is - and IS there for a holder of `reports.financial`;
  * the owner's policy refuses the line outright, and an acknowledgement cannot clear it.

Everything runs against a real database: the comparison is arithmetic over a real sale's real
slices, and a stub would prove nothing about it.
"""

from __future__ import annotations

import pathlib
import sys
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import BelowCostAcknowledgement, Branch, MedicationBatch, User
from pharmaos_api.services import sales_service
from pharmaos_api.services.sales_service import SaleLine

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_skeleton_sale import _make_medication, branch, cashier  # noqa: E402

# The two fixtures are imported for pytest, which resolves them by name in this module; the tuple
# is what makes that explicit. Without it the import reads as unused (it binds names nothing here
# calls) and ruff then reports every `branch=` parameter below as a redefinition of it - a real
# signal about a confusing file, not noise, so it is answered by saying why the names are here
# rather than by silencing the rule.
SHARED_SALE_FIXTURES = (branch, cashier)

pytestmark = pytest.mark.asyncio

# The strip level `_make_medication` builds sells at 30.00 and its batches cost 2.00 a tablet, so
# one strip (10 tablets) costs 20.00. Pricing it at 15.00 makes every strip a 5.00 loss - the
# smallest possible change to a fixture that the rest of the suite already trusts.
_BELOW_COST_STRIP_PRICE = Decimal("15.00")


async def _cheap_medication(db_session: AsyncSession, branch: Branch) -> str:
    """A product whose shelf price sits below what its stock cost."""
    barcode, _uid = await _make_medication(db_session, branch, batches=[("B1", 300, 300)])
    await db_session.execute(
        text(
            "UPDATE medication_packaging SET selling_price = :p"
            " WHERE medication_id = (SELECT medication_id FROM medication_barcodes"
            " WHERE barcode = :b)"
        ).bindparams(p=_BELOW_COST_STRIP_PRICE, b=barcode)
    )
    await db_session.commit()
    return barcode


async def _drawer_for(db_session: AsyncSession, actor: User, branch_id: uuid.UUID) -> None:
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, actor, branch_id)


async def _cashier_without_financial(db_session: AsyncSession) -> User:
    """A user whose role is `cashier`, which does not hold `reports.financial`.

    The suite's own `cashier` fixture is the seeded super_admin, who holds it - so a test that
    only ever used that user could not tell a working redaction from a missing one.
    """
    from pharmaos_api.models import Role
    from pharmaos_api.security.passwords import hash_password

    role = (await db_session.execute(select(Role).where(Role.code == "cashier"))).scalar_one()
    user = User(
        username=f"till_{uuid.uuid4().hex[:10]}",
        full_name="كاشير الاختبار",
        password_hash=hash_password("T1ll@Pass!"),
        role_id=role.id,
    )
    db_session.add(user)
    await db_session.commit()
    return user


async def _count_invoices(branch_id: uuid.UUID) -> int:
    """How many invoices this branch has, read on its OWN session.

    Its own session on purpose: this is the check that a refusal persisted nothing, so it has to
    see only what was committed - the test's session still holds the refused attempt's pending
    rows, and counting there would answer a different question.
    """
    from pharmaos_api.db import get_session_factory

    async with get_session_factory()() as fresh:
        return (
            await fresh.execute(
                text("SELECT count(*) FROM invoices WHERE branch_id = :b").bindparams(b=branch_id)
            )
        ).scalar_one()


async def test_a_below_cost_sale_is_refused_until_the_line_is_acknowledged(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The first attempt is refused and leaves NOTHING behind.

    A refusal that still wrote the invoice, the stock movement or the drawer entry would be worse
    than no rule: the money is taken and the customer has the medicine while the till shows an
    error.
    """
    branch_id = branch.id
    barcode = await _cheap_medication(db_session, branch)
    await _drawer_for(db_session, cashier, branch_id)
    before = await _count_invoices(branch_id)

    with pytest.raises(ApiError) as raised:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(barcode=barcode, quantity=Decimal(1))],
            cashier=cashier,
        )

    assert raised.value.code == ErrorCode.SALE_BELOW_COST_ACK_REQUIRED
    details = raised.value.details
    assert isinstance(details, list) and len(details) == 1
    assert details[0]["acknowledged"] == "false"
    assert details[0]["price"] == "15.00"
    await db_session.rollback()
    assert await _count_invoices(branch_id) == before


async def test_the_acknowledged_sale_completes_and_records_the_loss(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """One strip at 15.00 against 20.00 of cost: the sale stands and the 5.00 is on the record."""
    barcode = await _cheap_medication(db_session, branch)
    await _drawer_for(db_session, cashier, branch.id)

    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(barcode=barcode, quantity=Decimal(1), acknowledge_below_cost=True)],
        cashier=cashier,
    )
    await db_session.commit()

    assert invoice.total == _BELOW_COST_STRIP_PRICE
    rows = (
        (
            await db_session.execute(
                select(BelowCostAcknowledgement).where(
                    BelowCostAcknowledgement.invoice_id == invoice.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    row = rows[0]
    assert row.quantity_smallest == Decimal("10.000")
    assert row.unit_cost == Decimal("2.0000")
    assert row.cost_amount == Decimal("20.00")
    assert row.revenue_amount == Decimal("15.00")
    assert row.loss_amount == Decimal("5.00")
    assert row.acknowledged_by == cashier.id
    assert row.branch_id == branch.id


async def test_a_cashier_who_may_not_see_cost_is_told_the_line_is_below_it_without_the_figure(
    db_session: AsyncSession, branch: Branch
) -> None:
    """The warning names the line and the price; the cost is not disclosed to a till role.

    `reports.financial` is the one rule that decides who may see cost, and a warning that put the
    landed cost of every product on every cashier's screen would be a disclosure wearing the
    clothes of a warning.
    """
    till = await _cashier_without_financial(db_session)
    barcode = await _cheap_medication(db_session, branch)
    await _drawer_for(db_session, till, branch.id)

    with pytest.raises(ApiError) as raised:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(barcode=barcode, quantity=Decimal(1))],
            cashier=till,
        )

    assert raised.value.code == ErrorCode.SALE_BELOW_COST_ACK_REQUIRED
    entry = raised.value.details[0]
    assert entry["price"] == "15.00"
    assert entry["trade_name"]
    assert entry["medication_id"]
    for hidden in ("unit_cost", "cost", "loss"):
        assert hidden not in entry, f"{hidden} reached a caller without reports.financial"
    await db_session.rollback()


async def test_a_holder_of_reports_financial_is_shown_the_cost(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The same refusal, for the account that is allowed to see money: the figures are there."""
    barcode = await _cheap_medication(db_session, branch)
    await _drawer_for(db_session, cashier, branch.id)

    with pytest.raises(ApiError) as raised:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(barcode=barcode, quantity=Decimal(1))],
            cashier=cashier,
        )

    entry = raised.value.details[0]
    assert entry["unit_cost"] == "2.0000"
    assert entry["cost"] == "20.00"
    assert entry["loss"] == "5.00"
    await db_session.rollback()


async def test_the_owner_policy_refuses_the_line_and_an_acknowledgement_cannot_clear_it(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """`refuse_sales_below_cost` is a refusal, not a stronger warning."""
    branch_id = branch.id
    await db_session.execute(
        text(
            "INSERT INTO settings (branch_id, pharmacy_name, refuse_sales_below_cost)"
            " VALUES (:b, 'صيدلية الاختبار', TRUE)"
            " ON CONFLICT (branch_id) DO UPDATE SET refuse_sales_below_cost = TRUE"
        ).bindparams(b=branch_id)
    )
    await db_session.commit()
    barcode = await _cheap_medication(db_session, branch)
    await _drawer_for(db_session, cashier, branch_id)
    before = await _count_invoices(branch_id)

    with pytest.raises(ApiError) as raised:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(barcode=barcode, quantity=Decimal(1), acknowledge_below_cost=True)],
            cashier=cashier,
        )

    assert raised.value.code == ErrorCode.SALE_BELOW_COST_REFUSED
    await db_session.rollback()
    assert await _count_invoices(branch_id) == before


async def test_a_sale_at_or_above_cost_is_untouched(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The rule fires on the thing and only the thing: an ordinary sale records no loss."""
    barcode, _uid = await _make_medication(db_session, branch, batches=[("B1", 300, 300)])
    await _drawer_for(db_session, cashier, branch.id)

    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(barcode=barcode, quantity=Decimal(1))],
        cashier=cashier,
    )
    await db_session.commit()

    rows = (
        (
            await db_session.execute(
                select(BelowCostAcknowledgement).where(
                    BelowCostAcknowledgement.invoice_id == invoice.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert rows == []
    assert invoice.total == Decimal("30.00")


async def test_the_stock_still_moves_on_an_acknowledged_below_cost_sale(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """Acknowledging a loss is not a reason to stop deducting the stock that left the shelf."""
    barcode = await _cheap_medication(db_session, branch)
    await _drawer_for(db_session, cashier, branch.id)

    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(barcode=barcode, quantity=Decimal(1), acknowledge_below_cost=True)],
        cashier=cashier,
    )
    await db_session.commit()

    batch = (
        (
            await db_session.execute(
                select(MedicationBatch).where(MedicationBatch.branch_id == branch.id)
            )
        )
        .scalars()
        .first()
    )
    assert batch is not None
    assert batch.quantity == Decimal("290.000")
    assert invoice.status == "completed"
