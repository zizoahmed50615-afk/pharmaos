"""A sale that draws one medicine from two batches still prints a receipt.

FEFO makes this the ordinary case, not the corner: the shelf holds two batches
of the same tablets, the nearer expiry is picked first, and one sale line
becomes two `invoice_items` rows - one per batch slice. The paper prints ONE
line per (medicine, packaging), with the quantity the customer actually bought;
the two slices stay behind it on the invoice, where a return and the batch
trace read them.

The receipt loader re-aggregates those slices, and that branch has to number
the line it prints. It kept no number at all, so a two-batch sale raised
`TypeError: ReceiptLineOut.__init__() missing 1 required positional argument:
'line_no'` - and it did it from inside the sale route, after the invoice was
written, so the cashier saw a 500 for a sale the database had already taken.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text

from pharmaos_api.models import Branch, MedicationBatch
from pharmaos_api.services import receipt_service
from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer
from tests.test_ddi_flow import _login, _seed_user
from tests.test_pos_api import _make_pos_med


@pytest.fixture
async def shop(client, db_session):  # type: ignore[no-untyped-def]
    """A branch with an open drawer and one medicine on the shelf in two batches.

    The near batch holds 2 tablets and expires in a month; the far one holds 10
    and expires in a year. Selling 3 must take 2 from the near batch and 1 from
    the far one.
    """
    branch = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(branch)
    await db_session.commit()

    user, pw = await _seed_user(db_session, "super_admin", branch.id)
    csrf = await _login(client, user.username, pw)
    await open_drawer(db_session, user, branch.id)
    ids = await _make_pos_med(db_session)

    for days, quantity in ((30, 2), (365, 10)):
        db_session.add(
            MedicationBatch(
                branch_id=branch.id,
                medication_id=uuid.UUID(ids["med_id"]),
                batch_number=f"TWO-{uuid.uuid4().hex[:8]}",
                expiry_date=pharmacy_today() + dt.timedelta(days=days),
                quantity=Decimal(quantity),
                purchase_price=Decimal("2.00"),
            )
        )
    await db_session.commit()
    return {"branch": branch, "csrf": csrf, "ids": ids, "client": client}


async def _sale(shop: dict[str, Any], quantity: str):  # type: ignore[no-untyped-def]
    return await shop["client"].post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": shop["csrf"], "Idempotency-Key": f"two-batch-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(shop["branch"].id),
            "lines": [
                {
                    "barcode": shop["ids"]["barcode"],
                    "packaging_id": shop["ids"]["tablet_id"],
                    "quantity": quantity,
                }
            ],
        },
    )


async def test_a_sale_from_two_batches_prints_one_line_with_the_whole_quantity(
    shop, db_session
) -> None:  # type: ignore[no-untyped-def]
    """3 tablets, 2 from the near batch and 1 from the far one: the sale answers
    200, the paper prints one line of 3, and both slices are still on the invoice."""
    r = await _sale(shop, "3")
    assert r.status_code == 200, r.text
    invoice_id = r.json()["data"]["invoice_id"]

    slices = (
        await db_session.execute(
            text(
                "SELECT batch_id, quantity FROM invoice_items "
                "WHERE invoice_id = CAST(:i AS uuid) ORDER BY quantity DESC"
            ).bindparams(i=invoice_id)
        )
    ).all()
    assert len(slices) == 2, slices
    assert {row[1] for row in slices} == {Decimal("2.000"), Decimal("1.000")}
    assert slices[0][0] != slices[1][0], "the two slices must come from different batches"

    receipt = await receipt_service.load_invoice_receipt(db_session, uuid.UUID(invoice_id))
    assert len(receipt.lines) == 1, receipt.lines
    line = receipt.lines[0]
    assert line.quantity == Decimal("3")
    # The printed line keeps the number of the slice the cashier rang first: the
    # merged quantity is that same medicine continuing on the same paper line.
    assert line.line_no == 1
    assert line.line_total == Decimal("10.50")  # 3 x 3.50
