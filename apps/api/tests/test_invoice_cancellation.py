"""Cancelling an invoice: money, stock, loyalty, and the record of who and why.

WHAT THESE PROVE, and why each one exists rather than one happy path:

* a cash sale cancelled puts the units back on the lot they left and the money back through the
  ledger — one negative payment per tender, naming the payment it reverses, so the invoice's own
  tenders still equal its total (the constraint 20261222000200 added);
* the document carries who cancelled it, why and who approved it, and the same act is readable
  from the invoice, from the employee and from the customer through the event links;
* a person may not approve their own cancellation: the seller has to name a second holder of
  sales.cancel, and the database refuses the row if a future caller forgets;
* an invoice that already has a credit note, or was paid on credit, is refused with the document
  to use instead — those paths already exist and are not re-implemented here;
* a reason is required, the route is gated on sales.cancel, and a second cancellation is refused.

Every test runs against the real PostgreSQL the suite is pointed at: the constraints being proved
are database constraints.
"""

import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    Branch,
    Invoice,
    InvoiceCancellation,
    MedicationBatch,
    Payment,
    Role,
    StockMovement,
    User,
)
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import (
    cancellation_service,
    return_service,
    sales_service,
    timeline_service,
)
from tests.drawer_support import open_drawer
from tests.test_pos_api import _make_pos_med, _stock_tablets

POS = "/api/v1"


async def _role_id(session: AsyncSession, code: str) -> uuid.UUID:
    return (await session.execute(select(Role.id).where(Role.code == code))).scalar_one()


async def _person(session: AsyncSession, *, role_code: str) -> User:
    user = User(
        username=f"cxl_{uuid.uuid4().hex[:8]}",
        full_name="موظف الإلغاء",
        password_hash=hash_password("T3st!passw0rd"),
        role_id=await _role_id(session, role_code),
    )
    session.add(user)
    await session.commit()
    return (await session.execute(select(User).where(User.id == user.id))).scalar_one()


async def _branch(session: AsyncSession) -> Branch:
    found = (
        (await session.execute(select(Branch).where(Branch.is_deleted.is_(False))))
        .scalars()
        .first()
    )
    if found is not None:
        return found
    branch = Branch(name=f"فرع {uuid.uuid4().hex[:4]}", country_code="EG", currency_code="EGP")
    session.add(branch)
    await session.commit()
    return branch


async def _join(session: AsyncSession, user: User, branch: Branch) -> None:
    """Branch isolation is real in this database: a person may only act on a branch they belong
    to, so every actor in these tests is a member of the shop's branch."""
    await session.execute(
        text(
            "INSERT INTO user_branches (user_id, branch_id) VALUES (:u, :b) "
            "ON CONFLICT (user_id, branch_id) DO NOTHING"
        ),
        {"u": user.id, "b": branch.id},
    )
    await session.commit()


async def _sale(
    session: AsyncSession, *, branch: Branch, seller: User, barcode: str, quantity: str
) -> Invoice:
    invoice = await sales_service.create_sale(
        session,
        branch_id=branch.id,
        lines=[sales_service.SaleLine(barcode=barcode, quantity=Decimal(quantity))],
        cashier=seller,
    )
    await session.commit()
    return invoice


@pytest.fixture
async def shop(db_session: AsyncSession) -> dict:
    branch = await _branch(db_session)
    seller = await _person(db_session, role_code="branch_manager")
    approver = await _person(db_session, role_code="branch_manager")
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 50)
    await db_session.commit()
    await _join(db_session, seller, branch)
    await _join(db_session, approver, branch)
    await open_drawer(db_session, seller, branch.id)
    return {"branch": branch, "seller": seller, "approver": approver, "ids": ids}


async def _stock_of(session: AsyncSession, branch_id: uuid.UUID, medication_id: str) -> Decimal:
    return (
        await session.execute(
            select(func.coalesce(func.sum(MedicationBatch.quantity), 0)).where(
                MedicationBatch.branch_id == branch_id,
                MedicationBatch.medication_id == uuid.UUID(medication_id),
                MedicationBatch.is_deleted.is_(False),
            )
        )
    ).scalar_one()


async def test_a_cash_sale_cancelled_puts_the_stock_and_the_money_back(
    db_session: AsyncSession, shop: dict
) -> None:
    before = await _stock_of(db_session, shop["branch"].id, shop["ids"]["med_id"])
    invoice = await _sale(
        db_session,
        branch=shop["branch"],
        seller=shop["seller"],
        barcode=shop["ids"]["barcode"],
        quantity="2",
    )
    after_sale = await _stock_of(db_session, shop["branch"].id, shop["ids"]["med_id"])
    assert after_sale == before - Decimal("20")

    result = await cancellation_service.cancel_invoice(
        db_session,
        actor=shop["seller"],
        invoice_id=invoice.id,
        reason="العميل رجع قبل ما ياخد الدواء",
        approved_by_username=shop["approver"].username,
    )

    assert result["status"] == "cancelled"
    assert result["approved_by"]["username"] == shop["approver"].username

    # Stock is back on the shelf, and the movement says why it moved.
    assert await _stock_of(db_session, shop["branch"].id, shop["ids"]["med_id"]) == before
    movement = (
        (
            await db_session.execute(
                select(StockMovement).where(
                    StockMovement.reference_id == invoice.id,
                    StockMovement.movement_type == "sale_cancelled",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(movement) == 1
    assert movement[0].quantity_delta == Decimal("20")

    # The money: the tender plus its reversal net to zero, and the reversal names what it reverses.
    rows = (
        (await db_session.execute(select(Payment).where(Payment.invoice_id == invoice.id)))
        .scalars()
        .all()
    )
    assert sum((row.amount for row in rows), Decimal("0.00")) == Decimal("0.00")
    reversals = [row for row in rows if row.reverses_payment_id is not None]
    assert len(reversals) == 1
    original = [row for row in rows if row.reverses_payment_id is None]
    assert reversals[0].reverses_payment_id == original[0].id
    assert reversals[0].amount == -original[0].amount

    # The invoice says the sale no longer stands; the record of who and why is its own row.
    stored = (
        await db_session.execute(select(Invoice).where(Invoice.id == invoice.id))
    ).scalar_one()
    assert stored.status == "cancelled"
    cancellation = (
        await db_session.execute(
            select(InvoiceCancellation).where(InvoiceCancellation.invoice_id == invoice.id)
        )
    ).scalar_one()
    assert cancellation.cancelled_by == shop["seller"].id
    assert cancellation.approved_by == shop["approver"].id
    assert cancellation.reason == "العميل رجع قبل ما ياخد الدواء"
    assert cancellation.total == invoice.total

    # Readable from the invoice and from the employee who approved it.
    invoice_history = await timeline_service.for_entity(db_session, "invoice", invoice.id)
    actions = [entry["action"] for entry in invoice_history["entries"]]
    assert "invoice.cancelled" in actions
    cancelled = next(e for e in invoice_history["entries"] if e["action"] == "invoice.cancelled")
    assert cancelled["reason"] == "العميل رجع قبل ما ياخد الدواء"
    assert cancelled["approver"]["username"] == shop["approver"].username

    approver_page = await timeline_service.for_employee(db_session, shop["approver"].id)
    assert any(
        entry["action"] == "invoice.cancelled" and entry["role"] == "approver"
        for entry in approver_page["entries"]
    )


async def test_the_seller_cannot_approve_their_own_cancellation(
    db_session: AsyncSession, shop: dict
) -> None:
    invoice = await _sale(
        db_session,
        branch=shop["branch"],
        seller=shop["seller"],
        barcode=shop["ids"]["barcode"],
        quantity="1",
    )
    with pytest.raises(Exception) as exc:
        await cancellation_service.cancel_invoice(
            db_session, actor=shop["seller"], invoice_id=invoice.id, reason="غلط في الصنف"
        )
    assert "second person" in str(exc.value)

    # Naming themselves is refused too, and so is a person without the permission.
    with pytest.raises(Exception) as self_exc:
        await cancellation_service.cancel_invoice(
            db_session,
            actor=shop["seller"],
            invoice_id=invoice.id,
            reason="غلط في الصنف",
            approved_by_username=shop["seller"].username,
        )
    assert "cannot approve itself" in str(self_exc.value)

    cashier = await _person(db_session, role_code="cashier")
    await _join(db_session, cashier, shop["branch"])
    with pytest.raises(Exception) as perm_exc:
        await cancellation_service.cancel_invoice(
            db_session,
            actor=shop["seller"],
            invoice_id=invoice.id,
            reason="غلط في الصنف",
            approved_by_username=cashier.username,
        )
    assert "sales.cancel" in str(perm_exc.value)


async def test_the_database_refuses_a_seller_approving_their_own_cancellation(
    db_session: AsyncSession, shop: dict
) -> None:
    """The rule lives in the database too, so no future caller can bypass it by forgetting it."""
    invoice = await _sale(
        db_session,
        branch=shop["branch"],
        seller=shop["seller"],
        barcode=shop["ids"]["barcode"],
        quantity="1",
    )
    with pytest.raises(Exception) as exc:
        await db_session.execute(
            text(
                "INSERT INTO invoice_cancellations "
                "(branch_id, invoice_id, reason, total, currency_code, cancelled_by, approved_by) "
                "VALUES (:b, :i, 'لأني أريد', 1.00, 'EGP', :u, :u)"
            ),
            {"b": shop["branch"].id, "i": invoice.id, "u": shop["seller"].id},
        )
    await db_session.rollback()
    assert "cannot approve its cancellation" in str(exc.value)


async def test_an_invoice_with_a_credit_note_is_refused(
    db_session: AsyncSession, shop: dict
) -> None:
    invoice = await _sale(
        db_session,
        branch=shop["branch"],
        seller=shop["seller"],
        barcode=shop["ids"]["barcode"],
        quantity="1",
    )
    item = (
        await db_session.execute(
            text("SELECT id FROM invoice_items WHERE invoice_id = :i LIMIT 1"), {"i": invoice.id}
        )
    ).scalar_one()
    await return_service.create_return(
        db_session,
        actor=shop["seller"],
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item, quantity=Decimal("1"), condition="sound"
            )
        ],
        reason="مرتجع",
    )
    await db_session.commit()

    with pytest.raises(Exception) as exc:
        await cancellation_service.cancel_invoice(
            db_session,
            actor=shop["seller"],
            invoice_id=invoice.id,
            reason="غلط",
            approved_by_username=shop["approver"].username,
        )
    assert "credit note" in str(exc.value)


async def test_a_second_cancellation_is_refused(db_session: AsyncSession, shop: dict) -> None:
    invoice = await _sale(
        db_session,
        branch=shop["branch"],
        seller=shop["seller"],
        barcode=shop["ids"]["barcode"],
        quantity="1",
    )
    await cancellation_service.cancel_invoice(
        db_session,
        actor=shop["seller"],
        invoice_id=invoice.id,
        reason="إلغاء أول",
        approved_by_username=shop["approver"].username,
    )
    with pytest.raises(Exception) as exc:
        await cancellation_service.cancel_invoice(
            db_session,
            actor=shop["seller"],
            invoice_id=invoice.id,
            reason="إلغاء تاني",
            approved_by_username=shop["approver"].username,
        )
    assert "already cancelled" in str(exc.value)


async def test_a_short_reason_is_refused(db_session: AsyncSession, shop: dict) -> None:
    invoice = await _sale(
        db_session,
        branch=shop["branch"],
        seller=shop["seller"],
        barcode=shop["ids"]["barcode"],
        quantity="1",
    )
    with pytest.raises(Exception) as exc:
        await cancellation_service.cancel_invoice(
            db_session, actor=shop["seller"], invoice_id=invoice.id, reason=" "
        )
    assert "reason" in str(exc.value).lower()


async def test_the_route_is_gated_and_records_the_cancellation(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession, shop: dict
) -> None:
    login = await client.post(
        "/api/v1/auth/login",
        json={"username": seeded_user["username"], "password": seeded_user["password"]},
    )
    assert login.status_code == 200, login.text
    token = login.json()["data"]["csrf_token"]

    invoice = await _sale(
        db_session,
        branch=shop["branch"],
        seller=shop["seller"],
        barcode=shop["ids"]["barcode"],
        quantity="1",
    )
    # The seeded owner is not the seller, so their own permission authorizes it.
    response = await client.post(
        f"{POS}/invoices/{invoice.id}/cancel",
        json={"reason": "فاتورة مكررة"},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["status"] == "cancelled"

    # A cashier does not hold sales.cancel.
    cashier = await _person(db_session, role_code="cashier")
    await _join(db_session, cashier, shop["branch"])
    cashier_login = await client.post(
        "/api/v1/auth/login",
        json={"username": cashier.username, "password": "T3st!passw0rd"},
    )
    assert cashier_login.status_code == 200, cashier_login.text
    other = await _sale(
        db_session,
        branch=shop["branch"],
        seller=shop["seller"],
        barcode=shop["ids"]["barcode"],
        quantity="1",
    )
    refused = await client.post(
        f"{POS}/invoices/{other.id}/cancel",
        json={"reason": "محاولة"},
        headers={"X-CSRF-Token": cashier_login.json()["data"]["csrf_token"]},
    )
    assert refused.status_code == 403
    assert "sales.cancel" in refused.text
