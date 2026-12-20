"""M12 walking-skeleton verification: scan -> sale (FEFO, atomic) -> receipt bytes.

Covers the CLAUDE.md inventory rules: batches as the only truth, movements for
every change, smallest-unit storage, FEFO order, blocked-batch protection, and
crash atomicity (nothing persists on failure)."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import (
    Branch,
    Invoice,
    InvoiceItem,
    Medication,
    MedicationBarcode,
    MedicationBatch,
    MedicationPackaging,
    OversellVariance,
    StockMovement,
    User,
)
from pharmaos_api.services import sales_service
from pharmaos_api.services.sales_service import SaleLine


@pytest.fixture
async def cashier(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture(autouse=True)
async def _drawer(db_session: AsyncSession, cashier: User, branch: Branch) -> None:
    """A sale belongs to an open drawer (17 Dec): open one for every test here."""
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
    db_session: AsyncSession, branch: Branch, *, batches: list[tuple[str, int, int]]
) -> tuple[str, str]:
    """Create a med with box/strip/tablet levels + a STRIP-level barcode + batches.

    batches: list of (batch_suffix, tablets_quantity, expiry_days_from_now).
    Batch numbers are namespaced per test run ("{uid}-{suffix}") because the
    shared test DB accumulates rows across tests.
    Returns (barcode, uid) — query batches as f"{uid}-{suffix}".
    """
    uid = uuid.uuid4().hex[:8]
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
    for batch_suffix, tablets, expiry_days in batches:
        db_session.add(
            MedicationBatch(
                branch_id=branch.id,
                medication_id=med.id,
                batch_number=f"{uid}-{batch_suffix}",
                expiry_date=dt.date.today() + dt.timedelta(days=expiry_days),
                quantity=Decimal(tablets),
                purchase_price=Decimal("2.00"),
            )
        )
    await db_session.commit()
    return barcode, uid


async def test_scan_returns_default_level_fast(db_session: AsyncSession, branch: Branch) -> None:
    barcode, uid = await _make_medication(db_session, branch, batches=[("B1", 100, 300)])
    result = await sales_service.resolve_barcode(db_session, barcode)
    assert result.packaging_name_ar == "شريط" and result.level == 2
    assert result.selling_price == Decimal("30.00")
    # The < 50ms scan target is guaranteed structurally by the exact-match
    # barcode index (test_query_plans.py asserts the plan) and verified on the
    # device (docs/pilot-checklist.md) — not via a wall-clock assert on
    # shared/variable CI, which produces false failures.


async def test_sale_deducts_fefo_and_writes_ledger(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    # Nearest expiry (B-near, 25 tablets) must be consumed before B-far.
    barcode, uid = await _make_medication(
        db_session, branch, batches=[("B-far", 100, 365), ("B-near", 25, 30)]
    )
    # 2 strips = 20 tablets -> all from B-near.
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(barcode=barcode, quantity=Decimal(2))],
        cashier=cashier,
    )
    assert invoice.total == Decimal("60.00") and invoice.currency_code == "EGP"
    assert invoice.invoice_number.startswith("INV-")

    near = (
        await db_session.execute(
            select(MedicationBatch).where(MedicationBatch.batch_number == f"{uid}-B-near")
        )
    ).scalar_one()
    far = (
        await db_session.execute(
            select(MedicationBatch).where(MedicationBatch.batch_number == f"{uid}-B-far")
        )
    ).scalar_one()
    assert near.quantity == Decimal(5) and far.quantity == Decimal(100)  # FEFO ✓

    # Ledger: one sale_out movement of -20 referencing the invoice.
    movements = (
        (
            await db_session.execute(
                select(StockMovement).where(StockMovement.reference_id == invoice.id)
            )
        )
        .scalars()
        .all()
    )
    assert [m.movement_type for m in movements] == ["sale_out"]
    assert movements[0].quantity_delta == Decimal(-20)


async def test_sale_splits_across_batches_fefo(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    barcode, uid = await _make_medication(
        db_session, branch, batches=[("B-near", 15, 30), ("B-far", 100, 365)]
    )
    # 3 strips = 30 tablets -> 15 from B-near + 15 from B-far (two item slices).
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(barcode=barcode, quantity=Decimal(3))],
        cashier=cashier,
    )
    items = (
        (await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id)))
        .scalars()
        .all()
    )
    assert len(items) == 2
    assert sorted(i.qty_smallest for i in items) == [Decimal(15), Decimal(15)]
    assert sum(i.line_total for i in items) == invoice.subtotal == Decimal("90.00")

    near = (
        await db_session.execute(
            select(MedicationBatch).where(MedicationBatch.batch_number == f"{uid}-B-near")
        )
    ).scalar_one()
    assert near.quantity == 0 and near.status == "depleted"


async def test_insufficient_stock_persists_nothing(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    barcode, uid = await _make_medication(db_session, branch, batches=[("B1", 10, 300)])
    invoices_before = (await db_session.execute(select(func.count(Invoice.id)))).scalar_one()
    movements_before = (await db_session.execute(select(func.count(StockMovement.id)))).scalar_one()

    with pytest.raises(ApiError) as exc:
        # 2 strips = 20 tablets > 10 available
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(barcode=barcode, quantity=Decimal(2))],
            cashier=cashier,
        )
    assert exc.value.code == "E-STK-001"
    await db_session.rollback()

    # ATOMICITY: no invoice, no movement, and the batch is untouched.
    assert (
        await db_session.execute(select(func.count(Invoice.id)))
    ).scalar_one() == invoices_before
    assert (
        await db_session.execute(select(func.count(StockMovement.id)))
    ).scalar_one() == movements_before
    batch = (
        await db_session.execute(
            select(MedicationBatch).where(MedicationBatch.batch_number == f"{uid}-B1")
        )
    ).scalar_one()
    assert batch.quantity == Decimal(10)


async def test_blocked_batches_never_sell(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    # Only stock: one QUARANTINED batch and one EXPIRED batch -> E-STK-002.
    barcode, uid = await _make_medication(
        db_session, branch, batches=[("B-quar", 100, 300), ("B-expired", 100, -1)]
    )
    quar = (
        await db_session.execute(
            select(MedicationBatch).where(MedicationBatch.batch_number == f"{uid}-B-quar")
        )
    ).scalar_one()
    quar.status = "quarantined"
    await db_session.commit()

    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(barcode=barcode, quantity=Decimal(1))],
            cashier=cashier,
        )
    assert exc.value.code == "E-STK-002"  # rule 18: never sell from a non-active batch
    await db_session.rollback()


async def test_shortfall_is_a_quantity_problem_when_blocked_stock_would_not_have_covered_it(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """480 against 126 with one expired batch on the shelf is a SHORTAGE, not an expiry.

    The code used to ask "does a blocked batch exist anywhere for this medicine" and answer
    E-STK-002 whenever one did, so a pure quantity shortfall was reported to the pharmacist as
    an expiry problem - a different diagnosis and a different screen. The question is whether
    the blocked stock would have COVERED the sale: 10 valid + 2 expired = 12 against 20 asked,
    so no amount of releasing or replacing it fills the order, and the answer is E-STK-001.
    """
    barcode, _uid = await _make_medication(
        db_session, branch, batches=[("B1", 10, 300), ("B-short", 2, -1)]
    )
    with pytest.raises(ApiError) as exc:
        # 2 strips = 20 tablets against 10 valid and 2 expired.
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(barcode=barcode, quantity=Decimal(2))],
            cashier=cashier,
        )
    assert exc.value.code == "E-STK-001"
    await db_session.rollback()


async def test_blocked_stock_that_would_have_covered_the_sale_is_an_expiry_problem(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The other side of the same test, and the precedence when both are true.

    10 valid, 100 expired and 5 quarantined: the sale of 20 fits inside what the blocked
    stock holds, so releasing or replacing it is the fix and E-STK-002 is the answer - even
    though the valid quantity alone is short as well. Precedence is decided here rather than
    left to the order the two checks happen to run in.
    """
    barcode, uid = await _make_medication(
        db_session, branch, batches=[("B1", 10, 300), ("B-expired", 100, -1), ("B-quar", 5, 300)]
    )
    quar = (
        await db_session.execute(
            select(MedicationBatch).where(MedicationBatch.batch_number == f"{uid}-B-quar")
        )
    ).scalar_one()
    quar.status = "quarantined"
    await db_session.commit()

    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(barcode=barcode, quantity=Decimal(2))],
            cashier=cashier,
        )
    assert exc.value.code == "E-STK-002"
    await db_session.rollback()


async def test_acknowledged_oversell_sells_what_the_shelf_cannot_cover(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """A sale the shelf cannot cover, acknowledged: the variance is the whole point.

    48 strips is 480 tablets against 126 on the shelf. The invoice carries 480 - what left the
    counter and what the customer paid - the stock row goes to zero and never negative, the 126
    are allocated FEFO across the batch, the 354 that came from nowhere are one row with no
    batch, and the variance records 354 at the last known batch cost.

    The two figures that must agree: the unbatched item's unit_cost and the variance's
    unit_cost are the same number, and neither is zero. The P&L reads the first and the margin
    report reads it too, so a zero there would silently turn 354 missing units into profit.
    """
    barcode, uid = await _make_medication(db_session, branch, batches=[("B1", 126, 300)])

    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[
            SaleLine(
                barcode=barcode,
                quantity=Decimal(48),
                acknowledge_oversell=True,
                quantity_on_hand=Decimal("12.6"),
            )
        ],
        cashier=cashier,
    )

    items = (
        (
            await db_session.execute(
                select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id)
            )
        )
        .scalars()
        .all()
    )
    # The customer is charged for what left the counter: 480 tablets, at the strip's price.
    assert sum((i.qty_smallest for i in items), Decimal(0)) == Decimal(480)
    assert sum((i.line_total for i in items), Decimal("0.00")) == Decimal("1440.00")

    batched = [i for i in items if i.batch_id is not None]
    unbatched = [i for i in items if i.batch_id is None]
    assert sum((i.qty_smallest for i in batched), Decimal(0)) == Decimal(126)
    assert len(unbatched) == 1
    short = unbatched[0]
    assert short.unbatched_quantity == Decimal(354)
    assert short.qty_smallest == Decimal(354)
    # The unbatched row is NOT a stock movement, so the cache is untouched by it.
    assert all(i.unbatched_quantity == 0 for i in batched)

    batch = (
        await db_session.execute(
            select(MedicationBatch).where(MedicationBatch.batch_number == f"{uid}-B1")
        )
    ).scalar_one()
    assert batch.quantity == Decimal(0) and batch.status == "depleted"

    variance = (
        await db_session.execute(
            select(OversellVariance).where(OversellVariance.invoice_id == invoice.id)
        )
    ).scalar_one()
    assert variance.shortfall == Decimal(354)
    assert variance.quantity_sold == Decimal(480)
    assert variance.quantity_allocated == Decimal(126)
    assert variance.acknowledged_by == cashier.id
    # The same cost in both places, and a real one.
    assert variance.unit_cost == short.unit_cost == Decimal("2.0000")
    assert variance.shortfall_value == Decimal("708.00")
    # And the cost names where it came from: this branch's own last batch, with that batch's id.
    # A frozen number without its provenance is a number nobody can defend two years later.
    assert variance.unit_cost_source == "branch_last_batch"
    assert variance.unit_cost_batch_id == batch.id


async def test_unacknowledged_oversell_is_still_refused(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """No acknowledgement, no sale - the flag is the only way in, and it is per line."""
    barcode, _uid = await _make_medication(db_session, branch, batches=[("B1", 126, 300)])
    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(barcode=barcode, quantity=Decimal(48))],
            cashier=cashier,
        )
    assert exc.value.code == "E-STK-001"
    await db_session.rollback()


async def test_return_of_an_oversold_line_does_not_create_stock_from_nothing(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The quiet one: 100 units back from a sale where 60 came off the shelf and 40 did not.

    The allocated 60 return to their batch under the existing rules. The 40 that never came off
    a shelf return to NOTHING - they decrement the oversell variance and the stock row does not
    move. Otherwise a customer returning 480 of a sale where 126 came off the shelf leaves the
    pharmacy claiming 354 units that never existed: the same defect as the negative this feature
    exists to prevent, in the other direction, and a stock-take finds it months later.
    """
    from pharmaos_api.services import return_service
    from pharmaos_api.services.return_service import ReturnLine

    barcode, uid = await _make_medication(db_session, branch, batches=[("B1", 126, 300)])
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[
            SaleLine(
                barcode=barcode,
                quantity=Decimal(48),
                acknowledge_oversell=True,
                quantity_on_hand=Decimal("12.6"),
            )
        ],
        cashier=cashier,
    )
    items = (
        (
            await db_session.execute(
                select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id)
            )
        )
        .scalars()
        .all()
    )
    batched = next(i for i in items if i.batch_id is not None)
    unbatched = next(i for i in items if i.batch_id is None)

    # 60 tablets back against the allocated slice, 40 against the unbatched one.
    await return_service.create_return(
        db_session,
        actor=cashier,
        original_invoice_id=invoice.id,
        lines=[
            ReturnLine(invoice_item_id=batched.id, quantity=Decimal(6), condition="sound"),
            ReturnLine(invoice_item_id=unbatched.id, quantity=Decimal(4), condition="sound"),
        ],
        reason="customer_return",
    )

    batch = (
        await db_session.execute(
            select(MedicationBatch).where(MedicationBatch.batch_number == f"{uid}-B1")
        )
    ).scalar_one()
    # 60 came back onto the shelf. The 40 did not: 40 is not on any batch.
    assert batch.quantity == Decimal(60)
    variance = (
        await db_session.execute(
            select(OversellVariance).where(OversellVariance.invoice_id == invoice.id)
        )
    ).scalar_one()
    # The sale's figure is frozen and the return accumulates beside it: evidence of a past sale
    # is not edited by a later event.
    assert variance.shortfall == Decimal(354)
    assert variance.shortfall_returned == Decimal(40)
    assert variance.shortfall - variance.shortfall_returned == Decimal(314)
    assert variance.shortfall_value == Decimal("708.00")
    # THE INVARIANT: what the branch now claims on hand never exceeds what physically came back.
    # 60 on the shelf, and the 354 - 40 = 314 that never existed stayed off it.
    assert batch.quantity == Decimal(60)
    # What the branch claims on hand is 60 - what physically came back - and the 314 unbatched
    # units that were never on a shelf are still not on one.
    assert batch.quantity == Decimal(60)
    assert batch.quantity + (variance.shortfall - variance.shortfall_returned) == Decimal(374)


async def test_oversell_report_reads_outstanding_not_shortfall(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The report must not keep reporting units a customer has already handed back.

    shortfall is frozen at what the sale recorded; shortfall_returned accumulates. A report
    summing shortfall would show 354 forever, when 40 of it has come back and only 314 is still
    unaccounted for. Both figures are returned so the reader can tell "how wrong the map was"
    from "what is still outstanding".
    """
    from pharmaos_api.services import inventory_service, return_service
    from pharmaos_api.services.return_service import ReturnLine

    barcode, _uid = await _make_medication(db_session, branch, batches=[("B1", 126, 300)])
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[
            SaleLine(
                barcode=barcode,
                quantity=Decimal(48),
                acknowledge_oversell=True,
                quantity_on_hand=Decimal("12.6"),
            )
        ],
        cashier=cashier,
    )
    items = (
        (
            await db_session.execute(
                select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id)
            )
        )
        .scalars()
        .all()
    )
    unbatched = next(i for i in items if i.batch_id is None)
    await return_service.create_return(
        db_session,
        actor=cashier,
        original_invoice_id=invoice.id,
        lines=[ReturnLine(invoice_item_id=unbatched.id, quantity=Decimal(4), condition="sound")],
        reason="customer_return",
    )

    today = dt.date.today()
    report = await inventory_service.oversell_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    assert report["line_count"] >= 1
    assert Decimal(str(report["shortfall_quantity"])) >= Decimal(354)
    assert Decimal(str(report["returned_quantity"])) >= Decimal(40)
    # The two figures differ by exactly what came back, and outstanding is the smaller one.
    assert Decimal(str(report["shortfall_quantity"])) - Decimal(
        str(report["returned_quantity"])
    ) == Decimal(str(report["outstanding_quantity"]))
    mine = next(
        i for i in report["items"] if i["medication_id"] == str(unbatched.medication_id)
    )
    assert Decimal(mine["shortfall_quantity"]) == Decimal("354.000")
    assert Decimal(mine["returned_quantity"]) == Decimal("40.000")
    assert Decimal(mine["outstanding_quantity"]) == Decimal("314.000")
    assert Decimal(mine["outstanding_value"]) == Decimal("628.00")


async def test_invoice_numbers_sequential_per_day(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    barcode, uid = await _make_medication(db_session, branch, batches=[("B1", 300, 300)])
    first = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(barcode=barcode, quantity=Decimal(1))],
        cashier=cashier,
    )
    second = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(barcode=barcode, quantity=Decimal(1))],
        cashier=cashier,
    )
    n1 = int(first.invoice_number.rsplit("-", 1)[1])
    n2 = int(second.invoice_number.rsplit("-", 1)[1])
    assert n2 == n1 + 1


def test_escpos_receipt_bytes() -> None:
    from pharmaos_api.printing.escpos import (
        CUT,
        DRAWER_PULSE,
        INIT,
        ReceiptData,
        ReceiptLine,
        build_receipt,
        render_receipt,
    )

    data = ReceiptData(
        pharmacy_name="PharmaOS",
        branch_name="الفرع الرئيسي",
        invoice_number="INV-20260711-0001",
        created_at_display="2026-07-11 02:00",
        lines=[
            ReceiptLine(
                # NOT 1: the receipt's order comes from this field, not from the order the rows were
                # built in. A test that passes the insertion order cannot tell the two apart.
                line_no=7,
                name="بنادول ٥٠٠",
                quantity=Decimal(2),
                unit_name="شريط",
                line_total=Decimal("60.00"),
            )
        ],
        subtotal=Decimal("60.00"),
        discount=Decimal("0.00"),
        total=Decimal("60.00"),
        currency_symbol="ج.م",
        thank_you_message="شكراً لزيارتكم",
    )
    payload = build_receipt(data)
    assert payload.startswith(INIT)
    assert CUT in payload
    assert payload.endswith(DRAWER_PULSE)  # ESC p — the drawer opens with the receipt
    assert payload.index(CUT) < payload.index(DRAWER_PULSE)
    # Arabic is rasterised (see printing/arabic.py), so the receipt content is
    # asserted through render_receipt's line report, not through raw bytes.
    printed = "\n".join(line.text for line in render_receipt(data).lines)
    assert "INV-20260711-0001" in printed
    assert "بنادول ٥٠٠" in printed
    # The paper carries the field, not the row's position in the list: escpos renders
    # f"{line_no}. {name}", so a line built as the first of one with line_no=7 prints "7.".
    assert "7. بنادول ٥٠٠" in printed
    assert "بنادول ٥٠٠".encode() not in payload  # never raw UTF-8 Arabic


async def test_fractional_strip_sale_deducts_exact_smallest_units(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """Release-prep phase 4: fractional quantities at the SOLD level (half a
    strip) must convert to an exact smallest-unit deduction — 0.5 strip of a
    10-tablets/strip med = 5 tablets off the batch, ledger consistent."""
    barcode, uid = await _make_medication(db_session, branch, batches=[("B1", 100, 300)])
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(barcode=barcode, quantity=Decimal("0.5"))],
        cashier=cashier,
    )
    # display quantity stays at the sold level (0.5 strip), price prorated
    item = (
        (await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id)))
        .scalars()
        .one()
    )
    assert item.quantity == Decimal("0.5")
    assert item.qty_smallest == Decimal("5.000")
    assert invoice.total == Decimal("15.00")  # half of the 30.00 strip price

    batch = (
        await db_session.execute(
            select(MedicationBatch).where(MedicationBatch.batch_number == f"{uid}-B1")
        )
    ).scalar_one()
    assert batch.quantity == Decimal(95)  # 100 - 5 tablets

    movement = (
        (
            await db_session.execute(
                select(StockMovement).where(StockMovement.reference_id == invoice.id)
            )
        )
        .scalars()
        .one()
    )
    assert movement.quantity_delta == Decimal("-5.000")


async def test_fractional_box_sale_fractional_tablets(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """1.25 boxes of a 3x10 med = 37.5 tablets — a FRACTIONAL smallest-unit
    deduction (DECIMAL(12,3)) must persist exactly."""
    barcode, uid = await _make_medication(db_session, branch, batches=[("B1", 1000, 300)])
    # Unit switching: the scanned barcode is the STRIP level; pass the BOX
    # packaging_id to sell 1.25 BOXES (factor 3 strips x 10 tablets = 30x).
    box_id = (
        await db_session.execute(
            select(MedicationPackaging.id)
            .join(
                MedicationBarcode,
                MedicationBarcode.medication_id == MedicationPackaging.medication_id,
            )
            .where(MedicationBarcode.barcode == barcode, MedicationPackaging.level == 1)
        )
    ).scalar_one()
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(barcode=barcode, packaging_id=box_id, quantity=Decimal("1.25"))],
        cashier=cashier,
    )
    item = (
        (await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id)))
        .scalars()
        .one()
    )
    assert item.qty_smallest == Decimal("37.500")
    assert invoice.total == Decimal("112.50")  # 1.25 x 90.00 box price

    batch = (
        await db_session.execute(
            select(MedicationBatch).where(MedicationBatch.batch_number == f"{uid}-B1")
        )
    ).scalar_one()
    assert batch.quantity == Decimal("962.500")


async def test_split_slices_sum_exactly_to_line_total(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """24.99 x 3 strips split 15/15 across two batches: independent per-slice
    rounding gave 37.48 + 37.48 = 74.96 against a 74.97 invoice total."""
    barcode, _uid = await _make_medication(
        db_session, branch, batches=[("B-near", 15, 30), ("B-far", 100, 365)]
    )
    await db_session.execute(
        text(
            "UPDATE medication_packaging SET selling_price = 24.99 "
            "WHERE name_ar = 'شريط' AND medication_id = "
            "(SELECT medication_id FROM medication_barcodes WHERE barcode = :b)"
        ).bindparams(b=barcode)
    )
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(barcode=barcode, quantity=Decimal(3))],
        cashier=cashier,
    )
    items = (
        (await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id)))
        .scalars()
        .all()
    )
    assert len(items) == 2
    assert sum(i.line_total for i in items) == Decimal("74.97")
    assert sum(i.quantity for i in items) == Decimal("3.000")
    assert invoice.subtotal + invoice.tax_amount == Decimal("74.97")
