"""F-01 — the cancel-and-reopen path must not launder an amount.

The first guard only looked at `OLD.status = 'completed'`, so three statements
walked straight through it:

    cancel the invoice            -> allowed (a state change)
    change the total              -> guard silent, OLD.status is 'cancelled'
    set status back to completed  -> allowed, and the invoice looks untouched

These tests pin the whole path, plus the transitions that must keep working.
"""

import uuid

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Invoice, InvoiceItem, User
from tests.test_reports_m4 import _make_strip_med, _sell


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _sold_invoice(db_session: AsyncSession, actor: User, branch: Branch) -> uuid.UUID:
    barcode = await _make_strip_med(db_session, branch.id, purchase_price="2.00")
    invoice = await _sell(db_session, actor, branch, barcode, strips=1)
    return invoice.id


async def _row(db_session: AsyncSession, invoice_id: uuid.UUID) -> tuple:  # type: ignore[type-arg]
    return tuple(
        (
            await db_session.execute(
                text("SELECT status, subtotal, total FROM invoices WHERE id = :i").bindparams(
                    i=invoice_id
                )
            )
        ).one()
    )


async def test_the_cancel_then_edit_then_reopen_attack_is_refused(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The exact sequence the review used to move an invoice from 30.00 to 1.00."""
    invoice_id = await _sold_invoice(db_session, actor, branch)
    original_status, original_subtotal, original_total = await _row(db_session, invoice_id)

    # step 1 — cancelling is legitimate and still works
    await db_session.execute(
        update(Invoice).where(Invoice.id == invoice_id).values(status="cancelled")
    )
    await db_session.commit()
    assert (await _row(db_session, invoice_id))[0] == "cancelled"

    # step 2 — the amount is final once the invoice has been issued
    with pytest.raises(DBAPIError) as exc:
        await db_session.execute(
            update(Invoice).where(Invoice.id == invoice_id).values(total=1, subtotal=1)
        )
        await db_session.commit()
    await db_session.rollback()
    assert "final" in str(exc.value).lower()

    # step 3 — and a cancelled invoice cannot be reopened
    with pytest.raises(DBAPIError) as reopen:
        await db_session.execute(
            update(Invoice).where(Invoice.id == invoice_id).values(status="completed")
        )
        await db_session.commit()
    await db_session.rollback()
    assert "cannot return to completed" in str(reopen.value).lower()

    status, subtotal, total = await _row(db_session, invoice_id)
    # The amounts are exactly what the sale recorded, and the invoice is still
    # cancelled — the attack moved nothing.
    assert (subtotal, total) == (original_subtotal, original_total)
    assert status == "cancelled"
    assert original_status == "completed"


async def test_a_cancelled_invoices_lines_are_final_too(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    invoice_id = await _sold_invoice(db_session, actor, branch)
    await db_session.execute(
        update(Invoice).where(Invoice.id == invoice_id).values(status="cancelled")
    )
    await db_session.commit()

    with pytest.raises(DBAPIError) as exc:
        await db_session.execute(
            update(InvoiceItem)
            .where(InvoiceItem.invoice_id == invoice_id)
            .values(quantity=InvoiceItem.quantity + 1)
        )
        await db_session.commit()
    await db_session.rollback()
    assert "final" in str(exc.value).lower()


async def test_a_cancelled_invoice_cannot_be_soft_deleted(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """Cancelling is a status; a row that must leave the totals needs a reversing entry.

    F-01b froze `is_deleted` on every ledger, so this is refused even after the
    invoice was cancelled: the sale the day's totals dropped is still there to be
    read.
    """
    invoice_id = await _sold_invoice(db_session, actor, branch)
    await db_session.execute(
        update(Invoice).where(Invoice.id == invoice_id).values(status="cancelled")
    )
    await db_session.commit()
    with pytest.raises(DBAPIError) as refused:
        async with db_session.begin_nested():
            await db_session.execute(
                update(Invoice).where(Invoice.id == invoice_id).values(is_deleted=True)
            )
    assert "append-only" in str(refused.value)
