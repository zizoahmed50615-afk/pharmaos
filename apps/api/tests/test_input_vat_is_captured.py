"""Plan ٣.٨ / ٥.٧ — input VAT is CAPTURED, and the bundle stops declaring zero.

THE DEFECT THE PLAN RECORDED as the single most serious money one: `create_purchase_order`
wrote `tax_amount = Decimal("0")` (purchase_service.py:318 before this change), so every
purchase order in the tree declared no tax and the inspection bundle's `input_vat` was zero
for a year of distributor invoices. A tax file that says "no input VAT" when the pharmacy paid
it is not a conservative estimate; it is a wrong number in the one document an inspector reads.

WHAT IS ASSERTED HERE:
* the tax typed in at entry is stored as given, and the order's total is what the distributor
  billed (subtotal + tax) - the debt the ledger posts;
* the bundle reports the tax that was entered, on the register row and in `input_vat`;
* an order with no tax still reads zero, because nothing was written down;
* nothing in the product says whether that tax is recoverable - it is recorded and shown, and
  the pharmacy's accountant decides.
"""

import datetime as dt
import io
import uuid
import zipfile
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, MedicationPackaging, Supplier, User
from pharmaos_api.routers.purchases import ReceiptLineIn
from pharmaos_api.services import purchase_service, tax_bundle_service
from pharmaos_api.services.purchase_service import PurchaseLineIn
from pharmaos_api.timeutil import pharmacy_today


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع ضخ {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def supplier(db_session: AsyncSession) -> Supplier:
    s = Supplier(name=f"موزع {uuid.uuid4().hex[:6]}")
    db_session.add(s)
    await db_session.commit()
    return s


async def _medication(db_session: AsyncSession) -> tuple[uuid.UUID, uuid.UUID]:
    unit_id = (await db_session.execute(text("SELECT id FROM units LIMIT 1"))).scalar_one()
    med = Medication(trade_name=f"IVat {uuid.uuid4().hex[:10]}", trade_name_ar="صنف", is_medicine=True)
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        selling_price=Decimal("40.00"),
        is_default_sale=True,
    )
    db_session.add(box)
    await db_session.commit()
    return med.id, box.id


async def _received_order(
    db_session: AsyncSession,
    actor: User,
    branch: Branch,
    supplier: Supplier,
    *,
    tax: str | None,
) -> object:
    med_id, packaging_id = await _medication(db_session)
    po, items = await purchase_service.create_purchase_order(
        db_session,
        actor=actor,
        branch_id=branch.id,
        supplier_id=supplier.id,
        tax_amount=Decimal(tax) if tax is not None else None,
        lines=[
            PurchaseLineIn(
                medication_id=med_id,
                packaging_id=packaging_id,
                qty_ordered=Decimal("10"),
                unit_cost=Decimal("100.00"),
            )
        ],
    )
    await db_session.commit()
    await purchase_service.submit(db_session, actor=actor, po=po)
    await purchase_service.approve(db_session, actor=actor, po=po)
    await db_session.commit()
    await purchase_service.receive(
        db_session,
        actor=actor,
        po=po,
        receipts=[
            ReceiptLineIn(
                purchase_item_id=items[0].id,
                batch_number=f"RCV-{uuid.uuid4().hex[:8]}",
                expiry_date=pharmacy_today() + dt.timedelta(days=365),
                quantity=Decimal("10"),
            )
        ],
    )
    await db_session.commit()
    return po


def _members(payload: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


async def test_the_tax_entered_on_the_order_is_what_the_bundle_reports(
    db_session: AsyncSession, actor: User, branch: Branch, supplier: Supplier
) -> None:
    po = await _received_order(db_session, actor, branch, supplier, tax="140.00")

    # 1) Stored as given, and the total is what the distributor billed.
    assert po.subtotal == Decimal("1000.00")
    assert po.tax_amount == Decimal("140.00")
    assert po.total == Decimal("1140.00"), "the order's total is the debt the ledger posts"

    # 2) The bundle reports it, on the register row and in the summary.
    payload, _ = await tax_bundle_service.build_bundle(
        db_session, branch_id=branch.id, date_from=pharmacy_today(), date_to=pharmacy_today()
    )
    members = _members(payload)
    import csv

    summary = {
        row[0]: Decimal(row[1])
        for row in list(
            csv.reader(io.StringIO(members["vat_summary.csv"].decode("utf-8-sig")))
        )[1:]
    }
    assert summary["input_vat"] == Decimal("140.00"), (
        "the bundle still declares zero input VAT for an order that carried tax"
    )
    assert summary["net_vat"] == summary["net_output_vat"] - Decimal("140.00")

    register = list(
        csv.reader(io.StringIO(members["purchases_register.csv"].decode("utf-8-sig")))
    )
    assert register[1][6] == "140.00", register[1]


async def test_an_order_with_no_tax_still_reads_zero(
    db_session: AsyncSession, actor: User, branch: Branch, supplier: Supplier
) -> None:
    """Omitted is zero - and that is a fact about the entry, not a hidden assumption."""
    po = await _received_order(db_session, actor, branch, supplier, tax=None)
    assert po.tax_amount == Decimal("0.00")
    assert po.total == po.subtotal


async def test_a_negative_tax_is_refused(
    db_session: AsyncSession, actor: User, branch: Branch, supplier: Supplier
) -> None:
    from pharmaos_api.errors import ApiError

    med_id, packaging_id = await _medication(db_session)
    with pytest.raises(ApiError) as refused:
        await purchase_service.create_purchase_order(
            db_session,
            actor=actor,
            branch_id=branch.id,
            supplier_id=supplier.id,
            tax_amount=Decimal("-1.00"),
            lines=[
                PurchaseLineIn(
                    medication_id=med_id,
                    packaging_id=packaging_id,
                    qty_ordered=Decimal("1"),
                    unit_cost=Decimal("10.00"),
                )
            ],
        )
    assert refused.value.http_status == 422
