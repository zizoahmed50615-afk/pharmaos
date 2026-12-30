"""Plan ٣.٦ — the money tables that had no immunity, now have it.

Measured on the migrated database before this change: `payments`, `stock_movements`,
`customer_ledger_entries`, `invoices`, `invoice_items`, `purchase_items` and `expenses` carried
the family's two triggers, and four money tables carried neither:

    supplier_ledger_entries, returns, return_items, cash_sessions

`expenses` had the triggers but not the privilege half (20261212000300 granted `app_user` DELETE
on every table and only six ledgers got it revoked), so its gap was a grant.

`cash_movements` is the sixth name in the migration and was never a gap:
`trg_cash_movements_immutable` (20261209000100) has refused UPDATE and DELETE since the drawer was
built. It is in this test anyway, because a lock nobody asserts is a lock a later migration can drop
unnoticed.

WHAT IS ASSERTED, table by table: an UPDATE of a money column raises, a DELETE raises, and the
least-privilege application role no longer holds DELETE on any of the five. The triggers fire for
every role including the owner, which is why these run as the owner and still fail.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    Branch,
    CashSession,
    InvoiceItem,
    Medication,
    MedicationBarcode,
    MedicationPackaging,
    Supplier,
    User,
)
from pharmaos_api.services import (
    cashier_service,
    expense_service,
    inventory_service,
    return_service,
    sales_service,
)
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer

#: table -> a column that is money, i.e. one an UPDATE must never move.
MONEY_COLUMN = {
    "supplier_ledger_entries": "amount",
    "returns": "total",
    "return_items": "line_total",
    "cash_sessions": "opening_float",
    "expenses": "amount",
    # Already locked at 20261209000100 (trg_cash_movements_immutable); asserted here so the
    # pre-existing lock cannot be dropped quietly. `direction = 'out'` writes a negative amount,
    # so an UPDATE would turn a safe drop into a deposit.
    "cash_movements": "amount",
}


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع ح {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def drawer_row(db_session: AsyncSession, actor: User, branch: Branch) -> uuid.UUID:
    session = await open_drawer(db_session, actor, branch.id)
    return session.id  # type: ignore[attr-defined]


async def _one_row_of_each(
    db_session: AsyncSession, branch: Branch, actor: User, drawer_id: uuid.UUID
) -> dict[str, uuid.UUID]:
    """A real row in every guarded table, built the way the product builds it."""
    unit_id = (await db_session.execute(text("SELECT id FROM units LIMIT 1"))).scalar_one()
    med = Medication(
        trade_name=f"Guard {uuid.uuid4().hex[:6]}", trade_name_ar="صنف", is_medicine=True
    )
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        selling_price=Decimal("25.00"),
        is_default_sale=True,
    )
    db_session.add(box)
    await db_session.flush()
    barcode = f"629{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=box.id, barcode=barcode))
    await db_session.commit()
    await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=med.id,
        batch_number=f"B-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=400),
        quantity=Decimal("10"),
        purchase_price=Decimal("10.00"),
    )
    sale = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(barcode=barcode, quantity=Decimal("2"))],
        cashier=actor,
    )
    await db_session.commit()
    item = (
        (await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == sale.id)))
        .scalars()
        .first()
    )
    assert item is not None
    credit = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=sale.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal("1"), condition="sound"
            )
        ],
        refund_method="cash",
    )
    await db_session.commit()
    return_item_id = (
        await db_session.execute(
            text("SELECT id FROM return_items WHERE return_id = :r LIMIT 1"), {"r": credit.id}
        )
    ).scalar_one()

    supplier = Supplier(name=f"موزع {uuid.uuid4().hex[:6]}")
    db_session.add(supplier)
    await db_session.flush()
    ledger_id = (
        await db_session.execute(
            text("""
                INSERT INTO supplier_ledger_entries
                    (branch_id, supplier_id, entry_type, amount, business_day, note)
                VALUES (:b, :s, 'opening_balance', 500.00, :d, 'رصيد افتتاحي')
                RETURNING id
                """),
            {"b": branch.id, "s": supplier.id, "d": pharmacy_today()},
        )
    ).scalar_one()

    category = await expense_service.create_category(
        db_session, actor=actor, name_ar=f"فئة {uuid.uuid4().hex[:6]}"
    )
    expense = await expense_service.create_expense(
        db_session,
        actor=actor,
        branch_id=branch.id,
        expense_category_id=category.id,
        amount=Decimal("40.00"),
        expense_date=pharmacy_today(),
        payment_method="card",
    )
    await db_session.commit()

    drawer = await db_session.get(CashSession, drawer_id)
    assert drawer is not None
    movement = await cashier_service.record_movement(
        db_session,
        actor=actor,
        cash_session=drawer,
        direction="in",
        amount=Decimal("100.00"),
        reason_code="float_topup",
        note=None,
    )
    await db_session.commit()

    return {
        "cash_movements": movement.id,
        "supplier_ledger_entries": ledger_id,
        "returns": credit.id,
        "return_items": return_item_id,
        "cash_sessions": drawer_id,
        "expenses": expense.id,
    }


async def test_no_role_can_update_or_delete_a_row_in_any_of_the_six(
    db_session: AsyncSession, branch: Branch, actor: User, drawer_row: uuid.UUID
) -> None:
    ids = await _one_row_of_each(db_session, branch, actor, drawer_row)

    for table, row_id in ids.items():
        column = MONEY_COLUMN[table]
        with pytest.raises(DBAPIError) as refused_update:
            async with db_session.begin_nested():
                await db_session.execute(
                    text(f"UPDATE {table} SET {column} = {column} + 1 WHERE id = :i"),  # noqa: S608
                    {"i": row_id},
                )
        assert "append-only" in str(refused_update.value), f"{table} accepted an UPDATE"

        with pytest.raises(DBAPIError) as refused_delete:
            async with db_session.begin_nested():
                await db_session.execute(
                    text(f"DELETE FROM {table} WHERE id = :i"),  # noqa: S608
                    {"i": row_id},
                )
        assert "append-only" in str(refused_delete.value), f"{table} accepted a DELETE"


async def test_the_application_role_can_no_longer_delete_any_of_the_six(
    db_session: AsyncSession,
) -> None:
    """The second layer: a compromised application credential cannot even ask."""
    grants = (
        await db_session.execute(
            text("""
                SELECT table_name, privilege_type
                FROM information_schema.role_table_grants
                WHERE grantee = 'app_user'
                  AND table_name = ANY(:tables)
                  AND privilege_type IN ('DELETE')
                """),
            {"tables": list(MONEY_COLUMN)},
        )
    ).all()
    assert grants == [], f"app_user still holds DELETE on {grants}"
