"""One customer's figures, each one traceable to the rows that make it.

The rules this file holds the read to:

* every total is an aggregate over the WHOLE filtered set. The balance lesson is the reason: a
  figure summed from a paged read is wrong for exactly the customers a pharmacy cares about, and
  wrong quietly;
* a cancelled invoice is counted and NOT spent. It is a fact about the customer, not a sale;
* a return reduces what they spent, and the average is over completed invoices, so a customer
  whose only sale came back reads a net of zero instead of a flattering average;
* the figures the records cannot answer are LISTED with the reason. "We cannot say" is a
  different statement from a blank, and a screen must be able to tell them apart.

Every test states its own data, and each one asserts a number it computed by hand from the rows
it wrote.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, MedicationPackaging
from tests.test_customer_profile import _h
from tests.test_receivables_w2 import _env, branch  # noqa: F401  (fixtures + POS environment)


async def _customer(client: httpx.AsyncClient, csrf: str) -> dict:
    response = await client.post(
        "/api/v1/customers",
        json={
            "name": f"عميل التحليل {uuid.uuid4().hex[:6]}",
            "phone": f"013{uuid.uuid4().int % 10_000_000:08d}",
        },
        headers=_h(csrf),
    )
    assert response.status_code in (200, 201), response.text
    return response.json()["data"]


async def _sale(
    client: httpx.AsyncClient,
    env,
    branch_id: uuid.UUID,
    customer_id: str,
    qty: str,
    method: str = "cash",
) -> dict:
    amount = f"{30 * int(qty)}.00"
    response = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": f"an-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch_id),
            "lines": [
                {
                    "medication_id": env.ids["med_id"],
                    "packaging_id": env.ids["strip_id"],
                    "quantity": qty,
                }
            ],
            "payments": [{"method": method, "amount": amount}],
            "customer_id": customer_id,
        },
    )
    assert response.status_code in (200, 201), response.text
    return response.json()["data"]


async def _invoice_on(
    db_session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    customer_id: uuid.UUID,
    seller: uuid.UUID,
    day: str,
    total: str,
    status: str = "completed",
) -> uuid.UUID:
    """One sale on a given business day, written directly.

    NOT RUNG THROUGH THE POS, and the reason is a constraint rather than convenience:
    forbid_financial_update lets an invoice's created_at move but NOT its business_day, so a sale
    rung today cannot be back-dated into last week. A test that needs three visits on three days
    writes the three invoices, which is what the other customer tests do.
    """
    invoice_id = uuid.uuid4()
    await db_session.execute(
        text(
            "INSERT INTO invoices (id, branch_id, invoice_number, business_day, currency_code, "
            "subtotal, total, payment_method, status, customer_id, created_at, created_by) "
            "VALUES (:id, :b, :n, CAST(:d AS date), 'EGP', :t, :t, 'cash', :status, :c, "
            "        CAST(:d AS date) + time '10:00', :seller)"
        ),
        {
            "id": invoice_id,
            "b": branch_id,
            "n": f"INV-AN-{uuid.uuid4().hex[:10]}",
            "d": dt.date.fromisoformat(day),
            "t": total,
            "status": status,
            "c": customer_id,
            "seller": seller,
        },
    )
    await db_session.execute(
        text(
            "INSERT INTO payments (branch_id, invoice_id, amount, method, created_by) "
            "VALUES (:b, :i, :t, 'cash', :seller)"
        ),
        {"b": branch_id, "i": invoice_id, "t": total, "seller": seller},
    )
    return invoice_id


async def _line_on(
    db_session: AsyncSession,
    *,
    invoice_id: uuid.UUID,
    branch_id: uuid.UUID,
    medication_id: str,
    packaging_id: str,
    qty_smallest: int,
    total: str,
    line_no: int,
) -> None:
    strips = Decimal(qty_smallest) / Decimal(10)
    await db_session.execute(
        text(
            # sold_name is NOT NULL since the sales lane's migration: a sale line records the
            # name it was sold under, so a fixture that writes a line has to write it too.
            "INSERT INTO invoice_items (branch_id, invoice_id, medication_id, packaging_id, "
            "quantity, qty_smallest, unit_price, line_total, unit_cost, line_no, "
            "       unbatched_quantity, sold_name) "
            "VALUES (:b, :i, :m, :p, :q, :qs, :price, :t, 12.50, :ln, :qs, "
            "        (SELECT COALESCE(trade_name_ar, trade_name) FROM medications "
            "         WHERE id = :m))"
        ),
        {
            "b": branch_id,
            "i": invoice_id,
            "m": uuid.UUID(medication_id),
            "p": uuid.UUID(packaging_id),
            "q": strips,
            "qs": qty_smallest,
            "price": Decimal(total) / strips,
            "t": total,
            "ln": line_no,
        },
    )


async def test_the_figures_are_what_the_rows_say(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    customer = await _customer(client, env.csrf)
    seller = (await db_session.execute(text("SELECT id FROM users LIMIT 1"))).scalar_one()

    for index, day in enumerate(("2026-12-01", "2026-12-05", "2026-12-09")):
        invoice_id = await _invoice_on(
            db_session,
            branch_id=branch.id,
            customer_id=uuid.UUID(customer["id"]),
            seller=seller,
            day=day,
            total="60.00",
        )
        await _line_on(
            db_session,
            invoice_id=invoice_id,
            branch_id=branch.id,
            medication_id=env.ids["med_id"],
            packaging_id=env.ids["strip_id"],
            qty_smallest=20,
            total="60.00",
            line_no=index + 1,
        )
    # The cancelled invoice carries its own line: an invoice's subtotal must equal the net of its
    # lines (trg_invoices_subtotal_check), cancelled or not.
    cancelled_id = await _invoice_on(
        db_session,
        branch_id=branch.id,
        customer_id=uuid.UUID(customer["id"]),
        seller=seller,
        day="2026-12-12",
        total="30.00",
        status="cancelled",
    )
    await _line_on(
        db_session,
        invoice_id=cancelled_id,
        branch_id=branch.id,
        medication_id=env.ids["med_id"],
        packaging_id=env.ids["strip_id"],
        qty_smallest=10,
        total="30.00",
        line_no=1,
    )
    await db_session.commit()

    response = await client.get(f"/api/v1/customers/{customer['id']}/analytics")
    assert response.status_code == 200, response.text
    data = response.json()["data"]

    assert data["relationship"]["invoices"] == 3, "the cancelled invoice is not a sale"
    assert data["relationship"]["cancelled_invoices"] == 1
    assert data["relationship"]["visit_days"] == 3
    assert data["relationship"]["average_days_between_visits"] == 4.0
    assert data["spending"]["gross"] == "180.00"
    assert data["spending"]["net"] == "180.00"
    assert data["spending"]["average_invoice"] == "60.00"
    assert data["returns"]["count"] == 0
    top = data["top_medicines_by_value"][0]
    assert top["times_purchased"] == 3
    assert top["value_total"] == "180.00"
    assert top["quantity_smallest_total"] == "60.000"
    assert top["smallest_unit"] == "قرص"
    assert data["rhythm"]["busiest_weekday"]["weekday"] in range(7)
    assert data["rhythm"]["busiest_month"]["month"] == 12


async def test_a_return_reduces_the_net_and_the_average_is_over_sales(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The average divides the NET by the completed invoices, not the gross.

    A customer whose only sale came back must read zero, not the price of the medicine.
    """
    env = await _env(client, db_session, branch)
    customer = await _customer(client, env.csrf)
    sale = await _sale(client, env, branch.id, customer["id"], "2")

    # THE REAL ROUTE, with the condition the owner's rule requires (2026-12-15): a return
    # refunds the money and restocks only what came back sound.
    invoice_id = (
        await db_session.execute(
            text(
                "SELECT id FROM invoices WHERE invoice_number = :n "
                "ORDER BY created_at DESC LIMIT 1"
            ),
            {"n": sale["invoice_number"]},
        )
    ).scalar_one()
    item_id = (
        await db_session.execute(
            text("SELECT id FROM invoice_items WHERE invoice_id = :i LIMIT 1"),
            {"i": invoice_id},
        )
    ).scalar_one()
    returned = await client.post(
        "/api/v1/returns",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": f"ret-{uuid.uuid4().hex}"},
        json={
            "original_invoice_id": str(invoice_id),
            "reason": "العميل غيّر رأيه",
            "refund_method": "cash",
            "lines": [{"invoice_item_id": str(item_id), "quantity": "2", "condition": "sound"}],
        },
    )
    assert returned.status_code in (200, 201), returned.text

    data = (await client.get(f"/api/v1/customers/{customer['id']}/analytics")).json()["data"]
    assert data["spending"]["gross"] == "60.00"
    assert data["returns"]["value"] == "60.00"
    assert data["spending"]["net"] == "0.00"
    assert data["spending"]["average_invoice"] == "0.00"


async def test_the_debt_figures_come_from_the_ledger(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    customer = await _customer(client, env.csrf)
    limit = await client.put(
        f"/api/v1/customers/{customer['id']}/credit-limit",
        json={"credit_limit": "500.00"},
        headers=_h(env.csrf),
    )
    assert limit.status_code in (200, 204), limit.text
    await _sale(client, env, branch.id, customer["id"], "2", method="credit")
    collected = await client.post(
        f"/api/v1/customers/{customer['id']}/collections",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": f"col-{uuid.uuid4().hex}"},
        json={"branch_id": str(branch.id), "amount": "20.00", "method": "cash"},
    )
    assert collected.status_code in (200, 201), collected.text

    data = (await client.get(f"/api/v1/customers/{customer['id']}/analytics")).json()["data"]
    assert data["account"]["credit_charged"] == "60.00"
    assert data["account"]["collected"] == "20.00"
    assert data["account"]["balance"] == "40.00"
    assert data["account"]["payments"] == 1
    assert data["account"]["last_payment_at"] is not None
    # A third of the credit has been collected.
    assert data["account"]["settled_share"] == "33.33"


async def test_what_cannot_be_computed_is_named_rather_than_blank(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """No due date is stored, so punctuality cannot be answered - and the response says so."""
    env = await _env(client, db_session, branch)
    customer = await _customer(client, env.csrf)
    data = (await client.get(f"/api/v1/customers/{customer['id']}/analytics")).json()["data"]
    metrics = {row["metric"]: row["reason"] for row in data["not_computable"]}
    assert "on_time_payment" in metrics
    assert "due date" in metrics["on_time_payment"]
    assert "quantity_ranked_medicines" in metrics
    # A customer with no history answers zeros, not nulls a screen has to guess at.
    assert data["spending"]["gross"] == "0.00"
    assert data["spending"]["average_invoice"] is None
    assert data["relationship"]["invoices"] == 0
    assert data["rhythm"]["busiest_weekday"] is None


async def test_a_cashier_cannot_read_the_analytics(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    from tests.test_customer_profile import _user_with_role

    env = await _env(client, db_session, branch)
    customer = await _customer(client, env.csrf)
    username, password = await _user_with_role(db_session, "cashier")
    login = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert login.status_code == 200, login.text
    response = await client.get(
        f"/api/v1/customers/{customer['id']}/analytics",
        headers={"X-CSRF-Token": login.json()["data"]["csrf_token"]},
    )
    assert response.status_code == 403, response.text


async def test_the_ranking_is_over_everything_not_a_page(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The top list is ordered over EVERY line this customer ever bought.

    THE DEFECT THIS PINS. The profile's medicine history is a page: newest purchase first,
    capped at a hundred rows. The first version of the analytics ranked that page, so for a
    customer with more than a hundred distinct medicines, "top by value" was the top of the
    hundred most recent purchases - and a medicine they spent a fortune on a year ago never
    appeared. The totals were honest and the ranking was not, which is the hardest kind of wrong
    number to notice: it looks like an answer.

    The customer here bought one expensive medicine ONCE, long ago, and 105 cheap ones since.
    A ranking over a page of the newest hundred cannot contain the expensive one.
    """
    env = await _env(client, db_session, branch)
    customer = await _customer(client, env.csrf)
    customer_id = uuid.UUID(customer["id"])
    seller = (await db_session.execute(text("SELECT id FROM users LIMIT 1"))).scalar_one()
    unit_id = (await db_session.execute(text("SELECT id FROM units LIMIT 1"))).scalar_one()

    async def a_medicine(name: str, price: str) -> tuple[uuid.UUID, uuid.UUID]:
        med = Medication(trade_name=name, trade_name_ar=name)
        db_session.add(med)
        await db_session.flush()
        packaging = MedicationPackaging(
            medication_id=med.id,
            level=1,
            unit_id=unit_id,
            name_ar="علبة",
            selling_price=Decimal(price),
            is_sellable=True,
            is_default_sale=True,
            price_source="manual",
        )
        db_session.add(packaging)
        await db_session.flush()
        return med.id, packaging.id

    async def bought(medication_id: uuid.UUID, packaging_id: uuid.UUID, day: str, total: str):
        invoice_id = await _invoice_on(
            db_session,
            branch_id=branch.id,
            customer_id=customer_id,
            seller=seller,
            day=day,
            total=total,
        )
        await _line_on(
            db_session,
            invoice_id=invoice_id,
            branch_id=branch.id,
            medication_id=str(medication_id),
            packaging_id=str(packaging_id),
            qty_smallest=10,
            total=total,
            line_no=1,
        )

    # A UNIQUE SUFFIX, because a medicine's name_key is unique across the whole catalogue and
    # the QA database outlives one run.
    tag = uuid.uuid4().hex[:8]
    expensive_id, expensive_packaging = await a_medicine(f"AnExpensiveOld-{tag}", "900.00")
    await bought(expensive_id, expensive_packaging, "2025-01-05", "900.00")

    created = {str(expensive_id)}
    for index in range(105):
        cheap_id, cheap_packaging = await a_medicine(f"AnCheap-{tag}-{index:03d}", "5.00")
        created.add(str(cheap_id))
        await bought(cheap_id, cheap_packaging, "2026-12-20", "5.00")
    await db_session.commit()

    response = await client.get(
        f"/api/v1/customers/{customer['id']}/analytics", headers=_h(env.csrf)
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]

    by_value = data["top_medicines_by_value"]
    assert len(by_value) == 5
    assert by_value[0]["medication_id"] == str(expensive_id), (
        "the most expensive purchase is missing from the value ranking, which means the ranking "
        "was taken over a page of the newest purchases rather than over everything bought"
    )
    assert by_value[0]["value_total"] == "900.00"
    # The four behind it are cheap medicines this customer actually bought - every row in the
    # ranking is one of their own purchases, not a second query's idea of them.
    assert {row["medication_id"] for row in by_value} <= created
    assert len({row["medication_id"] for row in by_value}) == 5

    # The ranking and the totals read the same rows: 900 + 105 x 5 = 1425 over 106 invoices.
    assert data["spending"]["gross"] == "1425.00"
    assert data["relationship"]["invoices"] == 106
    assert data["currency_code"] == "EGP"
