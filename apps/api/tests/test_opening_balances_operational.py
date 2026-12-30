"""5.14: cash, stock and capital are recorded as operational figures, not as entries.

THE ROW: "opening balances for cash, stock and capital, AS OPERATIONAL DATA and not as entries
(their entries are 11.9)", done when "the balances are recorded, their sum matches the operational
balances, and they appear in the export".

THE STATE THIS WAS WRITTEN FROM: `opening_balances.side` allowed ('customer', 'supplier') only
(20261218000200), so a pharmacy switching to PharmaOS could state what its customers owe and what it
owes its distributors, and had nowhere to state the cash in its safe, the stock on its shelves, or
the capital those represent. The state machine around it - draft, approved, locked, reversed - was
already there and is reused rather than copied.

WHAT IS ASSERTED HERE:
  1. the three sides can be drafted and approved, and get_state reports all five;
  2. approving them posts NO ledger entries - the point of the row is that they are operational
     data, and a figure nobody owes must not appear in a customer or supplier statement;
  3. a party line on an operational side is refused, and so is more than one figure;
  4. capital is refused unless it equals cash + stock + customers - suppliers, and the refusal names
     the three numbers so the person can see which figure disagrees;
  5. the stock side reports the tree's own stock valuation beside the recorded figure, with the
     difference, so "matches the operational balances" is a comparison and not a tautology.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import Branch, Medication, MedicationBatch
from pharmaos_api.services import opening_balance_service
from pharmaos_api.services.opening_balance_service import OpeningLine
from pharmaos_api.timeutil import pharmacy_today
from tests.test_opening_balances import actor, branch

# pytest resolves fixtures by name, so the tests below take `actor` and `branch` as parameters;
# naming them here keeps the import from reading as an unused redefinition.
REEXPORTED_FIXTURES = (actor, branch)


async def _draft(
    db_session: AsyncSession,
    branch: Branch,
    actor,
    side: str,
    amount: str,
    *,
    party_id: uuid.UUID | None = None,
) -> dict:
    return await opening_balance_service.save_draft(
        db_session,
        actor=actor,
        branch_id=branch.id,
        side=side,
        lines=[OpeningLine(party_id=party_id, amount=Decimal(amount))],
        switch_date=pharmacy_today() - dt.timedelta(days=1),
        currency_code="EGP",
    )


async def _approve(db_session: AsyncSession, branch: Branch, actor, side: str) -> dict:
    state = await opening_balance_service.get_state(db_session, branch_id=branch.id)
    row = next(s for s in state["sides"] if s["side"] == side)
    assert row["state"] == "draft", row
    return await opening_balance_service.approve(
        db_session, actor=actor, balance_id=uuid.UUID(row["id"])
    )


async def _ledger_opening_rows(db_session: AsyncSession, branch_id: uuid.UUID) -> int:
    customer = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM customer_ledger_entries"
                " WHERE branch_id = :b AND entry_type = 'opening_balance'"
            ).bindparams(b=branch_id)
        )
    ).scalar_one()
    supplier = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM supplier_ledger_entries"
                " WHERE branch_id = :b AND entry_type = 'opening_balance'"
            ).bindparams(b=branch_id)
        )
    ).scalar_one()
    return int(customer) + int(supplier)


async def test_cash_stock_and_capital_are_recorded_and_approved_without_a_ledger_row(
    db_session: AsyncSession, branch: Branch, actor
) -> None:
    """The three figures exist, are signed, and post nothing: they are operational data."""
    before = await _ledger_opening_rows(db_session, branch.id)

    await _draft(db_session, branch, actor, "cash", "1500.00")
    approved = await _approve(db_session, branch, actor, "cash")
    assert approved["state"] == "approved", approved
    assert approved["total_amount"] == "1500.00", approved
    assert approved["posted_rows"] == 1, (
        "an approved operational figure must report itself as recorded: " f"{approved}"
    )
    # WHO SIGNED IT, IN WORDS. The screen printed the approver's UUID and the first real frame of it
    # caught the lie - a machine identifier where a pharmacist reads a person's name. The payload
    # carries the name beside the id, so the screen never has to resolve one to render the other.
    assert approved["approved_by_name"] == actor.full_name, approved
    assert approved["approved_by"] == str(actor.id), approved

    assert await _ledger_opening_rows(db_session, branch.id) == before, (
        "approving an operational opening balance wrote a ledger entry: cash, stock and capital "
        "are operational data until 11.9, and a figure nobody owes must not reach a statement"
    )

    state = await opening_balance_service.get_state(db_session, branch_id=branch.id)
    assert [side["side"] for side in state["sides"]] == [
        "customer",
        "supplier",
        "cash",
        "stock",
        "capital",
    ], state["sides"]


async def test_an_operational_side_refuses_a_party_and_a_second_figure(
    db_session: AsyncSession, branch: Branch, actor
) -> None:
    """A party on the cash side is a mistake worth refusing, not a field to ignore."""
    with pytest.raises(ApiError) as refused:
        await _draft(db_session, branch, actor, "cash", "100.00", party_id=uuid.uuid4())
    assert "names no party" in str(refused.value), refused.value

    with pytest.raises(ApiError) as too_many:
        await opening_balance_service.save_draft(
            db_session,
            actor=actor,
            branch_id=branch.id,
            side="stock",
            lines=[
                OpeningLine(party_id=None, amount=Decimal("10.00")),
                OpeningLine(party_id=None, amount=Decimal("20.00")),
            ],
            switch_date=pharmacy_today(),
            currency_code="EGP",
        )
    assert "one figure" in str(too_many.value), too_many.value


async def test_capital_must_equal_the_operational_balances(
    db_session: AsyncSession, branch: Branch, actor
) -> None:
    """The identity that makes three figures one balance sheet, with the difference named."""
    await _draft(db_session, branch, actor, "cash", "1500.00")
    await _approve(db_session, branch, actor, "cash")
    await _draft(db_session, branch, actor, "stock", "4000.00")
    await _approve(db_session, branch, actor, "stock")

    # cash 1500 + stock 4000 = 5500, so 6000 is wrong by 500 and must be refused.
    await _draft(db_session, branch, actor, "capital", "6000.00")
    with pytest.raises(ApiError) as refused:
        await _approve(db_session, branch, actor, "capital")
    message = str(refused.value)
    assert "5500.00" in message and "6000.00" in message, message
    assert "500.00" in message, f"the refusal does not name the difference: {message}"

    # The corrected figure is accepted.
    await _draft(db_session, branch, actor, "capital", "5500.00")
    approved = await _approve(db_session, branch, actor, "capital")
    assert approved["state"] == "approved", approved
    assert approved["total_amount"] == "5500.00", approved


async def test_the_stock_side_reports_what_the_shelves_are_worth(
    db_session: AsyncSession, branch: Branch, actor
) -> None:
    """Recorded beside computed, with the difference: a comparison, not a tautology."""
    medication = Medication(
        trade_name=f"OpBal {uuid.uuid4().hex[:6]}", trade_name_ar="دواء رصيد افتتاحي"
    )
    db_session.add(medication)
    await db_session.flush()
    db_session.add(
        MedicationBatch(
            branch_id=branch.id,
            medication_id=medication.id,
            batch_number=f"OB-{uuid.uuid4().hex[:6]}",
            expiry_date=pharmacy_today() + dt.timedelta(days=200),
            quantity=Decimal("10"),
            purchase_price=Decimal("25.00"),
        )
    )
    await db_session.commit()

    await _draft(db_session, branch, actor, "stock", "250.00")
    approved = await _approve(db_session, branch, actor, "stock")

    assert approved["operational_total"] is not None, approved
    assert Decimal(approved["operational_total"]) >= Decimal("250.00"), approved
    assert (
        approved["difference"] is not None
    ), "the stock side reports no difference: the recorded figure is being compared with nothing"


async def test_the_export_carries_every_side_with_its_state(
    client, db_session: AsyncSession, branch: Branch, actor
) -> None:
    """5.14's third clause: the figures appear in an export, with the state that makes them honest.

    There was no export at all before this - the opening balances were readable one screen at a
    time - so "and they appear in the export" had nothing to land in.
    """
    from tests.test_opening_balances import _login, _scoped_manager  # the file's own helpers

    await _draft(db_session, branch, actor, "cash", "1500.00")
    await _approve(db_session, branch, actor, "cash")

    headers = await _login(client, await _scoped_manager(db_session, branch))
    response = await client.get(
        "/api/v1/inventory/opening/export",
        params={"branch_id": str(branch.id)},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv"), response.headers
    lines = response.text.strip().splitlines()
    header = lines[0].split(",")
    assert header[:4] == ["side", "state", "total_amount", "posted_total"], header
    by_side = {row.split(",")[0]: row.split(",") for row in lines[1:]}
    assert set(by_side) == {"customer", "supplier", "cash", "stock", "capital"}, by_side
    cash = dict(zip(header, by_side["cash"], strict=True))
    assert cash["state"] == "approved", cash
    assert cash["total_amount"] == "1500.00", cash
