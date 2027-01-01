"""The oversold sale LINES reader — the view somebody opens to go and count.

The row it reads is `oversell_variances` (20261218000100): one row per sale line that sold more
than the shelf recorded, valued at the last known batch cost, with `shortfall` frozen at the
sale and `shortfall_returned` accumulating later returns.

These tests run against a real database because the thing they check is arithmetic over a real
sale and a real return. A test that compiled against a stub would prove nothing about either.
"""

from __future__ import annotations

import pathlib
import sys
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import Branch, InvoiceItem, Medication, ReturnItem, User
from pharmaos_api.services import inventory_service, return_service, sales_service
from pharmaos_api.services.return_service import ReturnLine
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
# The sale fixtures and the medication builder live in the skeleton-sale suite, which is the
# file that exercises the same sale path. Importing them keeps one builder rather than two that
# drift; pytest collects the two fixtures from this module's namespace by name.
from test_skeleton_sale import _drawer, _make_medication, branch, cashier  # noqa: E402,F401

pytestmark = pytest.mark.asyncio


async def _oversell(
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
    cashier: User,  # noqa: F811 - parameter shadows the pytest fixture cashier (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
    *,
    barcode: str,
    boxes: int,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_skeleton_sale), cashier (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
) -> tuple[object, InvoiceItem]:
    """Sell `boxes` packs against a shelf that holds fewer, the way a cashier acknowledges it."""
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[
            SaleLine(
                barcode=barcode,
                quantity=Decimal(boxes),
                acknowledge_oversell=True,
                quantity_on_hand=Decimal("1"),
            )
        ],
        cashier=cashier,
    )
    items = (
        (await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id)))
        .scalars()
        .all()
    )
    unbatched = next(i for i in items if i.batch_id is None)
    return invoice, unbatched


async def test_the_reader_returns_the_sale_the_medicine_and_the_three_quantities(
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
    cashier: User,  # noqa: F811 - parameter shadows the pytest fixture cashier (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """One row per oversold line, carrying what the count needs and nothing it must infer.

    shortfall is frozen at the sale; after a return, returned grows and outstanding shrinks.
    A reader that only carried the frozen shortfall would keep reporting units a customer has
    already handed back.
    """
    barcode, _uid = await _make_medication(db_session, branch, batches=[("B1", 1, 300)])
    invoice, unbatched = await _oversell(db_session, branch, cashier, barcode=barcode, boxes=4)

    today = pharmacy_today()
    before = await inventory_service.oversell_variance_lines(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    row = next(
        i for i in before["items"] if i["invoice_id"] == str(invoice.id)  # type: ignore[union-attr]
    )
    assert row["invoice_number"] == invoice.invoice_number
    # The line's own invariant, read from the row rather than assumed: what was sold is what
    # the shelf covered plus what it could not.
    assert Decimal(str(row["quantity_sold"])) == Decimal(str(row["quantity_allocated"])) + Decimal(
        str(row["shortfall"])
    )
    assert Decimal(str(row["shortfall"])) > 0
    assert Decimal(str(row["shortfall_returned"])) == Decimal("0.000")
    assert Decimal(str(row["outstanding"])) == Decimal(str(row["shortfall"]))
    # The provenance of the cost travels with the row, because an audited number without it
    # cannot be defended two years later.
    assert row["unit_cost_source"] in {"branch_last_batch", "other_branch_last_batch", "none"}

    await return_service.create_return(
        db_session,
        actor=cashier,
        original_invoice_id=invoice.id,  # type: ignore[union-attr]
        lines=[ReturnLine(invoice_item_id=unbatched.id, quantity=Decimal(1), condition="sound")],
        reason="customer_return",
    )
    after = await inventory_service.oversell_variance_lines(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    row2 = next(
        i for i in after["items"] if i["invoice_id"] == str(invoice.id)  # type: ignore[union-attr]
    )
    # The sale's own record does not move; what came back does, and outstanding is the rest.
    assert row2["shortfall"] == row["shortfall"]
    assert Decimal(str(row2["shortfall_returned"])) > Decimal("0")
    assert Decimal(str(row2["outstanding"])) == Decimal(str(row2["shortfall"])) - Decimal(
        str(row2["shortfall_returned"])
    )


async def test_the_drug_filter_narrows_the_totals_and_the_rows_together(
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
    cashier: User,  # noqa: F811 - parameter shadows the pytest fixture cashier (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The summary must describe the list under it, which means one filter and one join.

    The first version of this report joined medications for the rows and not for the totals,
    so a filtered list sat under an unfiltered total. That reads as arithmetic that does not
    add up, and it destroys trust in the whole screen.
    """
    barcode_a, _ = await _make_medication(db_session, branch, batches=[("A1", 1, 300)])
    barcode_b, _ = await _make_medication(db_session, branch, batches=[("B1", 1, 300)])
    _inv_a, item_a = await _oversell(db_session, branch, cashier, barcode=barcode_a, boxes=3)
    await _oversell(db_session, branch, cashier, barcode=barcode_b, boxes=5)

    # The name to filter by comes from the row itself, so the test filters by the medicine it
    # actually oversold rather than by a name it assumed.
    med_a = (
        await db_session.execute(select(Medication).where(Medication.id == item_a.medication_id))
    ).scalar_one()
    today = pharmacy_today()

    everything = await inventory_service.oversell_variance_lines(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    filtered = await inventory_service.oversell_variance_lines(
        db_session, branch_id=branch.id, date_from=today, date_to=today, q=med_a.trade_name
    )
    assert int(filtered["line_count"]) < int(everything["line_count"])
    assert all(i["medication_id"] == str(med_a.id) for i in filtered["items"])
    # The summary is the sum of the rows it is showing, not of everything in the period.
    assert Decimal(str(filtered["outstanding_quantity"])) < Decimal(
        str(everything["outstanding_quantity"])
    )
    assert Decimal(str(filtered["outstanding_quantity"])) == sum(
        (Decimal(str(i["outstanding"])) for i in filtered["items"]), Decimal("0.000")
    )


async def test_money_is_omitted_for_a_caller_who_may_not_see_it_and_never_zeroed(
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
    cashier: User,  # noqa: F811 - parameter shadows the pytest fixture cashier (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
    _drawer: object,  # noqa: F811 - parameter shadows the pytest fixture _drawer (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The payload is BUILT without money rather than blanked afterwards.

    A zero cost on a real shortfall inflates the margin report, and a field that is always
    present and sometimes zero will be read as a zero. The counts stay, because counting a
    shelf is not a financial act.
    """
    barcode, _ = await _make_medication(db_session, branch, batches=[("B1", 1, 300)])
    await _oversell(db_session, branch, cashier, barcode=barcode, boxes=2)
    today = pharmacy_today()

    hidden = await inventory_service.oversell_variance_lines(
        db_session, branch_id=branch.id, date_from=today, date_to=today, include_money=False
    )
    assert "value" not in hidden and "outstanding_value" not in hidden
    assert hidden["items"], "the reader must still return the rows"
    for item in hidden["items"]:
        assert "unit_cost" not in item
        assert "shortfall_value" not in item
        assert "outstanding_value" not in item
        # What is not money stays: the reader can still count the shelf.
        assert Decimal(str(item["shortfall"])) > 0
        assert item["unit_cost_source"]
    assert Decimal(str(hidden["outstanding_quantity"])) > 0

    shown = await inventory_service.oversell_variance_lines(
        db_session, branch_id=branch.id, date_from=today, date_to=today, include_money=True
    )
    assert "outstanding_value" in shown
    assert "unit_cost" in shown["items"][0]


async def test_pagination_reports_the_filtered_total_not_the_page(
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
    cashier: User,  # noqa: F811 - parameter shadows the pytest fixture cashier (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
    _drawer: object,  # noqa: F811 - parameter shadows the pytest fixture _drawer (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """`line_count` is every row the filter matches; `items` is the page. A pager that read
    the page length as the total would offer one page and hide the rest."""
    barcode, _ = await _make_medication(db_session, branch, batches=[("B1", 1, 300)])
    for _ in range(3):
        await _oversell(db_session, branch, cashier, barcode=barcode, boxes=2)
    today = pharmacy_today()

    page = await inventory_service.oversell_variance_lines(
        db_session, branch_id=branch.id, date_from=today, date_to=today, skip=0, limit=2
    )
    assert int(page["line_count"]) >= 3
    assert len(page["items"]) == 2
    second = await inventory_service.oversell_variance_lines(
        db_session, branch_id=branch.id, date_from=today, date_to=today, skip=2, limit=2
    )
    assert int(second["line_count"]) == int(page["line_count"])
    assert {i["variance_id"] for i in page["items"]}.isdisjoint(
        {i["variance_id"] for i in second["items"]}
    )


async def test_an_unbatched_return_records_the_condition_and_moved_no_shelf(
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
    cashier: User,  # noqa: F811 - parameter shadows the pytest fixture cashier (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
    _drawer: object,  # noqa: F811 - parameter shadows the pytest fixture _drawer (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The line the pharmacist answered, on the row where they answered it.

    A return of the unbatched part of an oversold sale credits the variance and moves
    no stock row, so its `stock_disposition` is "not_restocked_unbatched" - there was
    no shelf to put anything back on. What it must NOT be is "nobody said": this row
    used to be built without either column, so the return report grouped a line the
    pharmacist had answered under "(not recorded)" (2026-12-22).
    """
    barcode, _uid = await _make_medication(db_session, branch, batches=[("B1", 1, 300)])
    invoice, unbatched = await _oversell(db_session, branch, cashier, barcode=barcode, boxes=4)

    await return_service.create_return(
        db_session,
        actor=cashier,
        original_invoice_id=invoice.id,  # type: ignore[union-attr]
        lines=[ReturnLine(invoice_item_id=unbatched.id, quantity=Decimal(1), condition="damaged")],
        reason="customer_return",
    )

    line = (
        await db_session.execute(
            select(ReturnItem).where(ReturnItem.invoice_item_id == unbatched.id)
        )
    ).scalar_one()
    assert line.batch_id is None, "an unbatched return must not invent a batch"
    assert line.condition == "damaged", "the answer the caller gave, on the stored row"
    assert line.stock_disposition == "not_restocked_unbatched"


async def test_a_return_larger_than_the_unbatched_line_is_refused_by_the_sold_cap(
    # The parameters ARE the fixture requests; they shadow the names imported above, which is how
    # this file has always asked for them (see the noqa on that import).
    db_session: AsyncSession,  # noqa: F811 - parameter shadows the imported pytest fixture db_session (from tests.conftest)
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
    cashier: User,  # noqa: F811 - parameter shadows the pytest fixture cashier (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """A NEGATIVE PROOF, AND IT SAYS SO: this never reaches the unbatched guard.

    return_service.py:792-798 refuses `c.qty_smallest > outstanding` with a 409 "More units returned
    than this line recorded as unbatched". That refusal is UNREACHABLE through create_return, and
    the
    arithmetic is why: the sold cap at :518 allows at most (item.quantity - already) packs, while
    outstanding is (shortfall - already x pack) units, and for an oversold line shortfall is exactly
    item.quantity x pack - so the largest return the cap permits equals outstanding exactly and
    `qty_smallest > outstanding` is never true. The two figures move together because both are
    driven
    by the same `already`.

    So a green result here is NOT evidence that the unbatched guard ran. What it proves is the
    contract a pharmacist actually meets: a return larger than the oversold line is refused, by the
    sold cap, with its own message, before any stock or credit work, and shortfall_returned is left
    exactly where it was. The guard at :792-798 stays as the defence for the day the coupling above
    stops holding; this test is what would go red first if it did.

    Four packs sold against a shelf holding three, so the oversold line is 3.700 packs / 37.000
    units and the return asks for four.
    """
    barcode, _uid = await _make_medication(db_session, branch, batches=[("B1", 3, 300)])
    invoice, unbatched = await _oversell(db_session, branch, cashier, barcode=barcode, boxes=4)
    assert Decimal(str(unbatched.quantity)) < Decimal("4"), (
        "the sale must oversell, or the return below is not larger than the unbatched line: "
        f"item.quantity={unbatched.quantity}"
    )

    today = pharmacy_today()
    before = await inventory_service.oversell_variance_lines(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    row = next(
        i for i in before["items"] if i["invoice_id"] == str(invoice.id)  # type: ignore[union-attr]
    )
    assert Decimal(str(row["shortfall_returned"])) == Decimal("0.000"), row

    with pytest.raises(ApiError) as refused:
        await return_service.create_return(
            db_session,
            actor=cashier,
            original_invoice_id=invoice.id,  # type: ignore[union-attr]
            lines=[
                ReturnLine(invoice_item_id=unbatched.id, quantity=Decimal(4), condition="sound")
            ],
            reason="customer_return",
        )
    # The sold cap at :518, named - not the unbatched guard at :792.
    assert refused.value.http_status == 422, refused.value
    assert refused.value.message.startswith("This line sold "), refused.value.message

    after = await inventory_service.oversell_variance_lines(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    row2 = next(
        i for i in after["items"] if i["invoice_id"] == str(invoice.id)  # type: ignore[union-attr]
    )
    # The refused return moved nothing: not the accumulated figure, not the frozen shortfall.
    assert Decimal(str(row2["shortfall_returned"])) == Decimal("0.000"), row2
    assert row2["shortfall"] == row["shortfall"]
    assert Decimal(str(row2["outstanding"])) == Decimal(str(row["shortfall"])), row2
