"""The batch code on every inventory row (his words: «في المخزون المفروض كود التشغيلة يكون ظاهر
دائما»).

The list carried no batch code at all until 2026-12-19: the only place one was drawn was the batches
modal, which is the "behind a panel" state the sentence objects to. `list_inventory` now selects the
batch the till would dispense first, and the three cases below are the ones that decide whether that
sentence is true or merely plausible:

1. two active batches where the earliest-expiry one is NOT the first inserted - a `MIN(id)` or a
"most recent" rule returns the other one and looks right doing it; 2. an active batch with nothing
left to give (`quantity == held_quantity`) - the shelf holds it and the till cannot dispense it, so
the row has no batch code it may name; 3. a batch that is `is_deleted` - a deleted lot is not a
batch code for a row.

Two schema facts, learned from an insert that died before the query ran: `branches` has no `code`
column (it is `name`, `country_code`, `currency_code`), and `medication_batches.purchase_price` is
`NOT NULL` with no default, so every planted batch must supply one.
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, MedicationBatch
from pharmaos_api.services.inventory_service import list_inventory
from pharmaos_api.timeutil import pharmacy_today

FUTURE = pharmacy_today() + dt.timedelta(days=365)
SOONER = pharmacy_today() + dt.timedelta(days=30)


async def _branch(db_session: AsyncSession) -> Branch:
    """A branch of this test's own: `branches` has no `code` column, it is name/country/currency."""
    branch = Branch(
        name=f"فرع اختبار {uuid.uuid4().hex[:6]}",
        country_code="EG",
        currency_code="EGP",
        is_active=True,
        is_deleted=False,
    )
    db_session.add(branch)
    await db_session.flush()
    return branch


async def _med(db_session: AsyncSession, name: str) -> Medication:
    # A UNIQUE NAME PER TEST. `uq_medications_name_key` is real, and a test that assumes a freshly
    # rebuilt database fails on the second run against the same one - which is how it failed the
    # first
    # time it was re-run.
    name = f"{name} {uuid.uuid4().hex[:8]}"
    med = Medication(trade_name=name, trade_name_ar=name, is_deleted=False)
    db_session.add(med)
    await db_session.flush()
    return med


async def _cache_row(db_session: AsyncSession, branch_id: uuid.UUID, med_id: uuid.UUID) -> None:
    """The list reads the derived cache, so a row has to exist for the medication to appear at all."""  # noqa: E501 - string or docstring content that must stay character-for-character; wrapping it would change the value
    from sqlalchemy import text

    await db_session.execute(
        text(
            "INSERT INTO branch_inventory (branch_id, medication_id, cached_quantity) "
            "VALUES (:b, :m, 0) ON CONFLICT (branch_id, medication_id) DO NOTHING"
        ).bindparams(b=branch_id, m=med_id)
    )


def _batch(
    branch_id: uuid.UUID,
    med_id: uuid.UUID,
    number: str,
    expiry: dt.date,
    *,
    quantity: str = "5",
    held: str = "0",
    deleted: bool = False,
) -> MedicationBatch:
    return MedicationBatch(
        branch_id=branch_id,
        medication_id=med_id,
        batch_number=number,
        expiry_date=expiry,
        quantity=Decimal(quantity),
        held_quantity=Decimal(held),
        purchase_price=Decimal("10.00"),
        status="active",
        is_deleted=deleted,
    )


async def test_the_row_names_the_batch_that_expires_first_not_the_one_inserted_first(
    db_session: AsyncSession,
):
    branch = await _branch(db_session)
    med = await _med(db_session, "دواء متأخر")
    await _cache_row(db_session, branch.id, med.id)
    db_session.add(_batch(branch.id, med.id, "INS-FIRST-2027", FUTURE))
    await db_session.flush()
    db_session.add(_batch(branch.id, med.id, "SOONEST-2026", SOONER))
    await db_session.commit()

    rows, _ = await list_inventory(db_session, branch_id=branch.id, search=med.trade_name)
    row = next(r for r in rows if r["medication_id"] == str(med.id))
    assert row["batch_code"] == "SOONEST-2026", row


async def test_a_batch_with_nothing_left_to_give_is_not_a_batch_code(db_session: AsyncSession):
    branch = await _branch(db_session)
    med = await _med(db_session, "دواء نافد")
    await _cache_row(db_session, branch.id, med.id)
    db_session.add(_batch(branch.id, med.id, "SPENT", SOONER, quantity="3", held="3"))
    await db_session.commit()

    rows, _ = await list_inventory(db_session, branch_id=branch.id, search=med.trade_name)
    row = next(r for r in rows if r["medication_id"] == str(med.id))
    # None, not "": the cell has to tell "no batch recorded" from "a batch whose code is blank".
    assert row["batch_code"] is None, row


async def test_a_deleted_batch_is_not_a_batch_code(db_session: AsyncSession):
    branch = await _branch(db_session)
    med = await _med(db_session, "دواء محذوف")
    await _cache_row(db_session, branch.id, med.id)
    db_session.add(_batch(branch.id, med.id, "DELETED-ONE", SOONER, deleted=True))
    await db_session.commit()

    rows, _ = await list_inventory(db_session, branch_id=branch.id, search=med.trade_name)
    row = next(r for r in rows if r["medication_id"] == str(med.id))
    assert row["batch_code"] is None, row


def test_the_response_model_declares_batch_code():
    """A `response_model` STRIPS what it does not declare, so the SQL alone is dead code.

    This is the guard against the shape that no frame can show: the service selected `batch_code`,
    the web type declared it, the fixture (which bypasses the router) rendered codes, and a real
    install would have answered without the field - every row drawing «بدون كود تشغيلة» while every
    check said the column worked.
    """
    from pharmaos_api.routers.inventory import InventoryRowData

    assert "batch_code" in InventoryRowData.model_fields
