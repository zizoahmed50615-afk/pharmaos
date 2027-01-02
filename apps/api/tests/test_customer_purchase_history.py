"""What this person bought, named as it was sold.

Two claims, and they are separate:

* THE LINE'S SOLD NAME WINS. invoice_items.sold_name is written by the SALE path (the sales
  lane's 20261223000800, not in this tree at ba6dbd8) as exactly what the receipt printed.
  These tests stand in for that writer by setting the column after a real sale, then renaming
  the catalogue row: the customer's history must still answer with the name that was sold.
  When the sales patch lands the write becomes real and these tests do not change - what they
  prove is the READ, which is this patch's job.
* THE HISTORY IS AGGREGATED PER MEDICINE, IN A UNIT THAT ADDS UP. "Has he had this before,
  how many times, and did it come back" is the question a pharmacist asks, and the invoice
  list cannot answer it. Quantities are summed in smallest units because sold-level
  quantities are not additive: one box plus two strips is not three of anything.

The last test is the honest half: a line written before the snapshot column existed has no
snapshot, and the read must SAY so rather than passing today's catalogue name off as the name
on the receipt.
"""

import uuid

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from tests.test_customer_profile import _h  # noqa: F401  (shared header helper)
from tests.test_receivables_w2 import _env, branch  # noqa: F401  (fixtures + POS environment)

SOLD_AR_NAME = "دواء نقطة البيع"


async def _customer(client: httpx.AsyncClient, csrf: str, phone: str) -> dict:
    response = await client.post(
        "/api/v1/customers",
        json={"name": f"عميل التاريخ {uuid.uuid4().hex[:6]}", "phone": phone},
        headers=_h(csrf),
    )
    assert response.status_code in (200, 201), response.text
    return response.json()["data"]


async def _sell(client: httpx.AsyncClient, env, branch_id: uuid.UUID, customer_id: str, qty: str):
    """Ring a real sale through the POS route.

    THE PATH IS /pos/sale, SINGULAR. tests/test_wave2_money_paths.py posts to /pos/sales and
    asserts the answer is >= 400, so it has been passing on a 404 for a path that does not
    exist - a check that cannot fail for the reason it names. Worth its own line in the report;
    not fixed here, because changing another file's test is not this patch.
    """
    response = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": f"hist-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch_id),
            "lines": [
                {
                    "medication_id": env.ids["med_id"],
                    "packaging_id": env.ids["strip_id"],
                    "quantity": qty,
                }
            ],
            "payments": [{"method": "cash", "amount": str(30 * int(qty)) + ".00"}],
            "customer_id": customer_id,
        },
    )
    assert response.status_code in (200, 201), response.text
    return response.json()["data"]


async def test_a_renamed_medicine_does_not_rewrite_what_the_customer_bought(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The sold name wins over the catalogue, and the catalogue is renamed afterwards.

    THE LINE IS INSERTED, NOT SOLD, and that is not laziness. invoice_items is append-only at
    the database level: forbid_financial_update lets a completed line move only bookkeeping
    columns and unit_cost, so a sold-name column CANNOT be filled in after the sale - it has to
    be written at INSERT by the sale path, which is the sales lane's 20261223000800 and not in
    this tree. This test therefore states the read against a line written the way that patch
    will write it, and the moment the sales patch lands the only change here is that a real
    sale produces the same row.
    """
    env = await _env(client, db_session, branch)
    customer = await _customer(client, env.csrf, f"0155{uuid.uuid4().int % 10_000_000:07d}")
    seller = (await db_session.execute(text("SELECT id FROM users LIMIT 1"))).scalar_one()
    invoice_id = uuid.uuid4()
    await db_session.execute(
        text(
            "INSERT INTO invoices (id, branch_id, invoice_number, business_day, currency_code, "
            "subtotal, total, payment_method, customer_id, created_at, created_by) "
            "VALUES (:id, :branch, :number, CURRENT_DATE, 'EGP', 60.00, 60.00, 'cash', "
            "        :customer, NOW(), :seller)"
        ),
        {
            "id": invoice_id,
            "branch": branch.id,
            "number": f"INV-SOLD-{uuid.uuid4().hex[:8]}",
            "customer": uuid.UUID(customer["id"]),
            "seller": seller,
        },
    )
    await db_session.execute(
        text(
            "INSERT INTO payments (branch_id, invoice_id, amount, method, created_by) "
            "VALUES (:branch, :invoice, 60.00, 'cash', :seller)"
        ),
        {"branch": branch.id, "invoice": invoice_id, "seller": seller},
    )
    await db_session.execute(
        text(
            "INSERT INTO invoice_items (branch_id, invoice_id, medication_id, packaging_id, "
            "quantity, qty_smallest, unit_price, line_total, unit_cost, line_no, "
            "       unbatched_quantity, sold_name) "
            "VALUES (:branch, :invoice, :med, :pkg, 2, 20, 30.00, 60.00, 12.50, 1, 20, :sold)"
        ),
        {
            "branch": branch.id,
            "invoice": invoice_id,
            "med": uuid.UUID(env.ids["med_id"]),
            "pkg": uuid.UUID(env.ids["strip_id"]),
            "sold": SOLD_AR_NAME,
        },
    )
    await db_session.commit()

    # The pharmacy corrects the catalogue after the sale.
    await db_session.execute(
        text("UPDATE medications SET trade_name_ar = :n, strength = :s WHERE id = :m"),
        {"n": "اسم بعد التصحيح", "s": "999mg", "m": uuid.UUID(env.ids["med_id"])},
    )
    await db_session.commit()

    profile = (await client.get(f"/api/v1/customers/{customer['id']}/profile")).json()["data"]
    line = profile["invoices"][0]["lines"][0]
    assert line["name"] == SOLD_AR_NAME, "the history was rewritten by a catalogue rename"
    assert line["as_sold"] is True
    assert line["unit"] == "شريط"
    assert line["quantity"] == "2.000"
    assert line["returned_quantity"] == "0.000"
    # Strength and form have no sold column of their own: the sales lane freezes the NAME, and
    # these two fall back to the catalogue. Asserted as the documented rule, not pretended away.
    assert line["strength"] == "999mg"


async def test_the_medicine_history_answers_per_medicine_in_a_unit_that_adds_up(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Two strips now and one strip later is 30 tablets, not "3" of two different pack sizes."""
    env = await _env(client, db_session, branch)
    customer = await _customer(client, env.csrf, f"0156{uuid.uuid4().int % 10_000_000:07d}")
    await _sell(client, env, branch.id, customer["id"], "2")
    await _sell(client, env, branch.id, customer["id"], "1")

    response = await client.get(f"/api/v1/customers/{customer['id']}/medications")
    assert response.status_code == 200, response.text
    rows = response.json()["data"]
    assert len(rows) == 1
    row = rows[0]
    assert row["medication_id"] == env.ids["med_id"]
    assert row["name"] == SOLD_AR_NAME
    # 2 strips + 1 strip = 30 tablets: make_pos_med's strip is 10 tablets.
    assert row["quantity_smallest_total"] == "30.000"
    assert row["smallest_unit"] == "قرص"
    assert row["times_purchased"] == 2
    assert row["value_total"] == "90.00"
    assert row["returned_smallest_total"] == "0"
    # Both lines were rung up by the sale path, which records the name it sold under
    # (20261223000800), so every line behind this row knows its sold name.
    assert row["as_sold"] is True


async def test_a_line_written_before_the_snapshot_says_it_is_not_as_sold(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The honest answer for old rows: the catalogue's name, marked as not the sold one.

    Backfilling the snapshot from today's catalogue would have made every old line claim to
    know a name it never recorded, which is worse than saying so.

    20261223000800 adds the column and backfills it, and it makes the column NOT NULL only
    when the backfill left nothing unnamed - a device with rows whose medication is gone keeps
    a nullable column and takes the migration's warning path instead of failing to migrate.
    That device is the one this test speaks for, so it reproduces that schema state and puts
    the constraint back before it returns. Asserting a shape the migrated column forbids would
    be a test of a row that cannot exist.
    """
    env = await _env(client, db_session, branch)
    await db_session.execute(text("ALTER TABLE invoice_items ALTER COLUMN sold_name DROP NOT NULL"))
    await db_session.commit()
    invoice_id = uuid.uuid4()
    try:
        customer = await _customer(client, env.csrf, f"0157{uuid.uuid4().int % 10_000_000:07d}")
        seller = uuid.UUID(env.ids.get("seller_id", "")) if env.ids.get("seller_id") else None
        if seller is None:
            seller = (await db_session.execute(text("SELECT id FROM users LIMIT 1"))).scalar_one()
        await db_session.execute(
            text(
                "INSERT INTO invoices (id, branch_id, invoice_number, business_day, currency_code, "
                "subtotal, total, payment_method, customer_id, created_at, created_by) "
                "VALUES (:id, :branch, :number, CURRENT_DATE, 'EGP', 30.00, 30.00, 'cash', "
                "        :customer, NOW(), :seller)"
            ),
            {
                "id": invoice_id,
                "branch": branch.id,
                "number": f"INV-OLD-{uuid.uuid4().hex[:8]}",
                "customer": uuid.UUID(customer["id"]),
                "seller": seller,
            },
        )
        await db_session.execute(
            text(
                "INSERT INTO payments (branch_id, invoice_id, amount, method, created_by) "
                "VALUES (:branch, :invoice, 30.00, 'cash', :seller)"
            ),
            {"branch": branch.id, "invoice": invoice_id, "seller": seller},
        )
        # No sold_name: this is a line from before the column existed.
        await db_session.execute(
            text(
                "INSERT INTO invoice_items (branch_id, invoice_id, medication_id, packaging_id, "
                "quantity, qty_smallest, unit_price, line_total, unit_cost, line_no, "
                "       unbatched_quantity) "
                "VALUES (:branch, :invoice, :med, :pkg, 1, 10, 30.00, 30.00, 12.50, 1, 10)"
            ),
            {
                "branch": branch.id,
                "invoice": invoice_id,
                "med": uuid.UUID(env.ids["med_id"]),
                "pkg": uuid.UUID(env.ids["strip_id"]),
            },
        )
        await db_session.commit()

        profile = (await client.get(f"/api/v1/customers/{customer['id']}/profile")).json()["data"]
        line = profile["invoices"][0]["lines"][0]
        assert line["as_sold"] is False, "a line with no snapshot claimed to know its sold name"
        assert line["name"] == SOLD_AR_NAME  # the catalogue's name, which is all that is left
    finally:
        # Give the row the name the backfill would have given it, then restore the constraint
        # the migration sets when nothing is left unnamed. The money-row guard freezes every
        # column of a sale line, so the backfill's own trick is used: triggers off for the
        # one statement, on immediately after.
        await db_session.execute(text("ALTER TABLE invoice_items DISABLE TRIGGER USER"))
        await db_session.execute(
            text(
                "UPDATE invoice_items ii "
                "   SET sold_name = COALESCE(NULLIF(btrim(m.trade_name_ar), ''), m.trade_name) "
                "  FROM medications m "
                " WHERE m.id = ii.medication_id AND ii.invoice_id = :inv AND ii.sold_name IS NULL"
            ),
            {"inv": invoice_id},
        )
        await db_session.execute(text("ALTER TABLE invoice_items ENABLE TRIGGER USER"))
        await db_session.execute(
            text("ALTER TABLE invoice_items ALTER COLUMN sold_name SET NOT NULL")
        )
        await db_session.commit()


async def test_a_cashier_cannot_read_the_medicine_history(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """customers.history.view is the pharmacist's and the manager's, not the queue's."""
    from tests.test_customer_profile import _user_with_role

    env = await _env(client, db_session, branch)
    customer = await _customer(client, env.csrf, f"0158{uuid.uuid4().int % 10_000_000:07d}")
    username, password = await _user_with_role(db_session, "cashier")
    login = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert login.status_code == 200, login.text
    cashier_csrf = login.json()["data"]["csrf_token"]
    response = await client.get(
        f"/api/v1/customers/{customer['id']}/medications",
        headers={"X-CSRF-Token": cashier_csrf},
    )
    assert response.status_code == 403, response.text
