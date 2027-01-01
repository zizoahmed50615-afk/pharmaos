"""The rounding invariant at the READER, which is where the defect actually lived.

Added on top of the lane's five tests, because none of them asserts it: a row valued at a
unit cost that lands on a half piastre must come back rounded HALF-UP, and the summary
must be the sum of the returned rows rather than a second computation that can disagree
with them.

The defect this catches, exactly: `oversell_variance_lines` on the shipping tip valued a
row with a bare `.quantize(Decimal("0.01"))`, which uses the context rounding
(ROUND_HALF_EVEN), so a value on a half piastre came back a piastre low while the summary
above it counted the other way. The pure test proves the arithmetic; this proves the reader
that prints it, on a fixture chosen so the two conventions cannot agree.
"""

from __future__ import annotations

import pathlib
import sys
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, InvoiceItem, User
from pharmaos_api.services import inventory_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_skeleton_sale import _drawer, _make_medication, branch, cashier  # noqa: E402,F401

pytestmark = pytest.mark.asyncio


async def test_a_half_piastre_unit_cost_is_valued_half_up_and_the_summary_agrees(
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
    cashier: User,  # noqa: F811 - parameter shadows the pytest fixture cashier (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
    _drawer: object,  # noqa: F811 - parameter shadows the pytest fixture _drawer (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """19 tablets outstanding at 4.1550 each is 78.95, and the summary must equal the rows.

    The fixture is 19 x 4.1550 and not the 1 x 4.1650 the module docstring first named: through this
    sale path a shelf of one tablet against two strips leaves nineteen tablets outstanding, and
    19 x 4.1650 is 79.135 - which rounds to 79.14 under BOTH conventions, so it cannot tell them
    apart. 19 x 4.1550 is 78.945: half-up gives 78.95, half-even gives 78.94. A fixture whose value
    rounds the same way under both rules proves nothing about which rule ran, which is the trap this
    lane has now hit twice.
    """
    barcode, uid = await _make_medication(db_session, branch, batches=[("B1", 1, 300)])
    # The cost the reader values the row at: four decimal places, half a piastre above
    # 4.16, which is the only shape that can tell the two roundings apart.
    await db_session.execute(
        text("UPDATE medication_batches SET purchase_price = 4.1550 WHERE batch_number = :b"),
        {"b": f"{uid}-B1"},
    )
    await db_session.commit()

    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[
            SaleLine(
                barcode=barcode,
                quantity=Decimal("2"),
                acknowledge_oversell=True,
                quantity_on_hand=Decimal("1"),
                # This fixture sells 2 strips (60.00) against 4.1550 a tablet (83.10), which is
                # below cost by design: the rounding case needs a cost with four decimals. Since
                # 20261222120000 that is a sale the cashier has to acknowledge, and acknowledging
                # it is what a cashier doing this on purpose would do.
                acknowledge_below_cost=True,
            )
        ],
        cashier=cashier,
    )
    items = (
        (await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id)))
        .scalars()
        .all()
    )
    assert any(i.batch_id is None for i in items), "the sale was not an oversell"

    today = pharmacy_today()
    doc = await inventory_service.oversell_variance_lines(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    row = next(i for i in doc["items"] if i["invoice_id"] == str(invoice.id))  # type: ignore[union-attr]

    # Nineteen tablets outstanding at 4.1550 each is 78.945 - a half piastre with an EVEN
    # hundredths digit, which is the only shape that tells the two roundings apart: half-up
    # gives 78.95, half-even gives 78.94. (The lane's own 4.1650 x 1 example needs a
    # fractional strip through this sale path; 19 x 4.1550 sits on the same boundary.)
    assert Decimal(str(row["outstanding"])) == Decimal("19.000"), row
    assert (
        str(row["outstanding_value"]) == "78.95"
    ), f"the reader valued 19 x 4.1550 as {row['outstanding_value']}, which is half-even rounding"

    # And the summary is the sum of what the screen shows, not a second computation.
    summed = sum(
        (Decimal(str(i["outstanding_value"])) for i in doc["items"]),  # type: ignore[union-attr]
        Decimal("0.00"),
    )
    assert (
        Decimal(str(doc["outstanding_value"])) == summed
    ), f"summary {doc['outstanding_value']} is not the sum of the rows {summed}"
