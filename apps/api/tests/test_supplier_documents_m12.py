"""What a distributor is owed reproduces from the supplier ledger.

CORRECT FIGURES, stated before reading the report:
  owed(supplier) = receipts invoiced to them
                 - purchase returns credited back
                 - payments made to them
  and the sum over suppliers must equal the sum of every ledger line.

Built through the product's own paths: a purchase order received (200.00), twenty
units returned to the supplier (40.00 back), and a 50.00 payment.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Supplier, User
from pharmaos_api.services import (
    purchase_return_service,
    purchase_service,
    supplier_service,
)
from pharmaos_api.services.purchase_return_service import PurchaseReturnLine
from pharmaos_api.timeutil import pharmacy_today
from tests.test_reports_m5 import _make_med, _po, _receive_lines, actor, branch  # noqa: F401


async def _payable(session: AsyncSession, supplier_id: uuid.UUID) -> Decimal:
    return await purchase_return_service._supplier_payable(session, supplier_id)


async def _ledger_sum(session: AsyncSession, *supplier_ids: uuid.UUID) -> Decimal:
    total = (
        await session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries"
                " WHERE supplier_id = ANY(:ids)"
            ),
            {"ids": list(supplier_ids)},
        )
    ).scalar_one()
    return Decimal(total)


async def test_supplier_payable_reproduces_from_the_ledger(
    db_session: AsyncSession, seeded_user: dict, branch: Branch  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_reports_m5); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    from pharmaos_api.models import User as UserModel

    who = await db_session.get(UserModel, uuid.UUID(seeded_user["id"]))
    barcode, med_id, packaging_id = await _make_med(db_session, branch.id)
    supplier = await supplier_service.create_supplier(
        db_session, actor=who, name=f"موزع {uuid.uuid4().hex[:6]}"
    )
    other = await supplier_service.create_supplier(
        db_session, actor=who, name=f"موزع {uuid.uuid4().hex[:6]}"
    )
    await db_session.commit()

    po, items = await _po(
        db_session, who, branch, supplier, med_id, packaging_id, lines=[("100", "2.00")]
    )
    await purchase_service.submit(db_session, actor=who, po=po)
    await purchase_service.approve(db_session, actor=who, po=po)
    await _receive_lines(db_session, who, po, items, receipts=[(0, "100")])
    await db_session.commit()

    walked: list[str] = []

    def note(label: str, got: Decimal, want: Decimal) -> None:
        walked.append(f"{label}: {got} (want {want})")
        assert got == want, "supplier payable is wrong\n  " + "\n  ".join(walked)

    note("after receiving 100 at 2.00", await _payable(db_session, supplier.id), Decimal("200.00"))

    # twenty tablets go back to the distributor at the price they came in at
    batch_id = (
        await db_session.execute(
            text(
                "SELECT id FROM medication_batches WHERE medication_id = :m"
                " AND branch_id = :b AND NOT is_deleted ORDER BY created_at DESC LIMIT 1"
            ),
            {"m": med_id, "b": branch.id},
        )
    ).scalar_one()
    draft = await purchase_return_service.create_draft(
        db_session,
        actor=who,
        branch_id=branch.id,
        supplier_id=supplier.id,
        lines=[PurchaseReturnLine(batch_id=batch_id, quantity=Decimal("20"), reason="damaged")],
        return_date=pharmacy_today(),
        purchase_order_id=po.id,
    )
    await purchase_return_service.post(db_session, actor=who, return_id=uuid.UUID(str(draft["id"])))
    await db_session.commit()
    note(
        "after returning 20 at 2.00",
        await _payable(db_session, supplier.id),
        Decimal("160.00"),
    )

    from pharmaos_api.services.pilot_import import post_supplier_payment

    await post_supplier_payment(
        db_session,
        actor=who,
        branch_id=branch.id,
        supplier_id=supplier.id,
        amount=Decimal("50.00"),
        method="bank",
        note="تحويل بنكي",
    )
    await db_session.commit()
    note("after paying 50.00", await _payable(db_session, supplier.id), Decimal("110.00"))

    # a second supplier, so the total has more than one individual
    po2, items2 = await _po(
        db_session, who, branch, other, med_id, packaging_id, lines=[("50", "3.00")]
    )
    await purchase_service.submit(db_session, actor=who, po=po2)
    await purchase_service.approve(db_session, actor=who, po=po2)
    await _receive_lines(db_session, who, po2, items2, receipts=[(0, "50")])
    await db_session.commit()

    first = await _payable(db_session, supplier.id)
    second = await _payable(db_session, other.id)
    assert (first, second) == (Decimal("110.00"), Decimal("150.00")), walked

    # each individual figure must be the ledger's own sum for that supplier, and
    # the two together must be the ledger's sum for both - no rounding gap, no
    # supplier silently dropped from a roll-up.
    for supplier_id, individual in ((supplier.id, first), (other.id, second)):
        assert await _ledger_sum(db_session, supplier_id) == individual, (
            f"the payable for {supplier_id} ({individual}) is not the sum of its "
            f"ledger lines ({await _ledger_sum(db_session, supplier_id)})"
        )
    assert await _ledger_sum(db_session, supplier.id, other.id) == first + second, (
        f"the two payables add to {first + second} but their ledger lines add to "
        f"{await _ledger_sum(db_session, supplier.id, other.id)}"
    )
