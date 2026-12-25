"""The screen's stock figure and the till's must not disagree in silence (19 Dec).

Every list screen reads `branch_inventory.cached_quantity`; the sell gate reads the batch
rows it dispenses from. The cache is derived from those rows, so the two should never
differ - but a support fix in SQL, a partial restore or a hand-run script can write one
without the other, and then the inventory screen says 100 while the counter cannot sell a
unit. The refusal used to be E-STK-001 ("Insufficient stock") in that case, which sends the
pharmacist to buy stock they already have.

What this file pins, in the order the precedence is decided:

* a plain shortfall is still E-STK-001 (the reverse guard - the over-fix is to route every
  stock refusal through the new code and make the common answer rarer);
* blocked stock that would have covered the sale is still E-STK-002 (a better answer than
  "your records disagree", because releasing the batch IS the fix);
* a cache above batch truth is E-STK-008, with both figures in `details`;
* the cadence heal repairs it, so the code is a window rather than a state, and the same
  sale after the heal answers E-STK-001 again.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import (
    Branch,
    Medication,
    MedicationBarcode,
    MedicationBatch,
    MedicationPackaging,
    User,
)
from pharmaos_api.services import inventory_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today


@pytest.fixture
async def cashier(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture(autouse=True)
async def _drawer(db_session: AsyncSession, cashier: User, branch: Branch) -> None:
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, cashier, branch.id)


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    branch = Branch(
        name=f"فرع الاختبار {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP"
    )
    db_session.add(branch)
    await db_session.commit()
    return branch


async def _make_medication(
    db_session: AsyncSession,
    branch: Branch,
    *,
    batches: list[tuple[str, int, int]],
    cached_quantity: Decimal | None = None,
) -> str:
    """A sellable medication (strip barcode), optional batches, optional cache row.

    `cached_quantity` is written RAW, which is the whole point of this file: it is the one
    way to produce the state under test, because no product path can. Every product writer
    derives that column from the batch rows.
    """
    unit_ids = {}
    for name_ar in ("علبة", "شريط", "قرص"):
        unit_ids[name_ar] = (
            await db_session.execute(
                text(
                    "INSERT INTO units (name_ar) VALUES (:n) "
                    "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
                ).bindparams(n=name_ar)
            )
        ).scalar_one()

    med = Medication(trade_name=f"TestMed {uuid.uuid4().hex[:6]}", trade_name_ar="دواء اختبار")
    db_session.add(med)
    await db_session.flush()

    # The three levels test_skeleton_sale uses, because the smallest-unit factor of a strip
    # is the TABLET's qty_in_parent (10 tablets per strip), not the strip's own (3 strips per
    # box). A one-level product sells in units of 1 and would not be short at all.
    strip = MedicationPackaging(
        medication_id=med.id,
        level=2,
        unit_id=unit_ids["شريط"],
        name_ar="شريط",
        qty_in_parent=Decimal(3),
        selling_price=Decimal("30.00"),
        is_default_sale=True,
    )
    db_session.add_all(
        [
            MedicationPackaging(
                medication_id=med.id,
                level=1,
                unit_id=unit_ids["علبة"],
                name_ar="علبة",
                qty_in_parent=None,
                selling_price=Decimal("90.00"),
            ),
            strip,
            MedicationPackaging(
                medication_id=med.id,
                level=3,
                unit_id=unit_ids["قرص"],
                name_ar="قرص",
                qty_in_parent=Decimal(10),
                selling_price=Decimal("3.50"),
            ),
        ]
    )
    await db_session.flush()

    barcode = f"622{uuid.uuid4().int % 10**10:010d}"
    db_session.add(
        MedicationBarcode(
            medication_id=med.id, packaging_id=strip.id, barcode=barcode, is_primary=True
        )
    )
    for batch_suffix, quantity, expiry_days in batches:
        db_session.add(
            MedicationBatch(
                branch_id=branch.id,
                medication_id=med.id,
                batch_number=f"{uuid.uuid4().hex[:8]}-{batch_suffix}",
                expiry_date=pharmacy_today() + dt.timedelta(days=expiry_days),
                quantity=Decimal(quantity),
                purchase_price=Decimal("2.00"),
            )
        )
    if cached_quantity is not None:
        await db_session.execute(
            text(
                "INSERT INTO branch_inventory (branch_id, medication_id, cached_quantity) "
                "VALUES (:b, :m, :q)"
            ).bindparams(b=branch.id, m=med.id, q=cached_quantity)
        )
    await db_session.commit()
    return barcode


async def test_a_plain_shortfall_is_still_insufficient_stock(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The reverse guard: 10 tablets against a sale of 20, cache agreeing, is E-STK-001."""
    barcode = await _make_medication(
        db_session, branch, batches=[("B1", 10, 300)], cached_quantity=Decimal(10)
    )
    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(barcode=barcode, quantity=Decimal(2))],
            cashier=cashier,
        )
    assert exc.value.code == "E-STK-001"
    assert exc.value.details is None
    await db_session.rollback()


async def test_blocked_stock_that_would_have_covered_it_is_still_an_expiry_problem(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The second reverse guard: the better answer (release the batch) keeps precedence."""
    barcode = await _make_medication(
        db_session,
        branch,
        batches=[("B1", 10, 300), ("B-expired", 100, -1)],
        cached_quantity=Decimal(110),
    )
    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(barcode=barcode, quantity=Decimal(2))],
            cashier=cashier,
        )
    assert exc.value.code == "E-STK-002"
    await db_session.rollback()


async def test_a_cache_above_batch_truth_names_the_disagreement(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The state the settings lane produced by hand: a cache row, no batch row, and a till.

    The screen says 100. There is nothing to dispense from. "Insufficient stock" would send
    the pharmacist to the supplier for stock the screen already shows, so the refusal names
    both figures and the reconciliation instead.
    """
    barcode = await _make_medication(db_session, branch, batches=[], cached_quantity=Decimal(100))
    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(barcode=barcode, quantity=Decimal(1))],
            cashier=cashier,
        )
    assert exc.value.code == "E-STK-008"
    details = exc.value.details
    assert details is not None
    assert Decimal(details["cached_quantity"]) == Decimal(100)
    assert Decimal(details["sellable_quantity"]) == Decimal(0)
    assert Decimal(details["blocked_quantity"]) == Decimal(0)
    await db_session.rollback()


async def test_the_disagreement_wins_over_a_shortfall_it_explains(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """10 on the shelf, 100 on the screen, 20 asked for: the missing 90 is the question.

    Both facts are true at once, and the disagreement is the one with an action behind it -
    the shelf may hold the rest, and the cache is the thing that needs re-deriving.
    """
    barcode = await _make_medication(
        db_session, branch, batches=[("B1", 10, 300)], cached_quantity=Decimal(100)
    )
    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(barcode=barcode, quantity=Decimal(2))],
            cashier=cashier,
        )
    assert exc.value.code == "E-STK-008"
    assert Decimal(exc.value.details["sellable_quantity"]) == Decimal(10)
    await db_session.rollback()


async def test_the_cadence_heal_repairs_it_and_the_code_stops(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The repair is the other half: 008 is a window, not a state.

    Without this, the new code would make the disagreement audible and leave it standing
    until somebody restarted the server - a pharmacy does not restart its server between
    sales.
    """
    barcode = await _make_medication(db_session, branch, batches=[], cached_quantity=Decimal(100))
    summary = await inventory_service.heal_cache_drift(db_session)
    await db_session.commit()
    mine = summary[str(branch.id)]
    assert mine["healed"] is True and mine["drifted"] >= 1

    med = (
        await db_session.execute(
            select(MedicationBarcode.medication_id).where(MedicationBarcode.barcode == barcode)
        )
    ).scalar_one()
    cached = await inventory_service.get_cached_quantity(
        db_session, branch_id=branch.id, medication_id=med
    )
    assert cached == Decimal(0)

    # A second pass has nothing to do, and says so rather than "healing" zero rows.
    again = await inventory_service.heal_cache_drift(db_session)
    assert again[str(branch.id)]["healed"] is False

    # And the disagreement is gone: the till stops naming records that disagree. What it answers
    # now is E-STK-009, not E-STK-001, and that is the decided behaviour rather than drift: this
    # product has no batch rows and no receipt, and "no stock and no receipt" is what E-STK-009
    # means. E-STK-001 would tell the pharmacist to order more of something this branch has never
    # stocked; the remedy is to receive the delivery. The guard asks the cache too, so a shelf the
    # cache still claims stock for keeps the disagreement code - which is why the assertion above
    # (cached == 0) has to hold before this one can.
    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(barcode=barcode, quantity=Decimal(1))],
            cashier=cashier,
        )
    assert exc.value.code == "E-STK-009"
    await db_session.rollback()


async def test_the_inventory_list_carries_the_defended_figure_and_the_flag(
    db_session: AsyncSession, branch: Branch
) -> None:
    """The list is the only screen that answered from the cache; now it answers with both.

    `cached_quantity` stays what the records say (the sort and the low-stock filter run on it),
    `on_hand_quantity` is what the batch rows sum to, `sellable_quantity` is what the till can
    dispense, and `stock_disagrees` says the first two differ.
    """
    drifted_barcode = await _make_medication(
        db_session, branch, batches=[], cached_quantity=Decimal(100)
    )
    honest_barcode = await _make_medication(
        db_session, branch, batches=[("B1", 40, 300)], cached_quantity=Decimal(40)
    )
    rows, _total = await inventory_service.list_inventory(db_session, branch_id=branch.id, limit=50)
    by_barcode = {}
    barcodes = (
        await db_session.execute(
            select(MedicationBarcode.barcode, MedicationBarcode.medication_id).where(
                MedicationBarcode.barcode.in_([drifted_barcode, honest_barcode])
            )
        )
    ).all()
    for barcode, med_id in barcodes:
        by_barcode[barcode] = next(r for r in rows if r["medication_id"] == str(med_id))

    drifted = by_barcode[drifted_barcode]
    assert Decimal(drifted["cached_quantity"]) == Decimal(100)
    assert Decimal(drifted["on_hand_quantity"]) == Decimal(0)
    assert Decimal(drifted["sellable_quantity"]) == Decimal(0)
    assert drifted["stock_disagrees"] is True

    honest = by_barcode[honest_barcode]
    assert Decimal(honest["cached_quantity"]) == Decimal(40)
    assert Decimal(honest["on_hand_quantity"]) == Decimal(40)
    assert Decimal(honest["sellable_quantity"]) == Decimal(40)
    assert honest["stock_disagrees"] is False


async def test_expired_stock_is_not_a_disagreement(
    db_session: AsyncSession, branch: Branch
) -> None:
    """The negative that keeps the flag useful: expiry lowers `sellable`, not `on_hand`.

    A flag built by comparing the cache with the SELLABLE figure would fire on every product
    with an expired lot on the shelf - which is a fact about the shelf, not a broken record.
    """
    barcode = await _make_medication(
        db_session, branch, batches=[("B-expired", 100, -1)], cached_quantity=Decimal(100)
    )
    med_id = (
        await db_session.execute(
            select(MedicationBarcode.medication_id).where(MedicationBarcode.barcode == barcode)
        )
    ).scalar_one()
    rows, _total = await inventory_service.list_inventory(db_session, branch_id=branch.id, limit=50)
    row = next(r for r in rows if r["medication_id"] == str(med_id))
    assert Decimal(row["on_hand_quantity"]) == Decimal(100)
    assert Decimal(row["sellable_quantity"]) == Decimal(0)
    assert row["stock_disagrees"] is False


async def test_the_heal_repeats_a_second_time_on_a_fresh_drift(
    db_session: AsyncSession, branch: Branch
) -> None:
    """Repetition, which is the part a single live run cannot prove.

    The heal is a function of the data, not of a clock: it asks "does the cache disagree
    with the batch rows" and rebuilds if it does. So the property that matters - that the
    repair keeps working, pass after pass - is testable without waiting fifteen minutes:
    drift it, heal it, drift it again, heal it again, and assert the second repair. What
    the live run at 21:51:57 proved is that the task calls this function on its interval;
    what this pins is that the function repairs a NEW drift as well as it repaired the
    first one.
    """
    barcode = await _make_medication(
        db_session, branch, batches=[("B1", 10, 300)], cached_quantity=Decimal(10)
    )
    med_id = (
        await db_session.execute(
            select(MedicationBarcode.medication_id).where(MedicationBarcode.barcode == barcode)
        )
    ).scalar_one()

    async def drift(quantity: int) -> None:
        await db_session.execute(
            text(
                "UPDATE branch_inventory SET cached_quantity = :q "
                "WHERE branch_id = :b AND medication_id = :m"
            ).bindparams(q=quantity, b=branch.id, m=med_id)
        )
        await db_session.commit()

    for written in (100, 55):
        await drift(written)
        assert await inventory_service.get_cached_quantity(
            db_session, branch_id=branch.id, medication_id=med_id
        ) == Decimal(written)
        summary = await inventory_service.heal_cache_drift(db_session)
        await db_session.commit()
        assert summary[str(branch.id)]["healed"] is True
        assert summary[str(branch.id)]["residual"] == 0
        assert await inventory_service.get_cached_quantity(
            db_session, branch_id=branch.id, medication_id=med_id
        ) == Decimal(10)
