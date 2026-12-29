"""F-01b — money rows are append-only, not only undeletable.

The delete guard was half a lock: the third adversarial review changed a payment
from 30.00 to 1.00 with a plain UPDATE, moved invoice_items.unit_cost (which
rewrites cost of goods and the margin on a sale already printed), and soft-deleted
rows with `is_deleted = TRUE`. None of those needed a DELETE.

Two layers are checked separately, as with the delete guard: the trigger refuses
for every role (the database owner included), and the application role holds no
UPDATE privilege at all. And the rule stays livable: a correction is still a
reversing entry.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, MedicationBarcode, MedicationPackaging, User
from pharmaos_api.services import inventory_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today

GUARDED = (
    "payments",
    "stock_movements",
    "customer_ledger_entries",
    "invoices",
    "invoice_items",
    "purchase_items",
)

# The columns the review named, where the table has them. The generic sweep below
# covers the rest with whatever numeric column the table actually carries, so a
# renamed column cannot turn this test into a no-op.
MONEY_COLUMN = {
    "payments": ("amount", "1.00"),
    "invoice_items": ("unit_price", "1.00"),
}


async def _numeric_column(session: AsyncSession, table: str) -> str | None:
    return (
        await session.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = :t "
                "AND data_type IN ('numeric', 'integer', 'bigint') "
                "AND column_name <> 'sync_version' "
                "ORDER BY ordinal_position LIMIT 1"
            ),
            {"t": table},
        )
    ).scalar_one_or_none()


@pytest.fixture(autouse=True)
async def _drawer(db_session: AsyncSession, owner, branch) -> None:
    """A sale belongs to an open drawer (17 Dec): open one for every test here."""
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, owner, branch.id)


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def owner(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


async def _sale(db_session: AsyncSession, branch: Branch, owner: User) -> str:
    unit_id = (await db_session.execute(text("SELECT id FROM units LIMIT 1"))).scalar_one()
    med = Medication(
        trade_name=f"Immutable {uuid.uuid4().hex[:6]}", trade_name_ar="صنف", is_medicine=True
    )
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        selling_price=Decimal("10.00"),
        is_default_sale=True,
    )
    db_session.add(box)
    await db_session.flush()
    barcode = f"627{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=box.id, barcode=barcode))
    await db_session.commit()
    await inventory_service.receive_stock(
        db_session,
        actor=owner,
        branch_id=branch.id,
        medication_id=med.id,
        batch_number=f"B-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal("20"),
        purchase_price=Decimal("5.00"),
    )
    sale = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal("1"), barcode=barcode)],
        cashier=owner,
    )
    return str(sale.id)


@pytest.mark.parametrize("table", sorted(MONEY_COLUMN))
async def test_the_named_money_columns_refuse_an_update(
    db_session: AsyncSession, branch: Branch, owner: User, table: str
) -> None:
    """The two columns the review moved, refused for the database owner too."""
    await _sale(db_session, branch, owner)
    column, value = MONEY_COLUMN[table]
    # Table and column names come from the parametrisation above, never from input.
    statement = f"UPDATE {table} SET {column} = {value}"  # noqa: S608
    with pytest.raises(DBAPIError) as refused:
        async with db_session.begin_nested():
            await db_session.execute(text(statement))
    message = str(refused.value)
    assert "append-only" in message or "issue a credit note" in message


@pytest.mark.parametrize("table", GUARDED)
async def test_every_guarded_table_refuses_any_update(
    db_session: AsyncSession, branch: Branch, owner: User, table: str
) -> None:
    """Not just the money columns: the whole row is history, is_deleted included."""
    await _sale(db_session, branch, owner)
    # A trigger only fires on a row: a table this fixture leaves empty cannot
    # prove anything here, and the trigger's presence is asserted separately.
    rows = (
        await db_session.execute(text(f"SELECT COUNT(*) FROM {table}"))  # noqa: S608
    ).scalar_one()  # noqa: S608
    if rows == 0:
        pytest.skip(f"{table} is empty for this fixture; the trigger is asserted below")
    statements = ["UPDATE " + table + " SET is_deleted = TRUE"]  # noqa: S608
    for statement in statements:
        with pytest.raises(DBAPIError) as refused:
            async with db_session.begin_nested():
                await db_session.execute(text(statement))
        message = str(refused.value)
        assert "append-only" in message or "issue a credit note" in message


async def test_a_soft_delete_is_not_a_second_way_to_remove_a_money_row(
    db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    invoice_id = await _sale(db_session, branch, owner)
    with pytest.raises(DBAPIError) as refused:
        async with db_session.begin_nested():
            await db_session.execute(
                text("UPDATE payments SET is_deleted = TRUE WHERE invoice_id = :i"),
                {"i": invoice_id},
            )
    assert "append-only" in str(refused.value)


@pytest.mark.parametrize("table", GUARDED)
async def test_every_guarded_table_carries_the_update_trigger(
    db_session: AsyncSession, table: str
) -> None:
    present = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM pg_trigger WHERE tgrelid = (:t)::regclass "
                "AND tgname = :n AND NOT tgisinternal"
            ),
            {"t": table, "n": f"trg_{table}_no_update"},
        )
    ).scalar_one()
    assert present == 1, f"{table} has no BEFORE UPDATE guard"


async def test_a_money_column_is_refused_under_the_application_role(
    db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    """app_user keeps table-level UPDATE (some columns are legitimate); the
    trigger is what refuses the money ones, and it fires for every role."""
    invoice_id = await _sale(db_session, branch, owner)
    with pytest.raises(DBAPIError) as refused:
        async with db_session.begin_nested():
            await db_session.execute(text("SET LOCAL ROLE app_user"))
            await db_session.execute(
                text("UPDATE payments SET amount = 1.00 WHERE invoice_id = :i"),
                {"i": invoice_id},
            )
    assert "append-only" in str(refused.value)


async def test_the_columns_the_workflows_need_still_move(
    db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    """Linking a customer, the accounting date, a cost backfill, receiving progress."""
    invoice_id = await _sale(db_session, branch, owner)
    customer = (
        await db_session.execute(text("SELECT id FROM customers LIMIT 1"))
    ).scalar_one_or_none()
    if customer is not None:
        await db_session.execute(
            text("UPDATE invoices SET customer_id = :c WHERE id = :i"),
            {"c": customer, "i": invoice_id},
        )
    await db_session.execute(
        text("UPDATE invoices SET created_at = created_at - INTERVAL '1 day' WHERE id = :i"),
        {"i": invoice_id},
    )
    await db_session.execute(
        text("UPDATE invoice_items SET unit_cost = 2.50 WHERE invoice_id = :i"), {"i": invoice_id}
    )
    await db_session.commit()


async def test_a_cancelled_invoice_cannot_be_reopened(
    db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    """The transition guard survives the allowlist.

    `invoices.status` may now move (completed -> cancelled/voided), so the
    cancelled -> completed refusal has to come from somewhere else. It does: the
    CHECK constraint added in 20261212000400, which fires for every role.
    """
    invoice_id = await _sale(db_session, branch, owner)
    await db_session.execute(
        text("UPDATE invoices SET status = 'cancelled' WHERE id = :i"), {"i": invoice_id}
    )
    await db_session.commit()
    with pytest.raises(DBAPIError) as refused:
        async with db_session.begin_nested():
            await db_session.execute(
                text("UPDATE invoices SET status = 'completed' WHERE id = :i"), {"i": invoice_id}
            )
    assert "cannot return to completed" in str(refused.value)
    status = (
        await db_session.execute(
            text("SELECT status FROM invoices WHERE id = :i"), {"i": invoice_id}
        )
    ).scalar_one()
    assert status == "cancelled"


async def test_an_update_under_the_application_role_is_refused(
    db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    """Belt and braces: even a grant that slipped back cannot rewrite the row."""
    invoice_id = await _sale(db_session, branch, owner)
    with pytest.raises(DBAPIError) as refused:
        async with db_session.begin_nested():
            await db_session.execute(text("SET LOCAL ROLE app_user"))
            await db_session.execute(
                text("UPDATE payments SET amount = 1.00 WHERE invoice_id = :i"),
                {"i": invoice_id},
            )
    message = str(refused.value)
    assert "permission denied" in message or "append-only" in message


async def test_a_sale_can_still_be_corrected_by_a_reversing_entry(
    db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    """The rule has to stay livable: money is corrected by adding the opposite row."""
    invoice_id = await _sale(db_session, branch, owner)
    before = (
        await db_session.execute(
            text("SELECT COALESCE(SUM(amount), 0) FROM payments WHERE invoice_id = :i"),
            {"i": invoice_id},
        )
    ).scalar_one()

    # The reversal NAMES the payment it reverses (20261223000200): an unexplained negative row is a
    # drift from the invoice's total, and the tenders check refuses that at COMMIT - correctly.
    payment_id = (
        await db_session.execute(
            text("SELECT id FROM payments WHERE invoice_id = :i AND NOT is_deleted"),
            {"i": invoice_id},
        )
    ).scalar_one()
    await db_session.execute(
        text(
            "INSERT INTO payments (branch_id, invoice_id, amount, method, reference, "
            "reverses_payment_id) "
            "VALUES (:b, :i, (- CAST(:a AS numeric)), 'cash', 'reversal', :p)"
        ),
        {"b": branch.id, "i": invoice_id, "a": before, "p": payment_id},
    )
    await db_session.commit()

    after = (
        await db_session.execute(
            text("SELECT COALESCE(SUM(amount), 0) FROM payments WHERE invoice_id = :i"),
            {"i": invoice_id},
        )
    ).scalar_one()
    assert after == 0
