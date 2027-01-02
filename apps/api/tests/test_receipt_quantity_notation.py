"""The receipt's JSON carries the same quantity the paper prints.

WHAT WAS WRONG. The ESC/POS renderer prints f"{quantity.normalize()} × {unit_name}" -
"2 × علبة". The JSON receipt at GET /api/v1/pos/invoices/{id}/receipt carried
str(quantity), which is "2.000" for the same sale. A screen that composes the quantity and
the unit from that payload therefore shows a different figure from the receipt in the
customer's hand, and "2.000 علبة" against "2 × علبة" reads as two different quantities -
the defect the receipt's own comment warns about, one notation per fact.

The rule: the number on the screen and the number on the paper are the same number. The unit
is a separate field on both, so neither side has to parse the other's prose.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.services import cashier_service, inventory_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.test_config import _login, _seed_user
from tests.test_pos_api import _make_pos_med
from tests.test_receivables_w2 import actor, branch  # noqa: F401


@pytest.fixture
async def admin(client, db_session: AsyncSession, branch):  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    username = await _seed_user(db_session, "super_admin", branch.id)
    return client, await _login(client, username)


async def test_the_json_receipt_prints_two_boxes_as_two(
    admin, db_session: AsyncSession, seeded_user: dict, branch: Branch  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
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
        batch_number=f"QTY-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal("50"),
        purchase_price=Decimal("2.0000"),
    )
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=ids["barcode"])],
        cashier=who,
    )
    await db_session.commit()

    client, _csrf = admin
    r = await client.get(f"/api/v1/pos/invoices/{invoice.id}/receipt")
    assert r.status_code == 200, r.text
    line = r.json()["data"]["lines"][0]
    assert line["quantity"] == "2", (
        f"the JSON receipt says quantity={line['quantity']!r} where the paper prints "
        f"'2 × {line['unit_name']}'"
    )
    assert line["unit_name"], "the unit travels beside the number, as it does on the paper"
