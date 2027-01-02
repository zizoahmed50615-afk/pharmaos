"""A concession is taken ONCE. Two ways to attack it.

CORRECT OUTCOME, stated before running:
  - one manager's approval is for one sale. A second sale presenting the same token must
    be refused, not discounted: the approval names the concession, and reusing it is a
    second concession nobody granted.
  - the money is taken off once. A 20% concession on a 60.00 sale is 12.00 off and a
    48.00 total, the invoice records 12.00 of discount, and the lines add up to 48.00 -
    not 36.00, which is what applying it to the total AND to the lines produces.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import Branch, User
from pharmaos_api.services import (
    cashier_service,
    discount_service,
    inventory_service,
    sales_service,
)
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.test_pos_api import _make_pos_med, _seed_role_user
from tests.test_receivables_w2 import actor, branch  # noqa: F401


async def _cashier(
    session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> (
    User
):  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    username = await _seed_role_user(session, "cashier", branch.id)
    await session.commit()
    return (await session.execute(select(User).where(User.username == username))).scalar_one()


async def test_one_approval_cannot_discount_two_sales(
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    cashier = await _cashier(db_session, branch)
    await cashier_service.open_session(
        db_session, actor=cashier, branch_id=branch.id, opening_float=Decimal("0")
    )
    ids = await _make_pos_med(db_session)
    await inventory_service.receive_stock(
        db_session,
        actor=cashier,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=f"DSC-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal("200"),
        purchase_price=Decimal("2.0000"),
    )
    await db_session.commit()

    approval = await discount_service.issue_approval(
        db_session,
        requester=cashier,
        branch_id=branch.id,
        percent=Decimal("20"),
        approver_username=seeded_user["username"],
        approver_password=seeded_user["password"],
    )
    await db_session.commit()
    token = approval["token"]

    first = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=ids["barcode"])],
        cashier=cashier,
        discount_percent=Decimal("20"),
        discount_approval_token=token,
    )
    await db_session.commit()

    # subtotal is NET of the concession (the taxable base), so the gross the lines priced
    # at is subtotal + discount + tax - 48.00 + 12.00 + 0.00 = 60.00 for this sale.
    gross = (
        Decimal(str(first.subtotal))
        + Decimal(str(first.discount_amount))
        + Decimal(str(first.tax_amount))
    )
    assert gross == Decimal("60.00"), (
        f"the invoice's own figures do not add up to the 60.00 the lines priced at: "
        f"subtotal {first.subtotal} + discount {first.discount_amount} + tax "
        f"{first.tax_amount} = {gross}"
    )
    assert Decimal(str(first.discount_amount)) == Decimal(
        "12.00"
    ), f"a 20% concession on a 60.00 sale was recorded as {first.discount_amount}"
    assert Decimal(str(first.total)) == Decimal("48.00"), (
        f"a 20% concession on a 60.00 sale left a total of {first.total}, not 48.00 - "
        "taken twice, or taken from the lines and the total both"
    )
    lines_total = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(line_total), 0) FROM invoice_items"
                " WHERE invoice_id = :i AND NOT is_deleted"
            ),
            {"i": first.id},
        )
    ).scalar_one()
    assert Decimal(str(lines_total)) == Decimal("48.00"), (
        f"the invoice's lines add to {lines_total} but the customer paid {first.total}: "
        "the discount reached one of them twice"
    )

    # THE ATTACK: the same token on a second sale.
    with pytest.raises(ApiError) as reused:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(quantity=Decimal(2), barcode=ids["barcode"])],
            cashier=cashier,
            discount_percent=Decimal("20"),
            discount_approval_token=token,
        )
    await db_session.rollback()
    assert reused.value.code == "E-DSC-002" or reused.value.code.startswith(
        "E-DSC"
    ), f"the second sale was refused with {reused.value.code}: {reused.value.message}"
    assert reused.value.message and reused.value.message.endswith("."), reused.value.message
