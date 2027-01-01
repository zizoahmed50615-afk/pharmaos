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
from pharmaos_api.models import Branch, Medication, MedicationBatch, StockMovement
from pharmaos_api.services import opening_balance_service
from pharmaos_api.services.opening_balance_service import OpeningLine
from pharmaos_api.timeutil import pharmacy_today
from tests.test_opening_balances import _customer, _supplier, actor, branch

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


async def _shelf_worth(db_session: AsyncSession, branch: Branch, total: str) -> None:
    """A shelf whose cost is exactly `total`, so a stock figure has something to agree with.

    Since the stock identity landed, a stock draft that the shelves do not support is refused at
    approval - so every test that approves one needs a shelf behind it. 100 units at total/100.
    """
    medication = Medication(trade_name=f"رف {uuid.uuid4().hex[:6]}", trade_name_ar="رف اختبار")
    db_session.add(medication)
    await db_session.flush()
    db_session.add(
        MedicationBatch(
            branch_id=branch.id,
            medication_id=medication.id,
            batch_number=f"SH-{uuid.uuid4().hex[:6]}",
            expiry_date=pharmacy_today() + dt.timedelta(days=365),
            quantity=Decimal("100"),
            purchase_price=Decimal(total) / Decimal("100"),
        )
    )
    await db_session.commit()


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
    # The shelf behind the stock figure: 4,000.00 at cost, so the identity has a real number to
    # balance on rather than one that was typed.
    await _shelf_worth(db_session, branch, "4000.00")
    await _draft(db_session, branch, actor, "stock", "4000.00")
    await _approve(db_session, branch, actor, "stock")
    # ALL FOUR TERMS, because capital is refused until every one of them is signed: cash 1500 +
    # stock 4000 + customers 500 - suppliers 200 = 5800.
    customer_id = await _customer(db_session)
    supplier_id = await _supplier(db_session)
    await _draft(db_session, branch, actor, "customer", "500.00", party_id=customer_id)
    await _approve(db_session, branch, actor, "customer")
    await _draft(db_session, branch, actor, "supplier", "200.00", party_id=supplier_id)
    await _approve(db_session, branch, actor, "supplier")

    # 5800 is the identity, so 6300 is wrong by 500 and must be refused.
    await _draft(db_session, branch, actor, "capital", "6300.00")
    with pytest.raises(ApiError) as refused:
        await _approve(db_session, branch, actor, "capital")
    message = str(refused.value)
    assert "5800.00" in message and "6300.00" in message, message
    assert "500.00" in message, f"the refusal does not name the difference: {message}"
    # AND THE VALUES CROSS THE WIRE: the Arabic screen cannot read an English sentence, so the
    # client renders errors.E-VAL-001-opening-capital from these fields. A refusal that named the
    # numbers only in English reached a pharmacist as «بيانات غير صالحة» (990c966, 31 Dec 2026).
    assert refused.value.details == {
        "reason": "opening_capital_mismatch",
        "expected": "5800.00",
        "recorded": "6300.00",
        "difference": "500.00",
    }, refused.value.details

    # The corrected figure is accepted.
    await _draft(db_session, branch, actor, "capital", "5800.00")
    approved = await _approve(db_session, branch, actor, "capital")
    assert approved["state"] == "approved", approved
    assert approved["total_amount"] == "5800.00", approved


async def test_capital_is_refused_while_a_term_is_unsigned(
    db_session: AsyncSession, branch: Branch, actor
) -> None:
    """AN ABSENT SIDE IS NOT A ZERO. The identity sums approved rows, so a side with no row
    contributes nothing and the sum agrees with a balance sheet that is missing a term. Measured on
    the real cluster on 30 Dec 2026: with cash and stock signed and the party sides absent, capital
    was approved at 161,150.00 - the same figure that is wrong the moment a customer owes anything.
    The refusal names the sides that are not signed, and it comes from the service because the
    cutover import and every screen call the same door.
    """
    await _shelf_worth(db_session, branch, "4000.00")
    await _draft(db_session, branch, actor, "cash", "1500.00")
    await _approve(db_session, branch, actor, "cash")
    await _draft(db_session, branch, actor, "stock", "4000.00")
    await _approve(db_session, branch, actor, "stock")

    await _draft(db_session, branch, actor, "capital", "5500.00")
    with pytest.raises(ApiError) as refused:
        await _approve(db_session, branch, actor, "capital")
    message = str(refused.value)
    assert "customer" in message and "supplier" in message, message
    assert "cash" not in message.split("not approved:")[1], (
        "the refusal names a side that IS approved: " f"{message}"
    )
    assert refused.value.details == {
        "reason": "opening_capital_unapproved_sides",
        "sides": ["customer", "supplier"],
    }, refused.value.details
    # The draft is still there to be corrected rather than silently dropped.
    state = await opening_balance_service.get_state(db_session, branch_id=branch.id)
    capital = next(s for s in state["sides"] if s["side"] == "capital")
    assert capital["state"] == "draft", capital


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


async def test_an_expiry_sweep_after_approval_does_not_move_the_difference(
    db_session: AsyncSession, branch: Branch, actor
) -> None:
    """THE INSTRUMENT MUST NOT CHANGE ITS QUESTION.

    Found on a real seed: the stock figure was approved against a shelf worth 115,620 and an hour
    later the card compared it with 82,320, because the expiry sweep had marked a lot expired and
    the comparison counted ACTIVE batches only. Nothing had moved on the shelf; the sweep had
    changed what the query asked. The comparison is now fixed to the switch date and rebuilt from
    the movement ledger, so a lot that expires afterwards is still what it was that day.
    """
    medication = Medication(
        trade_name=f"OpBalSweep {uuid.uuid4().hex[:6]}", trade_name_ar="سحب صلاحية"
    )
    db_session.add(medication)
    await db_session.flush()
    batch = MedicationBatch(
        branch_id=branch.id,
        medication_id=medication.id,
        batch_number=f"SW-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=5),
        quantity=Decimal("10"),
        purchase_price=Decimal("25.00"),
    )
    db_session.add(batch)
    await db_session.commit()

    await _draft(db_session, branch, actor, "stock", "250.00")
    approved = await _approve(db_session, branch, actor, "stock")
    assert approved["operational_total"] == "250.00", approved
    assert approved["difference"] == "0.00", approved

    # THE SWEEP, AN HOUR LATER, EXACTLY AS expiry_sweep WRITES IT: the status flips, the physical
    # quantity does not move, and one movement with delta 0 records that the SELLABLE stock changed.
    batch.status = "expired"
    db_session.add(
        StockMovement(
            branch_id=branch.id,
            batch_id=batch.id,
            movement_type="expiry_writeoff",
            quantity_delta=Decimal(0),
            reference_type="system",
            writeoff_cause="expired",
            reason="expiry_sweep",
        )
    )
    await db_session.commit()

    state = await opening_balance_service.get_state(db_session, branch_id=branch.id)
    stock = next(s for s in state["sides"] if s["side"] == "stock")
    assert stock["state"] == "approved", stock
    assert stock["operational_total"] == "250.00", stock
    assert stock["difference"] == "0.00", (
        "an approved stock figure went red because a sweep ran afterwards: " f"{stock}"
    )


async def test_the_comparison_is_the_shelf_on_the_switch_date_not_today(
    db_session: AsyncSession, branch: Branch, actor
) -> None:
    """Stock received after the switch is not opening stock, and stock sold after it is not gone.

    The same identity read the other way: a lot that arrives later is subtracted back out (its
    receipt is a movement dated after the switch), and a lot that is sold later is added back in.
    """
    medication = Medication(
        trade_name=f"OpBalLater {uuid.uuid4().hex[:6]}", trade_name_ar="بعد التشغيل"
    )
    db_session.add(medication)
    await db_session.flush()
    on_shelf = MedicationBatch(
        branch_id=branch.id,
        medication_id=medication.id,
        batch_number=f"ON-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=300),
        quantity=Decimal("8"),
        purchase_price=Decimal("10.00"),
    )
    db_session.add(on_shelf)
    await db_session.commit()

    await _draft(db_session, branch, actor, "stock", "80.00")
    approved = await _approve(db_session, branch, actor, "stock")
    assert approved["difference"] == "0.00", approved

    # A LOT THAT ARRIVED AFTER THE SWITCH: the receipt is dated today, which is after switch day,
    # so the switch-day shelf is unchanged even though the current row says 20 units.
    later = MedicationBatch(
        branch_id=branch.id,
        medication_id=medication.id,
        batch_number=f"LATE-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=300),
        quantity=Decimal("12"),
        purchase_price=Decimal("10.00"),
    )
    db_session.add(later)
    await db_session.flush()
    db_session.add(
        StockMovement(
            branch_id=branch.id,
            batch_id=later.id,
            movement_type="purchase_in",
            quantity_delta=Decimal("12"),
            reference_type="purchase",
        )
    )
    # ...AND A SALE OUT OF THE LOT THAT WAS THERE: 3 units left the shelf today.
    on_shelf.quantity = Decimal("5")
    db_session.add(
        StockMovement(
            branch_id=branch.id,
            batch_id=on_shelf.id,
            movement_type="sale_out",
            quantity_delta=Decimal("-3"),
            reference_type="invoice",
        )
    )
    await db_session.commit()

    state = await opening_balance_service.get_state(db_session, branch_id=branch.id)
    stock = next(s for s in state["sides"] if s["side"] == "stock")
    assert stock["operational_total"] == "80.00", stock
    assert stock["difference"] == "0.00", stock


async def test_a_stock_figure_the_shelves_do_not_support_is_refused(
    db_session: AsyncSession, branch: Branch, actor
) -> None:
    """Capital's identity is only as good as the stock figure it balances on.

    A pharmacy could approve "the shelves are worth 4,000" on shelves it had just counted at
    3,000, and the capital identity would balance on the wrong number - the identity checks the
    three figures against each other and never against the shelf. So the stock figure is refused
    unless it equals the shelf on the switch date, the difference is named, and both ways out are
    stated: correct the figure, or move the switch date if the count was taken on another day.
    """
    await _shelf_worth(db_session, branch, "3000.00")

    await _draft(db_session, branch, actor, "stock", "4000.00")
    with pytest.raises(ApiError) as refused:
        await _approve(db_session, branch, actor, "stock")
    message = str(refused.value)
    assert "3000.00" in message and "4000.00" in message, message
    assert "1000.00" in message, f"the refusal does not name the difference: {message}"
    assert "switch date" in message, f"the refusal does not say the way out: {message}"
    details = refused.value.details
    assert details["reason"] == "opening_stock_mismatch", details
    assert details["shelf"] == "3000.00" and details["recorded"] == "4000.00", details
    assert details["difference"] == "1000.00", details
    assert details["switch_date"], details

    # A REFUSAL IS NOT A STATE CHANGE: the side is still the draft the person can correct.
    state = await opening_balance_service.get_state(db_session, branch_id=branch.id)
    assert next(s for s in state["sides"] if s["side"] == "stock")["state"] == "draft"

    # The corrected figure is accepted, and the difference goes to zero.
    await _draft(db_session, branch, actor, "stock", "3000.00")
    approved = await _approve(db_session, branch, actor, "stock")
    assert approved["state"] == "approved", approved
    assert approved["difference"] == "0.00", approved
