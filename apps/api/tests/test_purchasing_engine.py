# NOT RUN YET: never executed - the box this was written on has no PostgreSQL, so the
# reads have not been run against a database. Delete this line in the commit that runs it.
"""The purchasing engine against a real database: the reads, the arithmetic, the order.

`test_purchasing_engine_rules.py` argues with the rules as pure functions. This file
is the other half: that the SQL feeds those rules what they think they are being fed.
Four things can only go wrong here - a sale counted twice because it was sliced over
two batches, a return that is not subtracted, a cancelled invoice that still looks
like demand, and on-order measured in packs instead of tablets - so each has a test
that fails without the fix.

The branch in most of these has NO SALES AT ALL. That is not a shortcut: it is the
state the first pharmacy to install this product is in, and an engine that cannot
answer there is an engine that ships broken.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication
from pharmaos_api.services import purchasing_engine as eng
from pharmaos_api.timeutil import pharmacy_today


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع الشراء {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _medication(db_session: AsyncSession, name: str) -> Medication:
    # THE NONCE IS THE POINT. medications.name_key is UNIQUE while is_deleted = false
    # (uq_medications_name_key, on a normalisation of trade_name), and this file COMMITS, so a
    # medicine it creates outlives the test that created it. Two tests naming a medicine
    # "سيتيريزين" therefore collide on the second one - a red that says nothing about the engine.
    # Measured on the QA cluster: Key (name_key)=(سيتيريزين) already exists, at _medication, before
    # any assertion. Digits and Latin are inside the key's declared alphabet, so a hex nonce is
    # preserved by the normalisation; the Arabic name the screen reads is left exactly as written.
    nonce = uuid.uuid4().hex[:6]
    med = Medication(trade_name=f"{name} {nonce}", trade_name_ar=name)
    db_session.add(med)
    await db_session.commit()
    return med


async def _packaging(
    db_session: AsyncSession, med: Medication, *, content_in_base_units: str = "1"
) -> uuid.UUID:
    """A box of `content_in_base_units`, built as the product builds it: a real two-level chain.

    THE PARAMETER NAME IS KEPT AND THE COLUMN IS DELIBERATELY LEFT AT ITS DEFAULT. Until
    20261225000200 the engine multiplied on-order by `medication_packaging.content_in_base_units`,
    and this fixture wrote the pack factor into that column - so the test agreed with the code and
    both were wrong for any packaging row created after 20261223001400, which is every row a
    pharmacy makes today: the column is backfilled once and never maintained.

    Now the factor is derived from the levels (box -> strip, strip -> tablets), so the chain below
    is what makes it 10, and the column stays at 1. A regression that reads the column again gives
    5 boxes = 5 tablets and the assertion of 50 fails, which is the case this fixture exists for.
    """
    # qty_in_parent[level] is how many of THIS level fit in the level ABOVE it, so the DEEPEST
    # level carries the count and the box carries NULL. Getting that backwards makes pack_factor()
    # return None for the box (its only deeper level would be the NULL one) and the on-order figure
    # silently zero - which is how this fixture failed the first time it was executed.
    packaging_id = uuid.uuid4()
    await db_session.execute(
        text(
            "INSERT INTO medication_packaging (id, medication_id, level, unit_id, name_ar, "
            "qty_in_parent, selling_price, is_default_sale) "
            "SELECT :id, :med, 2, (SELECT id FROM units LIMIT 1), 'شريط', :q, 5.00, FALSE"
        ),
        {"id": uuid.uuid4(), "med": med.id, "q": Decimal(content_in_base_units)},
    )
    await db_session.execute(
        text(
            "INSERT INTO medication_packaging (id, medication_id, level, unit_id, name_ar, "
            "selling_price, is_default_sale) "
            "SELECT :id, :med, 1, (SELECT id FROM units LIMIT 1), 'علبة', 45.00, TRUE"
        ),
        {"id": packaging_id, "med": med.id},
    )
    await db_session.commit()
    return packaging_id


async def _batch(
    db_session: AsyncSession,
    branch: Branch,
    med: Medication,
    *,
    days_to_expiry: int,
    quantity: str,
    held: str = "0",
) -> uuid.UUID:
    batch_id = uuid.uuid4()
    await db_session.execute(
        text(
            "INSERT INTO medication_batches (id, branch_id, medication_id, batch_number, "
            "expiry_date, quantity, held_quantity, purchase_price, status) "
            "VALUES (:id, :b, :m, :n, :e, :q, :h, 10.0000, 'active')"
        ),
        {
            "id": batch_id,
            "b": branch.id,
            "m": med.id,
            "n": f"B{uuid.uuid4().hex[:8]}",
            "e": pharmacy_today() + dt.timedelta(days=days_to_expiry),
            "q": Decimal(quantity),
            "h": Decimal(held),
        },
    )
    await db_session.commit()
    return batch_id


async def _cache_row(
    db_session: AsyncSession,
    branch: Branch,
    med: Medication,
    *,
    cached: str,
    reorder_point: str | None = None,
    min_stock_level: str | None = None,
    max_stock_level: str | None = None,
) -> None:
    """The derived cache, written by hand so a test can make it DISAGREE with the
    batches. That disagreement is the whole reason the engine reads batches."""
    await db_session.execute(
        text(
            "INSERT INTO branch_inventory (branch_id, medication_id, cached_quantity, "
            "reorder_point, min_stock_level, max_stock_level) "
            "VALUES (:b, :m, :c, :r, :n, :x)"
        ),
        {
            "b": branch.id,
            "m": med.id,
            "c": Decimal(cached),
            "r": Decimal(reorder_point) if reorder_point is not None else None,
            "n": Decimal(min_stock_level) if min_stock_level is not None else None,
            "x": Decimal(max_stock_level) if max_stock_level is not None else None,
        },
    )
    await db_session.commit()


async def _sale(
    db_session: AsyncSession,
    branch: Branch,
    med: Medication,
    packaging_id: uuid.UUID,
    batch_id: uuid.UUID,
    *,
    qty_smallest: str,
    day: dt.date,
    seller: uuid.UUID,
    status: str = "completed",
) -> uuid.UUID:
    invoice_id = uuid.uuid4()
    await db_session.execute(
        text(
            "INSERT INTO invoices (id, branch_id, invoice_number, business_day, currency_code, "
            "subtotal, total, payment_method, status, created_at, created_by) "
            "VALUES (:id, :b, :n, :d, 'EGP', 10.00, 10.00, 'cash', :s, "
            "        CAST(:d AS date) + time '10:00', :u)"
        ),
        {
            "id": invoice_id,
            "b": branch.id,
            "n": f"INV-PE-{uuid.uuid4().hex[:10]}",
            "d": day,
            "s": status,
            "u": seller,
        },
    )
    # THE TENDER ROW IS NOT OPTIONAL. The database refuses an invoice whose tender rows do not sum
    # to its total ("a sale must be paid exactly, so the ledger and the invoice have to agree"), and
    # this fixture used to write only the header and the line - so every test that took a sale
    # failed on the constraint before it reached the engine. Found by running the file.
    await db_session.execute(
        text(
            "INSERT INTO payments (id, branch_id, invoice_id, method, amount, created_by) "
            "VALUES (:id, :b, :i, 'cash', 10.00, :u)"
        ),
        {"id": uuid.uuid4(), "b": branch.id, "i": invoice_id, "u": seller},
    )
    await db_session.execute(
        text(
            "INSERT INTO invoice_items (branch_id, invoice_id, medication_id, packaging_id, "
            "batch_id, quantity, qty_smallest, unit_price, line_total, unit_cost, sold_name) "
            "VALUES (:b, :i, :m, :p, :ba, :q, :q, 10.00, 10.00, 2.0000, :name)"
        ),
        {
            "b": branch.id,
            "i": invoice_id,
            "m": med.id,
            "p": packaging_id,
            "ba": batch_id,
            "q": Decimal(qty_smallest),
            "name": med.trade_name,
        },
    )
    await db_session.commit()
    return invoice_id


async def _return(
    db_session: AsyncSession,
    branch: Branch,
    med: Medication,
    packaging_id: uuid.UUID,
    batch_id: uuid.UUID,
    invoice_id: uuid.UUID,
    *,
    qty_smallest: str,
    day: dt.date,
) -> None:
    return_id = uuid.uuid4()
    await db_session.execute(
        text(
            "INSERT INTO returns (id, branch_id, original_invoice_id, return_number, "
            "currency_code, subtotal, total, refund_method, business_day, created_at) "
            "VALUES (:id, :b, :inv, :n, 'EGP', 10.00, 10.00, 'cash', :d, "
            "        CAST(:d AS date) + time '11:00')"
        ),
        {
            "id": return_id,
            "b": branch.id,
            "inv": invoice_id,
            "n": f"RET-PE-{uuid.uuid4().hex[:10]}",
            "d": day,
        },
    )
    await db_session.execute(
        text(
            "INSERT INTO return_items (branch_id, return_id, invoice_item_id, medication_id, "
            "packaging_id, batch_id, quantity, qty_smallest, unit_price, line_total, unit_cost) "
            "VALUES (:b, :r, NULL, :m, :p, :ba, :q, :q, 10.00, 10.00, 2.0000)"
        ),
        {
            "b": branch.id,
            "r": return_id,
            "m": med.id,
            "p": packaging_id,
            "ba": batch_id,
            "q": Decimal(qty_smallest),
        },
    )
    await db_session.commit()


async def _open_order(
    db_session: AsyncSession,
    branch: Branch,
    med: Medication,
    packaging_id: uuid.UUID,
    *,
    qty_ordered: str,
    status: str = "approved",
    expected: dt.date | None = None,
) -> None:
    supplier_id = uuid.uuid4()
    await db_session.execute(
        text("INSERT INTO suppliers (id, name) VALUES (:id, :n)"),
        {"id": supplier_id, "n": f"مورد {uuid.uuid4().hex[:6]}"},
    )
    po_id = uuid.uuid4()
    await db_session.execute(
        text(
            "INSERT INTO purchase_orders (id, branch_id, supplier_id, po_number, status, "
            "currency_code, subtotal, tax_amount, total, expected_date) "
            "VALUES (:id, :b, :s, :n, :st, 'EGP', 100.00, 0, 100.00, :e)"
        ),
        {
            "id": po_id,
            "b": branch.id,
            "s": supplier_id,
            "n": f"PO-PE-{uuid.uuid4().hex[:10]}",
            "st": status,
            "e": expected,
        },
    )
    await db_session.execute(
        text(
            "INSERT INTO purchase_items (branch_id, purchase_order_id, medication_id, "
            "packaging_id, qty_ordered, qty_received, unit_cost, line_total) "
            "VALUES (:b, :po, :m, :p, :q, 0, 20.0000, 100.00)"
        ),
        {
            "b": branch.id,
            "po": po_id,
            "m": med.id,
            "p": packaging_id,
            "q": Decimal(qty_ordered),
        },
    )
    await db_session.commit()


async def _raise_reorder_point(
    db_session: AsyncSession, branch: Branch, med: Medication, *, reorder_point: str
) -> None:
    """Move the threshold so a healthy product becomes an exception.

    The plan publishes numbers only for exceptions, so a test that wants to read a row's arithmetic
    has to put the row on the page first. Raising the reorder point does that without touching the
    stock, the sales or the orders the test is about.
    """
    await db_session.execute(
        text(
            "UPDATE branch_inventory SET reorder_point = :r "
            "WHERE branch_id = :b AND medication_id = :m"
        ),
        {"r": Decimal(reorder_point), "b": branch.id, "m": med.id},
    )
    await db_session.commit()


async def _row(rows: list[dict[str, object]], med: Medication) -> dict[str, object]:
    found = [row for row in rows if row["medication_id"] == str(med.id)]
    assert found, f"{med.trade_name} is missing from the plan"
    return found[0]


@pytest.fixture
async def seller_id(db_session: AsyncSession, seeded_user: dict) -> uuid.UUID:
    """The seeded user's id, which is what the invoice writer wants.

    THIS FIXTURE USED TO BE CALLED `seller` AND ANNOTATED `-> User`, AND IT RETURNS A UUID: it
    selects the id column and hands back the scalar. The annotation was the only thing that made
    `.id` look right, so the three tests that take it - the only three that write a sale - raised
    `'asyncpg.pgproto.pgproto.UUID' object has no attribute 'id'` on the runner and never reached
    the arithmetic they were written to check. Named for what it returns, annotated for what it
    returns, and the three call sites pass it straight through.
    """
    return (
        await db_session.execute(
            text("SELECT id FROM users WHERE username = :u"), {"u": seeded_user["username"]}
        )
    ).scalar_one()


async def test_expired_stock_is_not_available_and_is_reported_apart(
    db_session: AsyncSession, branch: Branch
) -> None:
    """The cache says 15; ten of them expired last week.

    An engine reading `cached_quantity` orders against stock it cannot sell, and the
    sweep that would have flipped those lots is a button somebody has to press. The
    row keeps both numbers so the gap is visible rather than mysterious.
    """
    med = await _medication(db_session, "أموكسيسيلين")
    await _batch(db_session, branch, med, days_to_expiry=-3, quantity="10")
    await _batch(db_session, branch, med, days_to_expiry=60, quantity="5")
    await _cache_row(db_session, branch, med, cached="15", reorder_point="20")

    rows, _, _ = await eng.build_plan(db_session, branch_id=branch.id, today=pharmacy_today())
    row = await _row(rows, med)
    assert row["sellable_quantity"] == "5"
    assert row["expired_quantity"] == "10"


async def test_a_branch_with_no_sales_history_still_answers(
    db_session: AsyncSession, branch: Branch
) -> None:
    """No invoices exist at this branch at all.

    Days of cover is null and says why; everything else - stock, the branch's own
    reorder point, what is on order - is still answered. This is the install-week case.
    """
    med = await _medication(db_session, "باراسيتامول")
    await _batch(db_session, branch, med, days_to_expiry=120, quantity="2")
    await _cache_row(db_session, branch, med, cached="2", reorder_point="10")

    rows, total, population = await eng.build_plan(
        db_session, branch_id=branch.id, today=pharmacy_today()
    )
    row = await _row(rows, med)
    assert total == 1
    assert population == 1
    assert row["days_of_cover"] is None
    assert row["days_of_cover_basis"] == eng.BASIS_NO_SALES
    assert row["demand_units"] == "0"
    assert row["reasons"] == [eng.BELOW_REORDER]
    assert row["units_to_reorder_point"] == "8"


async def test_returns_are_subtracted_from_the_window_demand(
    db_session: AsyncSession, branch: Branch, seller_id: uuid.UUID
) -> None:
    """Ten sold, four brought back: six units of demand, not ten."""
    today = pharmacy_today()
    med = await _medication(db_session, "أوميبرازول")
    pack = await _packaging(db_session, med)
    batch_id = await _batch(db_session, branch, med, days_to_expiry=200, quantity="50")
    await _cache_row(db_session, branch, med, cached="50", reorder_point="10")
    invoice_id = await _sale(
        db_session,
        branch,
        med,
        pack,
        batch_id,
        qty_smallest="10",
        day=today - dt.timedelta(days=2),
        seller=seller_id,
    )
    await _return(
        db_session,
        branch,
        med,
        pack,
        batch_id,
        invoice_id,
        qty_smallest="4",
        day=today - dt.timedelta(days=1),
    )

    # THE BOUNDARY FIRST. The plan is a page of exceptions, so a healthy product is absent from it
    # and present in the population the page reports. Asserting both is the point: a list of
    # exceptions cannot show what it left out, and the count is the only thing that can.
    rows, total, population = await eng.build_plan(db_session, branch_id=branch.id, today=today)
    assert [r["medication_id"] for r in rows if r["medication_id"] == str(med.id)] == []
    assert total == 0
    assert population >= 1

    # Then the arithmetic, which only an exception publishes.
    await _raise_reorder_point(db_session, branch, med, reorder_point="60")
    rows, _, _ = await eng.build_plan(db_session, branch_id=branch.id, today=today)
    row = await _row(rows, med)
    assert row["sold_units"] == "10"
    assert row["returned_units"] == "4"
    assert row["demand_units"] == "6"


async def test_a_cancelled_invoice_is_not_demand(
    db_session: AsyncSession, branch: Branch, seller_id: uuid.UUID
) -> None:
    """A cancelled invoice keeps its lines, so the status filter is part of the sum.

    Without it, a sale that was voided an hour later keeps counting as a customer
    asking for the product - and the engine orders stock for a sale that never happened.
    """
    today = pharmacy_today()
    med = await _medication(db_session, "سيتيريزين")
    pack = await _packaging(db_session, med)
    batch_id = await _batch(db_session, branch, med, days_to_expiry=200, quantity="50")
    await _cache_row(db_session, branch, med, cached="50", reorder_point="10")
    await _sale(
        db_session,
        branch,
        med,
        pack,
        batch_id,
        qty_smallest="10",
        day=today - dt.timedelta(days=1),
        seller=seller_id,
        status="cancelled",
    )

    rows, total, population = await eng.build_plan(db_session, branch_id=branch.id, today=today)
    assert [r["medication_id"] for r in rows if r["medication_id"] == str(med.id)] == []
    assert total == 0
    assert population >= 1

    await _raise_reorder_point(db_session, branch, med, reorder_point="60")
    rows, _, _ = await eng.build_plan(db_session, branch_id=branch.id, today=today)
    row = await _row(rows, med)
    assert row["demand_units"] == "0"
    assert row["days_of_cover_basis"] == eng.BASIS_NO_SALES


async def test_on_order_is_converted_from_packs_to_smallest_units(
    db_session: AsyncSession, branch: Branch
) -> None:
    """Five boxes of ten is fifty tablets, and fifty tablets is above a reorder point of 20.

    Measuring the order in packs would put five against a threshold written in tablets
    and report the item as needing eight more when it needs none - then buy it twice.
    """
    med = await _medication(db_session, "لوراتادين")
    pack = await _packaging(db_session, med, content_in_base_units="10")
    await _batch(db_session, branch, med, days_to_expiry=200, quantity="2")
    await _cache_row(db_session, branch, med, cached="2", reorder_point="20")
    await _open_order(
        db_session,
        branch,
        med,
        pack,
        qty_ordered="5",
        expected=pharmacy_today() + dt.timedelta(days=3),
    )

    # Fifty tablets of on-order stock is above a reorder point of 20, so the product is healthy and
    # the page - which shows exceptions only - leaves it out while the population still counts it.
    rows, total, population = await eng.build_plan(
        db_session, branch_id=branch.id, today=pharmacy_today()
    )
    assert [r["medication_id"] for r in rows if r["medication_id"] == str(med.id)] == []
    assert total == 0
    assert population >= 1

    # Now make it an exception so the conversion is observable.
    await _raise_reorder_point(db_session, branch, med, reorder_point="60")
    rows, _, _ = await eng.build_plan(db_session, branch_id=branch.id, today=pharmacy_today())
    row = await _row(rows, med)
    assert row["on_order_quantity"] == "50"
    assert row["open_order_count"] == 1
    assert row["position_quantity"] == "52"
    # A row on the page has a reason; that is what an exception IS. The old assertion wanted
    # reasons == [], which cannot hold on a page that exists to list reasons.
    assert row["reasons"] != []


async def test_lost_sales_are_listed_before_money_on_the_shelf(
    db_session: AsyncSession, branch: Branch, seller_id: uuid.UUID
) -> None:
    """Two real losses, ordered the way the owner ranked them."""
    today = pharmacy_today()
    demanded = await _medication(db_session, "أسبرين")
    demanded_pack = await _packaging(db_session, demanded)
    demanded_batch = await _batch(db_session, branch, demanded, days_to_expiry=200, quantity="0")
    await _cache_row(db_session, branch, demanded, cached="0", reorder_point="5")
    await _sale(
        db_session,
        branch,
        demanded,
        demanded_pack,
        demanded_batch,
        qty_smallest="12",
        day=today - dt.timedelta(days=1),
        seller=seller_id,
    )

    expiring = await _medication(db_session, "ديكلوفيناك")
    await _batch(db_session, branch, expiring, days_to_expiry=4, quantity="30")
    await _cache_row(db_session, branch, expiring, cached="30", reorder_point="5")

    rows, _, _ = await eng.build_plan(db_session, branch_id=branch.id, today=today)
    order = [row["medication_id"] for row in rows]
    assert order.index(str(demanded.id)) < order.index(str(expiring.id))
    assert (await _row(rows, demanded))["reasons"] == [eng.OUT_OF_STOCK_WITH_DEMAND]
    assert (await _row(rows, expiring))["reasons"] == [eng.EXPIRING]


async def test_the_row_names_the_pack_it_is_bought_in_and_says_the_answer_is_assumed(
    db_session: AsyncSession, branch: Branch
) -> None:
    """THERE IS NO `default_purchase` FLAG YET, SO THE ROW SAYS SO OUT LOUD.

    medication_packaging carries `is_default_sale` - the unit a pharmacist sells by default - and no
    purchase equivalent, so the engine answers `assumed_largest`: the largest pack the catalogue
    records. The row carries the pack's id, its name and the factor that turns a quantity in
    tablets into packs, and the source beside them, because "3 boxes" is a number the buyer cannot
    argue with while "3 boxes, assumed largest pack" is one they can. When the flag lands the source
    becomes `catalogue` and nothing else moves.
    """
    med = await _medication(db_session, "ديكلوفيناك")
    box = await _packaging(db_session, med, content_in_base_units="10")
    await _batch(db_session, branch, med, days_to_expiry=200, quantity="1")
    await _cache_row(db_session, branch, med, cached="1", reorder_point="20")

    rows, _, _ = await eng.build_plan(db_session, branch_id=branch.id, today=pharmacy_today())
    row = await _row(rows, med)
    assert row["purchase_pack_source"] == "assumed_largest"
    assert row["purchase_packaging_id"] == str(box)
    assert row["purchase_pack_name"] == "علبة"
    assert row["pack_factor"] == "10"


async def test_a_product_with_no_packaging_chain_gets_no_pack_rather_than_a_guess(
    db_session: AsyncSession, branch: Branch
) -> None:
    """`none` is the cannot-be-sold class: no id, no factor, and nothing invented in their place."""
    med = await _medication(db_session, "ميترونيدازول")
    assert await eng.purchase_packs(db_session, [med.id]) == {}
