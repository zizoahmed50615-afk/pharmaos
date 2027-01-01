"""No combination of concessions prices a sale below zero.

On the archived fork this computed a total of -40.00 on a 60.00 sale (500 points
worth 50.00 plus a 50.00 manual amount): each concession was checked against the
gross on its own, never against the other. This probe asks the same question of
the shipping tree through the public API, with a real customer.
"""

import uuid

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from tests.customer_support import new_customer
from tests.test_receivables_w2 import (  # noqa: F401
    Env,
    _env,
    _post,
    _sale,
    actor,
    branch,
)


async def test_probe_loyalty_plus_manual_discount_floor(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    exists = (
        await db_session.execute(
            text("SELECT id FROM settings WHERE branch_id = :b AND NOT is_deleted"),
            {"b": branch.id},
        )
    ).first()
    if exists is None:
        await db_session.execute(
            text(
                "INSERT INTO settings (branch_id, pharmacy_name, max_discount_percent) "
                "VALUES (:b, 'صيدلية تست', 100)"
            ),
            {"b": branch.id},
        )
    else:
        await db_session.execute(
            text("UPDATE settings SET max_discount_percent = 100 WHERE branch_id = :b"),
            {"b": branch.id},
        )
    cust = await new_customer(db_session, name=f"عميل ولاء {uuid.uuid4().hex[:6]}")
    cust.loyalty_points = 500
    await db_session.commit()

    r = await _post(
        client,
        env,
        {
            "branch_id": str(branch.id),
            "lines": [
                {
                    "medication_id": env.ids["med_id"],
                    "packaging_id": env.ids["strip_id"],
                    "quantity": "2",
                }
            ],
            "payment_method": "cash",
            "customer_id": str(cust.id),
            "redeem_points": 500,
            "manual_discount": "50.00",
        },
    )
    # 60.00 sale, 500 points (50.00 off) and a 50.00 manual discount: each fits the
    # gross alone, together they do not. The till must be told the discount is
    # larger than the sale - not told to retry a sale the database refuses.
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "E-VAL-001", r.text
    assert "Discounts exceed the sale total" in r.json()["error"]["message"], r.text

    invoices = (
        await db_session.execute(
            text("SELECT COUNT(*) FROM invoices WHERE branch_id = :b"), {"b": branch.id}
        )
    ).scalar_one()
    assert invoices == 0, "the refused sale left an invoice behind"
