"""A refund leaves the way the money came in - including the store-credit part.

CORRECT BEHAVIOUR, stated before reading the code: a sale paid 30.00 by store
credit and 30.00 in cash, returned in full, may refund at most the 30.00 of cash
it actually took. The other 30.00 came back as a balance the pharmacy issued
earlier; paying it out of the drawer pays cash for money the pharmacy never
received, and the cashier doing it has no reason to look at how the sale was paid.

The rule in the code asks whether the requested tender is one the sale USED, not
whether the amount is more than that tender paid - so "cash" passes on this sale.
"""

import uuid
from decimal import Decimal

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from tests.customer_support import new_customer
from tests.test_receivables_w2 import (  # noqa: F811 - re-exported fixtures; a local fixture of the same name is defined below
    Env,  # noqa: F401 - imported so pytest can resolve the fixture by name
    _env,
    _post,
    _sale,
    actor,  # noqa: F401 - imported so pytest can resolve the fixture by name
    branch,  # noqa: F401 - imported so pytest can resolve the fixture by name
)


async def test_probe_a_cash_refund_cannot_pay_out_store_credit(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    cust = await new_customer(db_session, name=f"عميل {uuid.uuid4().hex[:6]}")
    await db_session.commit()

    # 30.00 of store credit, earned the way a pharmacy actually earns it: a return
    # refunded as credit on an earlier sale.
    first_resp = await _post(
        client, env, _sale(branch, env, [{"method": "cash"}], customer_id=str(cust.id))
    )
    assert first_resp.status_code == 200, first_resp.text
    first = first_resp.json()["data"]
    first_item = (
        await db_session.execute(
            text("SELECT id FROM invoice_items WHERE invoice_id = :i"),
            {"i": uuid.UUID(first["invoice_id"])},
        )
    ).scalar_one()
    credit_return = await client.post(
        "/api/v1/returns",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": uuid.uuid4().hex},
        json={
            "original_invoice_id": first["invoice_id"],
            "lines": [{"invoice_item_id": str(first_item), "quantity": "1", "condition": "sound"}],
            "refund_method": "store_credit",
            "tender_override_reason": "العميل طلب رصيد",
        },
    )
    assert credit_return.status_code == 200, credit_return.text
    balance = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM customer_store_credit_entries "
                "WHERE customer_id = :c AND NOT is_deleted"
            ),
            {"c": cust.id},
        )
    ).scalar_one()
    assert Decimal(str(balance)) == Decimal("30.00"), balance

    sale = (
        await _post(
            client,
            env,
            _sale(
                branch,
                env,
                [
                    {"method": "store_credit", "amount": "30.00"},
                    {"method": "cash", "amount": "30.00"},
                ],
                customer_id=str(cust.id),
            ),
        )
    ).json()["data"]
    assert Decimal(sale["total"]) == Decimal("60.00"), sale
    item_id = (
        await db_session.execute(
            text("SELECT id FROM invoice_items WHERE invoice_id = :i"),
            {"i": uuid.UUID(sale["invoice_id"])},
        )
    ).scalar_one()

    r = await client.post(
        "/api/v1/returns",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": uuid.uuid4().hex},
        json={
            "original_invoice_id": sale["invoice_id"],
            "lines": [{"invoice_item_id": str(item_id), "quantity": "2", "condition": "sound"}],
            "refund_method": "cash",
        },
    )
    assert r.status_code == 200, r.text
    return_id = r.json()["data"]["id"]

    rows = (
        await db_session.execute(
            text(
                "SELECT method, SUM(amount) FROM payments"
                " WHERE return_id = :r AND NOT is_deleted GROUP BY method"
            ),
            {"r": uuid.UUID(return_id)},
        )
    ).all()
    by_method = {row[0]: Decimal(str(row[1])) for row in rows}
    cash_out = -by_method.get("cash", Decimal("0.00"))
    assert cash_out <= Decimal("30.00"), (
        f"the drawer paid out {cash_out} for a sale that took 30.00 in cash "
        f"(payments on the credit note: {by_method})"
    )


async def test_a_partial_return_splits_the_refund_in_proportion(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Half the sale comes back: half of the credit and half of the cash.

    The split is proportional to what the sale took in each tender, rounded to the
    piastre, and the residue goes to the money tender - the customer gets the odd
    piastre rather than the pharmacy keeping it.
    """
    env = await _env(client, db_session, branch)
    cust = await new_customer(db_session, name=f"عميل {uuid.uuid4().hex[:6]}")
    await db_session.commit()

    first = await _post(
        client, env, _sale(branch, env, [{"method": "cash"}], customer_id=str(cust.id))
    )
    first_item = (
        await db_session.execute(
            text("SELECT id FROM invoice_items WHERE invoice_id = :i"),
            {"i": uuid.UUID(first.json()["data"]["invoice_id"])},
        )
    ).scalar_one()
    credit_return = await client.post(
        "/api/v1/returns",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": uuid.uuid4().hex},
        json={
            "original_invoice_id": first.json()["data"]["invoice_id"],
            "lines": [{"invoice_item_id": str(first_item), "quantity": "1", "condition": "sound"}],
            "refund_method": "store_credit",
            "tender_override_reason": "العميل طلب رصيد",
        },
    )
    assert credit_return.status_code == 200, credit_return.text

    sale = await _post(
        client,
        env,
        _sale(
            branch,
            env,
            [
                {"method": "store_credit", "amount": "30.00"},
                {"method": "cash", "amount": "30.00"},
            ],
            customer_id=str(cust.id),
        ),
    )
    assert sale.status_code == 200, sale.text
    sale_data = sale.json()["data"]
    item_id = (
        await db_session.execute(
            text("SELECT id FROM invoice_items WHERE invoice_id = :i"),
            {"i": uuid.UUID(sale_data["invoice_id"])},
        )
    ).scalar_one()

    r = await client.post(
        "/api/v1/returns",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": uuid.uuid4().hex},
        json={
            "original_invoice_id": sale_data["invoice_id"],
            "lines": [{"invoice_item_id": str(item_id), "quantity": "1", "condition": "sound"}],
            "refund_method": "cash",
        },
    )
    assert r.status_code == 200, r.text
    parts = r.json()["data"]["refund_parts"]
    assert parts == {"cash": "15.00", "store_credit": "15.00"}, parts
