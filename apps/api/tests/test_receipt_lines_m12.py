"""A receipt prints when the same product is rung up twice.

CORRECT BEHAVIOUR, stated before reading the code: a receipt is a piece of paper the
customer leaves with, so it must exist for every sale. When two lines are the same
medicine in the same packaging - the cashier scanned it twice, or FEFO drew it from two
lots - the receipt shows them as ONE line, and that line keeps the number of the first
line the cashier rang up, so "line 1" on the paper still means what it meant on screen.

Before this test, the merged branch of load_invoice_receipt built its line without the
number the paper needs, and every sale with a repeated product answered 500 instead of
printing.
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.services import cashier_service, inventory_service, receipt_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.test_pos_api import _make_pos_med
from tests.test_receivables_w2 import actor, branch  # noqa: F401


async def test_a_repeated_product_prints_as_one_numbered_line(
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    who = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    await cashier_service.open_session(
        db_session, actor=who, branch_id=branch.id, opening_float=Decimal("0")
    )
    ids = await _make_pos_med(db_session)
    await inventory_service.receive_stock(
        db_session,
        actor=who,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=f"RCP-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal("200"),
        purchase_price=Decimal("2.0000"),
    )
    await db_session.commit()

    # the same product twice, the way a cashier rings it up
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[
            SaleLine(quantity=Decimal(1), barcode=ids["barcode"]),
            SaleLine(quantity=Decimal(1), barcode=ids["barcode"]),
        ],
        cashier=who,
    )
    await db_session.commit()

    receipt = await receipt_service.load_invoice_receipt(db_session, invoice.id)

    assert len(receipt.lines) == 1, (
        "a receipt shows the same product as one line; this one shows "
        f"{len(receipt.lines)}: {[(line.line_no, line.quantity) for line in receipt.lines]}"
    )
    only = receipt.lines[0]
    assert only.line_no == 1, f"the merged line lost its place on the paper: {only.line_no}"
    assert only.quantity == Decimal("2"), only.quantity


async def test_a_sale_that_spans_two_lots_prints_one_line(
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The ordinary case: a medicine stocked twice, so one sale line comes off two lots.

    FEFO splits the line into two invoice items with the same medicine and packaging,
    which is exactly the shape the receipt merges. This is the second delivery of a
    common medicine, not an edge case.
    """
    who = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    await cashier_service.open_session(
        db_session, actor=who, branch_id=branch.id, opening_float=Decimal("0")
    )
    ids = await _make_pos_med(db_session)
    for lot, days in (("A", 300), ("B", 200)):
        await inventory_service.receive_stock(
            db_session,
            actor=who,
            branch_id=branch.id,
            medication_id=uuid.UUID(ids["med_id"]),
            batch_number=f"RCP{lot}-{uuid.uuid4().hex[:6]}",
            expiry_date=pharmacy_today() + dt.timedelta(days=days),
            quantity=Decimal("10"),
            purchase_price=Decimal("2.0000"),
        )
    await db_session.commit()

    # two packs = 20 smallest units, and each lot holds 10: one line, two lots
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=ids["barcode"])],
        cashier=who,
    )
    await db_session.commit()

    receipt = await receipt_service.load_invoice_receipt(db_session, invoice.id)
    assert len(receipt.lines) == 1, [(line.line_no, line.quantity) for line in receipt.lines]
    assert receipt.lines[0].line_no == 1
    assert receipt.lines[0].quantity == Decimal("2")
