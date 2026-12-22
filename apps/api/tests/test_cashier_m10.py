"""Cash sessions (P1-M10): open/close lifecycle with the audit trail
(cash_session.opened/closed/discrepancy), sale linkage + tendered/change
persistence, drawer math (expected = float + cash totals), the day Z-report
buckets, and the HTTP layer with the cashier permission tiers.

P2-M7 reconciliation: expected_cash/cash_total/card_total are sourced from the
payments ledger (net of refunds) — a cash/card refund issued mid-shift must be
reflected in the SAME session's drawer math and survive into close_session's
frozen discrepancy, while a store_credit refund must touch neither."""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    Branch,
    Customer,
    Invoice,
    InvoiceItem,
    Medication,
    MedicationBarcode,
    MedicationBatch,
    MedicationPackaging,
    Role,
    User,
)
from pharmaos_api.services import (
    cashier_service,
    expense_service,
    return_service,
    sales_service,
)
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.customer_support import new_customer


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


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """This file runs under the REAL branch rule for every test.

    Under the compatibility shim every new user holds every branch, so "this role may read
    this branch" and "every user may read every branch" are indistinguishable, and a 403
    would only prove that a user with no branch is refused. Each test states the
    memberships it needs, so the permission verdicts and the isolation assertions mean
    what they say.
    """


async def _make_med(db_session: AsyncSession, branch_id: uuid.UUID, tablets: int = 500) -> str:
    """Strip-barcode med at 30.00/strip (10 tablets); stocked with one batch."""
    unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('شريط') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = Medication(trade_name=f"CshMed {uuid.uuid4().hex[:6]}", trade_name_ar="دواء الكاشير")
    db_session.add(med)
    await db_session.flush()
    strip = MedicationPackaging(
        medication_id=med.id,
        level=2,
        unit_id=unit_id,
        name_ar="شريط",
        qty_in_parent=Decimal(10),
        selling_price=Decimal("30.00"),
        is_default_sale=True,
    )
    db_session.add(strip)
    await db_session.flush()
    barcode = f"622{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=strip.id, barcode=barcode))
    db_session.add(
        MedicationBatch(
            branch_id=branch_id,
            medication_id=med.id,
            batch_number=f"CSH-{uuid.uuid4().hex[:8]}",
            expiry_date=pharmacy_today() + dt.timedelta(days=365),
            quantity=Decimal(tablets),
            purchase_price=Decimal("2.00"),
        )
    )
    await db_session.commit()
    return barcode


async def _audit_count(db_session: AsyncSession, action: str, entity_id: uuid.UUID) -> int:
    return int(
        (
            await db_session.execute(
                text(
                    "SELECT COUNT(*) FROM audit_logs WHERE action = :a AND entity_id = :e"
                ).bindparams(a=action, e=entity_id)
            )
        ).scalar_one()
    )


async def _first_item(db_session: AsyncSession, invoice: Invoice) -> InvoiceItem:
    item = (
        (await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id)))
        .scalars()
        .first()
    )
    assert item is not None
    return item


async def _user_with_role(db_session: AsyncSession, role_code: str) -> User:
    """A committed user in a role, for the handover tests (never the seeded actor)."""
    role_row = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    user = User(
        username=f"csh_{uuid.uuid4().hex[:8]}",
        full_name="كاشير",
        password_hash="x",
        role_id=role_row.id,
    )
    db_session.add(user)
    await db_session.commit()
    return user


# ------------------------------ lifecycle ------------------------------


async def test_open_session_audits_and_blocks_duplicates(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    row = await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("200.00")
    )
    assert row.status == "open" and row.opening_float == Decimal("200.00")
    assert await _audit_count(db_session, "cash_session.opened", row.id) == 1

    with pytest.raises(ApiError) as exc:
        await cashier_service.open_session(
            db_session, actor=actor, branch_id=branch.id, opening_float=Decimal(0)
        )
    assert exc.value.code == "E-CSH-001" and exc.value.http_status == 409

    # A different branch is a different drawer — allowed.
    other = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(other)
    await db_session.commit()
    second = await cashier_service.open_session(
        db_session, actor=actor, branch_id=other.id, opening_float=Decimal(0)
    )
    assert second.branch_id == other.id


async def test_sale_links_session_and_persists_tendered_change(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    cash_session = await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("100.00")
    )
    barcode = await _make_med(db_session, branch.id)

    # Cash sale: 2 strips = 60.00, customer pays 100 -> change 40.
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],
        cashier=actor,
        tendered=Decimal("100.00"),
    )
    assert invoice.cash_session_id == cash_session.id
    assert invoice.tendered_amount == Decimal("100.00")
    assert invoice.change_amount == Decimal("40.00")

    # Card sale: linked to the session, no tendered/change.
    card = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=actor,
        payment_method="card",
    )
    assert card.cash_session_id == cash_session.id
    assert card.tendered_amount is None and card.change_amount is None

    summary = await cashier_service.session_summary(db_session, cash_session)
    assert summary["cash_count"] == 1 and summary["cash_total"] == "60.00"
    assert summary["card_count"] == 1 and summary["card_total"] == "30.00"
    assert summary["tendered_total"] == "100.00" and summary["change_total"] == "40.00"
    assert summary["expected_cash"] == "160.00"  # 100 float + 60 cash


async def test_a_sale_needs_an_open_drawer_and_says_why(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """THE GATE (decided 17 Dec): no open session, no sale.

    This test replaces one that asserted the opposite. `cash_session_id is None`
    was a valid case here until the decision that a sale belongs to a drawer and
    a person: a POS that can ring a sale with no session open cannot reconcile
    the till at the end of a shift, and two cashiers on one counter cannot be
    told apart. The old case is now a refusal, and the refusal names the reason
    the till can act on (E-CSH-005), which the POS renders as an actionable
    state whose action opens the session without losing the cart.

    It is deliberately NOT a tax-style pass: the till cannot fix a missing ETA
    credential, but it can open its own drawer in one step, so blocking here
    costs a tap and blocking there would cost a patient their medicine.
    """
    bid = branch.id
    barcode = await _make_med(db_session, bid)

    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=bid,
            lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
            cashier=actor,
        )
    assert exc.value.code == "E-CSH-005"
    assert exc.value.http_status == 409
    await db_session.rollback()
    await db_session.refresh(actor)

    # Nothing was recorded: no invoice, and no stock left the shelf. A refusal
    # that still moved stock would be worse than the sale it refused.
    assert (
        await db_session.execute(
            select(Invoice).where(Invoice.branch_id == bid, Invoice.created_by == actor.id)
        )
    ).scalars().all() == []

    # The same sale, once the drawer is open, is accepted and attributed to both
    # the session and the person standing at the till.
    cash_session = await cashier_service.open_session(
        db_session, actor=actor, branch_id=bid, opening_float=Decimal("0.00")
    )
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=bid,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=actor,
    )
    assert invoice.cash_session_id == cash_session.id
    assert invoice.created_by == actor.id


async def test_two_cashiers_one_drawer_each_sale_names_who_rang_it(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """THE HANDOVER: the drawer belongs to the branch, the sale names the person.

    In a real pharmacy the till is handed over mid-shift and the same drawer
    rings sales for several cashiers. So a sale must NOT require the seller to
    own the open session (that would block every handover, and a pharmacist
    would work around it within a week) - it must carry its own cashier and land
    in the drawer the money physically went into.

    This test fails against the first version of the gate, which looked up the
    seller's own session and refused a cashier who had none: Sara ringing on
    Ahmed's drawer was E-CSH-005 while the drawer was open in front of her.
    """
    bid = branch.id
    barcode = await _make_med(db_session, bid)
    ahmed = await _user_with_role(db_session, "cashier")
    sara = await _user_with_role(db_session, "cashier")
    drawer = await cashier_service.open_session(
        db_session, actor=ahmed, branch_id=bid, opening_float=Decimal("100.00")
    )

    first = await sales_service.create_sale(
        db_session,
        branch_id=bid,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=ahmed,
    )
    # Sara rings on Ahmed's drawer: same session, her name on the sale.
    second = await sales_service.create_sale(
        db_session,
        branch_id=bid,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=sara,
    )

    assert first.cash_session_id == drawer.id
    assert second.cash_session_id == drawer.id
    assert first.created_by == ahmed.id
    assert second.created_by == sara.id

    # "Who rang this sale, and on which drawer session" is one query over the
    # sale row itself: no join a later edit can quietly repoint.
    rows = (
        await db_session.execute(
            select(Invoice.created_by, Invoice.cash_session_id)
            .where(Invoice.id.in_([first.id, second.id]))
            .order_by(Invoice.created_at)
        )
    ).all()
    assert [(str(r[0]), str(r[1])) for r in rows] == [
        (str(ahmed.id), str(drawer.id)),
        (str(sara.id), str(drawer.id)),
    ]


async def test_two_open_drawers_and_no_placement_refuses_instead_of_guessing(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """Case 4: two drawers open, neither the seller's, client on no till -> E-CSH-006.

    Never "the most recently opened drawer": a wrong guess is invisible until
    the count is short and makes two Z reports wrong in opposite directions.
    """
    bid = branch.id
    barcode = await _make_med(db_session, bid)
    ahmed = await _user_with_role(db_session, "cashier")
    sara = await _user_with_role(db_session, "cashier")
    await cashier_service.open_session(
        db_session, actor=ahmed, branch_id=bid, opening_float=Decimal("0.00")
    )
    await cashier_service.open_session(
        db_session, actor=sara, branch_id=bid, opening_float=Decimal("0.00")
    )

    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=bid,
            lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
            cashier=actor,
        )
    assert exc.value.code == "E-CSH-006"
    await db_session.rollback()


async def test_the_sale_lands_on_the_till_it_stands_at_not_the_sellers_drawer(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """Order is till, then seller, then the single branch session.

    Both cashiers have a drawer open, and the client is placed on Sara's till:
    the sale goes into Sara's drawer because that is where the notes went, not
    into the seller's own drawer.
    """
    from pharmaos_api.services import till_service

    bid = branch.id
    barcode = await _make_med(db_session, bid)
    ahmed = await _user_with_role(db_session, "cashier")
    sara = await _user_with_role(db_session, "cashier")
    owner = actor
    till, _ = await till_service.create(
        db_session,
        actor=owner,
        branch_id=bid,
        address=f"10.20.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}",
        label="كاشير ١",
    )
    ahmed_drawer = await cashier_service.open_session(
        db_session, actor=ahmed, branch_id=bid, opening_float=Decimal("0.00")
    )
    sara_drawer = await cashier_service.open_session(
        db_session, actor=sara, branch_id=bid, opening_float=Decimal("0.00"), till_id=till.id
    )
    assert ahmed_drawer.id != sara_drawer.id

    invoice = await sales_service.create_sale(
        db_session,
        branch_id=bid,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=ahmed,
        till_id=till.id,
    )
    assert invoice.cash_session_id == sara_drawer.id
    assert invoice.created_by == ahmed.id


async def test_a_closed_drawer_does_not_take_a_sale(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A closed session is not an open one: the gate reads status, not history."""
    bid = branch.id
    barcode = await _make_med(db_session, bid)
    cash_session = await cashier_service.open_session(
        db_session, actor=actor, branch_id=bid, opening_float=Decimal("0.00")
    )
    await cashier_service.close_session(
        db_session, actor=actor, cash_session=cash_session, counted_cash=Decimal("0.00")
    )

    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=bid,
            lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
            cashier=actor,
        )
    assert exc.value.code == "E-CSH-005"
    await db_session.rollback()


async def test_a_retry_of_a_sale_still_answers_after_its_drawer_closed(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The gate sits AFTER the idempotency replay, and this is why.

    A cashier whose submit timed out retries; meanwhile the shift closed. The
    retry must answer with the invoice that already exists (the money and stock
    moved), not with "open a drawer first" — which would tell the till the sale
    failed and invite a second one. Placing the gate before the replay is the
    easy mistake; this test fails if anyone makes it.
    """
    bid = branch.id
    barcode = await _make_med(db_session, bid)
    cash_session = await cashier_service.open_session(
        db_session, actor=actor, branch_id=bid, opening_float=Decimal("0.00")
    )
    first = await sales_service.create_sale(
        db_session,
        branch_id=bid,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=actor,
        idempotency_key="retry-after-close-0001",
    )
    await cashier_service.close_session(
        db_session, actor=actor, cash_session=cash_session, counted_cash=Decimal("30.00")
    )

    replay = await sales_service.create_sale(
        db_session,
        branch_id=bid,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=actor,
        idempotency_key="retry-after-close-0001",
    )
    assert replay.id == first.id
    assert replay.cash_session_id == cash_session.id


async def test_tendered_validation_still_refuses_bad_cash(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    bid = branch.id
    barcode = await _make_med(db_session, bid)
    await cashier_service.open_session(
        db_session, actor=actor, branch_id=bid, opening_float=Decimal("0.00")
    )

    # Tendered below the AUTHORITATIVE total -> 422, nothing persisted.
    with pytest.raises(ApiError):
        await sales_service.create_sale(
            db_session,
            branch_id=bid,
            lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],
            cashier=actor,
            tendered=Decimal("10.00"),
        )
    await db_session.rollback()
    await db_session.refresh(actor)

    # Tendered on a card sale -> 422.
    with pytest.raises(ApiError):
        await sales_service.create_sale(
            db_session,
            branch_id=bid,
            lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
            cashier=actor,
            payment_method="card",
            tendered=Decimal("100.00"),
        )
    await db_session.rollback()


async def test_close_freezes_z_numbers_and_audits_discrepancy(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    cash_session = await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("50.00")
    )
    barcode = await _make_med(db_session, branch.id)
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(3), barcode=barcode)],  # 90.00 cash
        cashier=actor,
        tendered=Decimal("100.00"),
    )

    # Counted 135 vs expected 140 -> discrepancy -5, audited independently.
    closed = await cashier_service.close_session(
        db_session,
        actor=actor,
        cash_session=cash_session,
        counted_cash=Decimal("135.00"),
        notes="عجز ٥ جنيهات",
    )
    assert closed.status == "closed"
    assert closed.expected_cash == Decimal("140.00")
    assert closed.counted_cash == Decimal("135.00")
    assert closed.discrepancy == Decimal("-5.00")
    assert closed.closing_notes == "عجز ٥ جنيهات"
    assert closed.closed_at is not None and closed.closed_by == actor.id
    assert await _audit_count(db_session, "cash_session.closed", closed.id) == 1
    assert await _audit_count(db_session, "cash_session.discrepancy", closed.id) == 1

    # Closing again -> E-CSH-002.
    with pytest.raises(ApiError) as exc:
        await cashier_service.close_session(
            db_session, actor=actor, cash_session=closed, counted_cash=Decimal(0)
        )
    assert exc.value.code == "E-CSH-002"
    await db_session.rollback()


async def test_close_balanced_drawer_has_no_discrepancy_audit(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    cash_session = await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("20.00")
    )
    closed = await cashier_service.close_session(
        db_session, actor=actor, cash_session=cash_session, counted_cash=Decimal("20.00")
    )
    assert closed.discrepancy == Decimal("0.00")
    assert await _audit_count(db_session, "cash_session.closed", closed.id) == 1
    assert await _audit_count(db_session, "cash_session.discrepancy", closed.id) == 0


async def test_day_report_buckets(db_session: AsyncSession, actor: User, branch: Branch) -> None:
    bid = branch.id
    barcode = await _make_med(db_session, bid)

    # Every sale now belongs to a drawer (E-CSH-005), so this test opens the
    # session FIRST. The `cash_outside_sessions` bucket still exists for rows
    # recorded before the gate, but a new sale can no longer land in it: that is
    # the difference between a report that counts an unattributable sale and a
    # report that cannot contain one.
    cash_session = await cashier_service.open_session(
        db_session, actor=actor, branch_id=bid, opening_float=Decimal(0)
    )
    await sales_service.create_sale(
        db_session,
        branch_id=bid,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=actor,
    )
    # 60 cash + 30 card.
    await sales_service.create_sale(
        db_session,
        branch_id=bid,
        lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],
        cashier=actor,
        tendered=Decimal("60.00"),
    )
    await sales_service.create_sale(
        db_session,
        branch_id=bid,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=actor,
        payment_method="card",
    )

    report = await cashier_service.day_report(db_session, branch_id=bid, day=pharmacy_today())
    assert report["cash_in_session"] == {"count": 2, "total": "90.00"}
    assert report["card_in_session"] == {"count": 1, "total": "30.00"}
    assert report["cash_outside_sessions"] == {"count": 0, "total": "0.00"}
    assert report["invoice_count"] == 3
    assert report["total_sales"] == "120.00"
    sessions = report["sessions"]
    assert isinstance(sessions, list) and len(sessions) == 1
    assert sessions[0]["id"] == str(cash_session.id)


# ------------------------------ P2-M7 payments reconciliation ------------------------------


async def test_cash_refund_reduces_expected_cash(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    cash_session = await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("50.00")
    )
    barcode = await _make_med(db_session, branch.id)
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(3), barcode=barcode)],  # 90.00 cash
        cashier=actor,
        tendered=Decimal("100.00"),
    )
    before = await cashier_service.session_summary(db_session, cash_session)
    assert before["cash_total"] == "90.00" and before["expected_cash"] == "140.00"

    # Return 1 of the 3 strips (30.00) for a cash refund — mid-shift.
    item = await _first_item(db_session, invoice)
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id,
                quantity=Decimal(1),
                condition="sound",
            )
        ],
        refund_method="cash",
    )

    after = await cashier_service.session_summary(db_session, cash_session)
    assert after["cash_total"] == "60.00"  # 90 sold - 30 refunded (net, from payments)
    assert after["cash_refund_count"] == 1 and after["cash_refunded"] == "30.00"
    # ONE SALE PAYMENT AND ONE REFUND MOVEMENT: cash_count is the drawer's movement total, so the refund
    # that cash_refund_count tracks separately is also one of the rows it counts. The two populations
    # each keep their own field - the screen prints the payment count as the sales tile's badge and the
    # movement total as the sentence's left-hand side.
    assert after["cash_payment_count"] == 1
    assert after["cash_refund_count"] == 1
    assert after["cash_count"] == 1
    assert after["expected_cash"] == "110.00"  # 50 float + 60 net cash
    # tendered/change stay invoice-sourced and unaffected by the refund.
    assert after["tendered_total"] == "100.00" and after["change_total"] == "10.00"


async def test_cash_expense_reduces_expected_cash(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """C5: a cash expense taken from the drawer reduces expected cash; a non-cash
    expense does not; close then reconciles with zero discrepancy."""
    cash_session = await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("50.00")
    )
    barcode = await _make_med(db_session, branch.id)
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(3), barcode=barcode)],  # 90.00 cash
        cashier=actor,
        tendered=Decimal("100.00"),
    )
    category = await expense_service.create_category(db_session, actor=actor, name_ar="نثريات")

    # A 25.00 CASH expense out of the drawer.
    await expense_service.create_expense(
        db_session,
        actor=actor,
        branch_id=branch.id,
        expense_category_id=category.id,
        amount=Decimal("25.00"),
        expense_date=pharmacy_today(),
        payment_method="cash",
    )
    # A 100.00 bank-transfer expense never touches the drawer.
    await expense_service.create_expense(
        db_session,
        actor=actor,
        branch_id=branch.id,
        expense_category_id=category.id,
        amount=Decimal("100.00"),
        expense_date=pharmacy_today(),
        payment_method="bank_transfer",
    )

    summary = await cashier_service.session_summary(db_session, cash_session)
    assert summary["cash_total"] == "90.00"
    assert summary["cash_expense_count"] == 1 and summary["cash_expenses"] == "25.00"
    # 50 float + 90 cash sales - 25 cash expense = 115 (bank-transfer excluded).
    assert summary["expected_cash"] == "115.00"

    closed = await cashier_service.close_session(
        db_session, actor=actor, cash_session=cash_session, counted_cash=Decimal("115.00")
    )
    assert closed.discrepancy == Decimal("0.00")


async def test_card_refund_reduces_card_total_only(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    cash_session = await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal(0)
    )
    barcode = await _make_med(db_session, branch.id)
    card_invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],  # 60.00 card
        cashier=actor,
        payment_method="card",
    )
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],  # 30.00 cash
        cashier=actor,
    )

    item = await _first_item(db_session, card_invoice)
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=card_invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id,
                quantity=Decimal(1),
                condition="sound",
            )
        ],
        refund_method="card",
    )

    summary = await cashier_service.session_summary(db_session, cash_session)
    assert summary["card_total"] == "30.00"  # 60 - 30 refunded
    assert summary["card_refund_count"] == 1 and summary["card_refunded"] == "30.00"
    # The cash side (and expected_cash) is untouched by a CARD refund.
    assert summary["cash_total"] == "30.00" and summary["expected_cash"] == "30.00"
    assert summary["cash_refund_count"] == 0


async def test_store_credit_refund_does_not_touch_cash_or_card(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    cash_session = await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal(0)
    )
    barcode = await _make_med(db_session, branch.id)
    # WAVE 2 / D-04: store credit needs an owner, so the sale has a customer.
    customer = await new_customer(db_session, name="عميل رصيد")
    db_session.add(customer)
    await db_session.commit()
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],  # 60.00 cash
        cashier=actor,
        customer_id=customer.id,
    )
    item = await _first_item(db_session, invoice)
    lines = [
        return_service.ReturnLine(
            invoice_item_id=item.id,
            quantity=Decimal(1),
            condition="sound",
        )
    ]

    # A CASH-PAID SALE CANNOT LEAVE AS STORE CREDIT WITHOUT A MANAGER. The drawer keeps money the
    # customer never took, and a credit appears that nothing paid for - the transaction a supervisor
    # should be looking at, which is what the returns lane's rule makes it. The refusal is the
    # control and the override is the path; both are pinned, because either alone proves half.
    with pytest.raises(ApiError) as refusal:
        await return_service.create_return(
            db_session,
            actor=actor,
            original_invoice_id=invoice.id,
            lines=lines,
            refund_method="store_credit",
        )
    assert refusal.value.code == ErrorCode.RETURN_TENDER_MISMATCH
    # No rollback: the refusal is raised before anything is written, and rolling back here would
    # discard the sale and the drawer this test set up in the same transaction.

    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=lines,
        refund_method="store_credit",
        tender_override_reason="العميل طلب رصيد بدل النقد، بموافقة المدير",
    )

    summary = await cashier_service.session_summary(db_session, cash_session)
    assert summary["cash_total"] == "60.00" and summary["expected_cash"] == "60.00"
    assert summary["cash_refund_count"] == 0 and summary["card_refund_count"] == 0
    assert summary["store_credit_refunded"] == "30.00"


async def test_close_session_discrepancy_reflects_mid_shift_refund(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """Full reconciliation: a cash refund issued BEFORE close must already be
    netted into expected_cash — closing with the exact post-refund drawer count
    balances (discrepancy 0), proving close_session picks up the corrected
    number rather than the pre-refund total."""
    cash_session = await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("50.00")
    )
    barcode = await _make_med(db_session, branch.id)
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(3), barcode=barcode)],  # 90.00 cash
        cashier=actor,
        tendered=Decimal("100.00"),
    )
    item = await _first_item(db_session, invoice)
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id,
                quantity=Decimal(1),
                condition="sound",
            )
        ],
        refund_method="cash",
    )
    # Drawer truth: 50 float + 90 sold - 30 refunded = 110, physically counted.
    closed = await cashier_service.close_session(
        db_session, actor=actor, cash_session=cash_session, counted_cash=Decimal("110.00")
    )
    assert closed.expected_cash == Decimal("110.00")
    assert closed.discrepancy == Decimal("0.00")
    assert await _audit_count(db_session, "cash_session.discrepancy", closed.id) == 0

    metadata_row = (
        await db_session.execute(
            text(
                "SELECT metadata FROM audit_logs WHERE action = 'cash_session.closed' "
                "AND entity_id = :e"
            ).bindparams(e=closed.id)
        )
    ).scalar_one()
    assert metadata_row["expected_cash"] == "110.00"


async def test_day_report_refunds_and_net_total(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    bid = branch.id
    barcode = await _make_med(db_session, bid)
    cash_session = await cashier_service.open_session(
        db_session, actor=actor, branch_id=bid, opening_float=Decimal(0)
    )
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=bid,
        lines=[SaleLine(quantity=Decimal(3), barcode=barcode)],  # 90.00 cash
        cashier=actor,
    )
    item = await _first_item(db_session, invoice)
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id,
                quantity=Decimal(1),
                condition="sound",
            )
        ],
        refund_method="cash",
    )

    report = await cashier_service.day_report(db_session, branch_id=bid, day=pharmacy_today())
    # total_sales stays GROSS (unchanged pre-existing meaning) — 90.00.
    assert report["total_sales"] == "90.00"
    assert report["refunds_cash"] == {"count": 1, "total": "30.00"}
    assert report["refunds_card"] == {"count": 0, "total": "0.00"}
    assert report["total_refunds"] == "30.00"
    assert report["net_total_sales"] == "60.00"
    sessions = report["sessions"]
    assert isinstance(sessions, list) and len(sessions) == 1
    assert sessions[0]["id"] == str(cash_session.id)


# ------------------------------ HTTP layer ------------------------------


async def _seed_role_user(
    db_session: AsyncSession, role_code: str, branch_id: uuid.UUID | None = None
) -> str:
    """A user with `role_code` and, when given, a REAL membership of `branch_id`."""
    from pharmaos_api.security.passwords import hash_password

    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    username = f"{role_code}_{uuid.uuid4().hex[:8]}"
    db_session.add(
        User(
            username=username,
            full_name=f"م {role_code}",
            password_hash=hash_password("T3st@user!"),
            role_id=role.id,
        )
    )
    if branch_id is not None:
        await db_session.flush()
        await db_session.execute(
            text(
                "INSERT INTO user_branches (user_id, branch_id) "
                "SELECT id, :b FROM users WHERE username = :u "
                "ON CONFLICT (user_id, branch_id) DO NOTHING"
            ),
            {"b": branch_id, "u": username},
        )
    await db_session.commit()
    return username


async def _login(client: httpx.AsyncClient, username: str) -> str:
    r = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "T3st@user!"}
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]["csrf_token"]


async def test_cashier_opens_and_reads_current_session(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    csrf = await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    opened = await client.post(
        "/api/v1/cashier/sessions/open",
        headers={"X-CSRF-Token": csrf},
        json={"branch_id": str(branch.id), "opening_float": "150.00"},
    )
    assert opened.status_code == 200, opened.text
    data = opened.json()["data"]
    assert data["status"] == "open" and data["opening_float"] == "150.00"

    current = await client.get(
        "/api/v1/cashier/sessions/current", params={"branch_id": str(branch.id)}
    )
    assert current.status_code == 200
    body = current.json()["data"]
    assert body["session"]["id"] == data["id"]
    assert body["summary"]["expected_cash"] == "150.00"

    dup = await client.post(
        "/api/v1/cashier/sessions/open",
        headers={"X-CSRF-Token": csrf},
        json={"branch_id": str(branch.id), "opening_float": "0"},
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "E-CSH-001"


async def test_close_permission_matrix_and_flow(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    cashier_csrf = await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    opened = await client.post(
        "/api/v1/cashier/sessions/open",
        headers={"X-CSRF-Token": cashier_csrf},
        json={"branch_id": str(branch.id), "opening_float": "75.00"},
    )
    session_id = opened.json()["data"]["id"]

    # A cashier cannot close a drawer that is not theirs (cashier.close_session). Their OWN drawer
    # is a different case: the owner may close it, because a one-person night shift has nobody else
    # to count it - that half of the matrix lives in test_drawer_one_till_and_close_retry.py.
    other_csrf = await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    denied = await client.post(
        f"/api/v1/cashier/sessions/{session_id}/close",
        headers={"X-CSRF-Token": other_csrf},
        json={"counted_cash": "75.00"},
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "E-AUTH-002"

    # The branch manager closes it (and CSRF stays mandatory).
    manager_csrf = await _login(
        client, await _seed_role_user(db_session, "branch_manager", branch.id)
    )
    no_csrf = await client.post(
        f"/api/v1/cashier/sessions/{session_id}/close", json={"counted_cash": "75.00"}
    )
    assert no_csrf.status_code == 403

    closed = await client.post(
        f"/api/v1/cashier/sessions/{session_id}/close",
        headers={"X-CSRF-Token": manager_csrf},
        json={"counted_cash": "80.00", "notes": "زيادة"},
    )
    assert closed.status_code == 200, closed.text
    data = closed.json()["data"]
    assert data["status"] == "closed"
    assert data["expected_cash"] == "75.00" and data["discrepancy"] == "5.00"


async def test_view_cash_gates_lists_and_z_report(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    # cashier lacks cashier.view_cash.
    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    denied = await client.get("/api/v1/cashier/z-report", params={"branch_id": str(branch.id)})
    assert denied.status_code == 403

    await _login(client, await _seed_role_user(db_session, "branch_manager", branch.id))
    report = await client.get("/api/v1/cashier/z-report", params={"branch_id": str(branch.id)})
    assert report.status_code == 200, report.text
    body = report.json()["data"]
    assert body["date"] == pharmacy_today().isoformat()
    assert "total_sales" in body and "sessions" in body

    listed = await client.get(
        "/api/v1/cashier/sessions",
        params={"branch_id": str(branch.id), "day": pharmacy_today().isoformat()},
    )
    assert listed.status_code == 200
    for row in listed.json()["data"]:
        assert "cashier_username" in row
