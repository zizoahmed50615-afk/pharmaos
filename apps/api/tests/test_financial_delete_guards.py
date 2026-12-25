"""F-01 — money rows cannot be deleted.

The ledgers were protected by convention: the services soft-delete, and nothing
stopped a DELETE from a bug, a migration or a console session. A deleted payment
leaves no hole anyone notices — the invoice still says it was paid, the drawer
still expects the cash, and the day's VAT is short by exactly the row that
vanished.

These tests check the two layers separately: the trigger refuses for every role
(the database owner included), and the application role has no DELETE privilege at
all. And they check the thing that makes the rule livable: a correction still
works, as a reversing entry.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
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
    from sqlalchemy import select

    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


async def _sale(db_session: AsyncSession, branch: Branch, owner: User) -> str:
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


@pytest.mark.parametrize("table", GUARDED)
async def test_the_database_owner_cannot_delete_a_money_row(
    owner_session: AsyncSession, table: str
) -> None:
    """The trigger fires for every role — the owner is not a back door.

    OWNER CONNECTION, deliberately (2026-12-21): the claim is that the TRIGGER
    refuses even for the role that owns the table. On app_user the missing
    DELETE grant refuses first, so the trigger is never reached and the test
    would prove a weaker thing than it says. The owner connection is the only
    one where this claim can be tested at all.

    Run inside a nested transaction so the refusal does not poison the fixture's
    session: the statement is rolled back to the savepoint, the test continues.
    """
    # The table name comes from the parametrisation above, never from input.
    statement = "DELETE FROM " + table  # noqa: S608
    # A BEFORE DELETE trigger only fires on a row; an empty table proves nothing
    # here (the trigger's existence is covered by the truncate/privilege tests).
    # Table name comes from the parametrisation above, never from input.
    count_sql = "SELECT COUNT(*) FROM " + table  # noqa: S608
    rows = (await owner_session.execute(text(count_sql))).scalar_one()
    if rows == 0:
        pytest.skip(f"{table} is empty for this fixture")
    with pytest.raises(DBAPIError) as refused:
        async with owner_session.begin_nested():
            await owner_session.execute(text(statement))
    # invoice_items has carried its own refusal since the sale ledger landed
    # ("its lines are final, issue a credit note"); the rest speak the new one.
    message = str(refused.value)
    assert "append-only" in message or "issue a credit note" in message


async def test_the_application_role_has_no_delete_privilege(
    db_session: AsyncSession,
) -> None:
    """Even without the trigger, app_user cannot ask."""
    for table in GUARDED:
        granted = (
            await db_session.execute(
                text("""
                    SELECT has_table_privilege('app_user', :t, 'DELETE') AS can_delete
                    """),
                {"t": table},
            )
        ).scalar_one()
        assert granted is False, f"app_user still holds DELETE on {table}"


async def test_a_sale_can_still_be_corrected_by_a_reversing_entry(
    db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    """The rule has to be livable: money is corrected by adding the opposite row."""
    invoice_id = await _sale(db_session, branch, owner)

    before = (
        await db_session.execute(
            text("SELECT COALESCE(SUM(amount), 0) FROM payments WHERE invoice_id = :i"),
            {"i": invoice_id},
        )
    ).scalar_one()

    # The correction: a negative payment on the same invoice that NAMES the payment it reverses
    # (20261223000200), which is what a reversal is. Without the name the row would be an
    # unexplained drift from the invoice's total, and the tenders check refuses that at COMMIT.
    payment_id = (
        await db_session.execute(
            text("SELECT id FROM payments WHERE invoice_id = :i AND NOT is_deleted"),
            {"i": invoice_id},
        )
    ).scalar_one()
    await db_session.execute(
        text("""
            INSERT INTO payments
                (branch_id, invoice_id, method, amount, created_by, updated_by,
                 reverses_payment_id)
            VALUES (:b, :i, 'cash', -10.00, :u, :u, :p)
            """),
        {"b": branch.id, "i": invoice_id, "u": owner.id, "p": payment_id},
    )
    await db_session.commit()

    after = (
        await db_session.execute(
            text("SELECT COALESCE(SUM(amount), 0) FROM payments WHERE invoice_id = :i"),
            {"i": invoice_id},
        )
    ).scalar_one()
    assert Decimal(str(after)) == Decimal(str(before)) - Decimal("10.00")

    # And the original row is still there, saying what happened.
    rows = (
        await db_session.execute(
            text("SELECT COUNT(*) FROM payments WHERE invoice_id = :i"), {"i": invoice_id}
        )
    ).scalar_one()
    assert rows == 2


async def test_soft_delete_is_not_a_second_way_to_remove_a_row(
    db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    """F-01b reversed the earlier reading.

    This test used to assert that `is_deleted = TRUE` still worked — "voiding a
    payment stays possible". The third review showed why that is the same door
    with a different handle: a voided payment disappears from every total without
    a reversing entry, so the ledger stops saying what happened. The correction is
    a new opposite row, and the row itself never changes.
    """
    invoice_id = await _sale(db_session, branch, owner)
    with pytest.raises(DBAPIError):
        async with db_session.begin_nested():
            await db_session.execute(
                text("UPDATE payments SET is_deleted = TRUE WHERE invoice_id = :i"),
                {"i": invoice_id},
            )


@pytest.mark.parametrize("table", GUARDED)
async def test_the_database_owner_cannot_truncate_a_money_ledger(
    owner_session: AsyncSession, table: str
) -> None:
    """TRUNCATE walks past row triggers: it needs a statement-level one.

    One statement would empty a ledger with no row rule ever firing, and the
    owner is the role that can do it — the exact silent erasure the guard exists
    to stop.

    OWNER CONNECTION, deliberately (2026-12-21): app_user holds no TRUNCATE
    grant, so on the serving role the privilege refuses before the statement
    trigger is reached. The claim is about the trigger for the role that can
    truncate, and only the owner connection tests it.
    """
    statement = "TRUNCATE TABLE " + table + " CASCADE"  # noqa: S608 — fixed list
    with pytest.raises(DBAPIError) as refused:
        async with owner_session.begin_nested():
            await owner_session.execute(text(statement))
    assert "append-only" in str(refused.value)


async def test_the_application_role_has_no_truncate_privilege(
    db_session: AsyncSession,
) -> None:
    for table in GUARDED:
        granted = (
            await db_session.execute(
                text("SELECT has_table_privilege('app_user', :t, 'TRUNCATE') AS can_truncate"),
                {"t": table},
            )
        ).scalar_one()
        assert granted is False, f"app_user still holds TRUNCATE on {table}"


async def test_a_tender_drift_with_no_reversal_is_still_refused(
    db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    """The amendment did not widen the hole.

    20261223000200 let a reversal be accounted against the payment it names. Money that lands on an
    invoice with nothing saying what it answers must still be refused at COMMIT, with the same
    message, or the change would have been a relaxation dressed as a correction.
    """
    invoice_id = await _sale(db_session, branch, owner)

    with pytest.raises(DBAPIError) as refused:
        await db_session.execute(
            text(
                "INSERT INTO payments "
                "(branch_id, invoice_id, method, amount, created_by, updated_by) "
                "VALUES (:b, :i, 'cash', 5.00, :u, :u)"
            ),
            {"b": branch.id, "i": invoice_id, "u": owner.id},
        )
        await db_session.commit()
    assert "tender rows sum to 15.00" in str(refused.value), str(refused.value)
    await db_session.rollback()
