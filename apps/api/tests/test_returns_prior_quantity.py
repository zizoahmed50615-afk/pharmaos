"""A return line records what it knew: the quantity returned before it, and the quantity now.

The specification asks every return to record "the quantity returned previously and now".
Before 20261223002300 that number existed only as a computation — the sum of ReturnItem.quantity
for the invoice line, which is also what the over-return cap subtracts — so a return could not
answer, from its own row, what the pharmacy knew when it accepted the goods. A figure re-derived
later is the sum over TODAY'S rows, and that set has grown since; the number the person at the
counter saw is gone.

What these tests hold:

* the stored pair is what the cap saw at the moment of the return, including on a SECOND return
  against the same invoice line, where quantity_previous is the first return's quantity and not
  zero;
* the cap is unchanged — it still computes from the sum — and a refused over-return writes no
  line at all, so the record can never claim a return that did not happen;
* a row written without the pair stores NULL, and the columns carry no default, because a
  backfilled number would claim a return knew something it was never told.

They deliberately say nothing about cancelling a return: there is no such path. The only
cancellation in the product is /invoices/{id}/cancel, which is invoice cancellation under
`sales.cancel`, and nothing reverses a return (stock back out, ledger back, credit note voided).
Safe by absence.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import Branch, Return, ReturnItem, User
from pharmaos_api.services import return_service
from tests.test_returns_m7 import (  # noqa: F401  (fixtures + helpers)
    _first_item,
    _make_med,
    _receive,
    _sell,
    actor,
    branch,
)


async def _lines(session: AsyncSession, return_id: uuid.UUID) -> list[ReturnItem]:
    """The credit note's lines, in the order they were rung up."""
    rows = (
        await session.execute(
            select(ReturnItem)
            .where(ReturnItem.return_id == return_id)
            .order_by(ReturnItem.line_no.nulls_last(), ReturnItem.created_at)
        )
    ).scalars()
    return list(rows)


async def _a_sale_of(
    db_session: AsyncSession, user: User, branch_row: Branch, sold: str
) -> tuple[uuid.UUID, uuid.UUID]:
    """A committed-ready sale of `sold` units on one line: (invoice id, invoice item id)."""
    med_id, barcode = await _make_med(db_session, is_medicine=True, price="50.00")
    await _receive(db_session, user, branch_row, med_id, qty="100")
    invoice = await _sell(db_session, user, branch_row, barcode, sold)
    item = await _first_item(db_session, invoice.id)
    return invoice.id, item.id


async def _return(
    db_session: AsyncSession,
    user: User,
    invoice_id: uuid.UUID,
    lines: list[tuple[uuid.UUID, str, str]],
) -> Return:
    """One credit note: [(invoice_item_id, quantity, condition)]."""
    return await return_service.create_return(
        db_session,
        actor=user,
        original_invoice_id=invoice_id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item_id, quantity=Decimal(quantity), condition=condition
            )
            for item_id, quantity, condition in lines
        ],
    )


async def test_a_first_return_records_nothing_before_it_and_its_own_quantity_now(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Nothing had come back, so quantity_previous is 0 — the number the cap subtracted."""
    invoice_id, item_id = await _a_sale_of(db_session, actor, branch, "3")

    credit = await _return(db_session, actor, invoice_id, [(item_id, "2", "sound")])
    await db_session.commit()

    (line,) = await _lines(db_session, credit.id)
    assert line.quantity_previous == Decimal("0")
    assert line.quantity_now == Decimal("2")


async def test_a_second_return_records_the_first_return_as_previous_not_zero(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The heart of it: what the second return knew, on the second return's own row.

    Two units came back, then one more. The second line must say previous = 2 — the sum the cap
    subtracted — and the FIRST line must still say 0, because the first return did not know about
    the second. A record that moved with the set would be the computation this replaces.
    """
    invoice_id, item_id = await _a_sale_of(db_session, actor, branch, "3")

    first = await _return(db_session, actor, invoice_id, [(item_id, "2", "sound")])
    await db_session.commit()
    second = await _return(db_session, actor, invoice_id, [(item_id, "1", "sound")])
    await db_session.commit()

    (first_line,) = await _lines(db_session, first.id)
    (second_line,) = await _lines(db_session, second.id)

    assert second_line.quantity_previous == Decimal("2")
    assert second_line.quantity_previous != Decimal("0")
    assert second_line.quantity_now == Decimal("1")

    assert first_line.quantity_previous == Decimal("0")
    assert first_line.quantity_now == Decimal("2")

    # The stored pair agrees with the sum the cap subtracts, read here from the rows themselves:
    # previous is what had been returned before this return, and previous + now is everything
    # returned after it.
    returned_before = sum(
        (line.quantity for line in await _lines(db_session, first.id)), Decimal("0")
    )
    assert second_line.quantity_previous == returned_before
    assert second_line.quantity_previous + second_line.quantity_now == Decimal("3")


async def test_one_return_split_across_conditions_records_the_pair_on_each_line(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """One return, two lines, one invoice line: each row records the same previous, its own now.

    The cap read the already-returned sum ONCE per invoice line, before any of this return's rows
    existed, so both rows carry previous = 0; the quantities they return are what the cap summed
    against the sold quantity. The pair is per LINE, not a running total inside the document.
    """
    invoice_id, item_id = await _a_sale_of(db_session, actor, branch, "3")

    credit = await _return(
        db_session, actor, invoice_id, [(item_id, "2", "sound"), (item_id, "1", "damaged")]
    )
    await db_session.commit()

    lines = await _lines(db_session, credit.id)
    assert len(lines) == 2
    previous: list[Decimal] = []
    now: list[Decimal] = []
    for line in lines:
        assert line.quantity_previous is not None, "the service writes the pair on every line"
        assert line.quantity_now is not None, "the service writes the pair on every line"
        previous.append(line.quantity_previous)
        now.append(line.quantity_now)
    assert set(previous) == {Decimal("0")}
    assert sorted(now) == [Decimal("1"), Decimal("2")]
    # What the cap compared against the sold quantity: the whole line, summed across conditions.
    assert sum(now, Decimal("0")) == Decimal("3")


async def test_a_refused_over_return_writes_no_line_and_the_cap_still_decides(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The columns are a record, not a second cap.

    Two of three units have come back; asking for two more is refused by the sum, exactly as
    before, and the refusal writes nothing — so no row can say a return happened that did not.
    """
    invoice_id, item_id = await _a_sale_of(db_session, actor, branch, "3")
    await _return(db_session, actor, invoice_id, [(item_id, "2", "sound")])
    await db_session.commit()

    with pytest.raises(ApiError) as refused:
        await _return(db_session, actor, invoice_id, [(item_id, "2", "sound")])
    assert "this line sold" in str(refused.value).lower()

    await db_session.rollback()
    written = (
        await db_session.execute(
            select(func.count())
            .select_from(ReturnItem)
            .where(ReturnItem.invoice_item_id == item_id)
        )
    ).scalar_one()
    assert written == 1, "the refused return left a line behind"


async def test_a_row_written_without_the_pair_is_null_and_the_columns_have_no_default(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """NULL means "not recorded" — the honest value for a return that predates the columns.

    A writer that knows nothing about the pair (every caller before this migration, and every row
    already in a pharmacy's database) must store nothing. A default of 0 would read as "nothing
    had been returned", which is a statement that return never made.
    """
    # Two sold, one back: the line still has room, so the row below is refused by the pair
    # constraint alone and not by the database's own over-return guard (E-RET-016).
    invoice_id, item_id = await _a_sale_of(db_session, actor, branch, "2")
    credit = await _return(db_session, actor, invoice_id, [(item_id, "1", "sound")])
    await db_session.commit()
    original = (await _lines(db_session, credit.id))[0]

    orphan = ReturnItem(
        branch_id=original.branch_id,
        return_id=credit.id,
        invoice_item_id=item_id,
        medication_id=original.medication_id,
        packaging_id=original.packaging_id,
        batch_id=None,
        quantity=Decimal("1"),
        qty_smallest=Decimal("1"),
        unit_price=original.unit_price,
        line_total=original.line_total,
        unit_cost=original.unit_cost,
        tax_rate=original.tax_rate,
        tax_amount=Decimal("0.00"),
        condition=None,
        stock_disposition=None,
        created_by=actor.id,
    )
    db_session.add(orphan)
    await db_session.flush()
    assert orphan.quantity_previous is None
    assert orphan.quantity_now is None

    columns = (
        await db_session.execute(
            text(
                "SELECT column_name, column_default FROM information_schema.columns "
                "WHERE table_name = 'return_items' "
                "AND column_name IN ('quantity_previous', 'quantity_now')"
            )
        )
    ).all()
    assert len(columns) == 2
    assert [row.column_default for row in columns] == [None, None]
    await db_session.rollback()


async def test_half_a_pair_is_refused_by_the_database(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """One column without the other is a sentence nobody can read, so the row is refused."""
    # Two sold, one back: the line still has room, so the row below is refused by the pair
    # constraint alone and not by the database's own over-return guard (E-RET-016).
    invoice_id, item_id = await _a_sale_of(db_session, actor, branch, "2")
    credit = await _return(db_session, actor, invoice_id, [(item_id, "1", "sound")])
    await db_session.commit()
    original = (await _lines(db_session, credit.id))[0]

    db_session.add(
        ReturnItem(
            branch_id=original.branch_id,
            return_id=credit.id,
            invoice_item_id=item_id,
            medication_id=original.medication_id,
            packaging_id=original.packaging_id,
            batch_id=None,
            quantity=Decimal("1"),
            qty_smallest=Decimal("1"),
            unit_price=original.unit_price,
            line_total=original.line_total,
            unit_cost=original.unit_cost,
            tax_rate=original.tax_rate,
            tax_amount=Decimal("0.00"),
            condition=None,
            stock_disposition=None,
            quantity_now=Decimal("1"),
            created_by=actor.id,
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()
