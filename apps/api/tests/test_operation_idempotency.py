"""F-05 — a retry key on every movement that posts money or stock.

The rule (services/idempotency.py): the same key with the same request returns
the document it already created; the same key with a different request is a 409;
no key at all is refused. A sale has had this since F-004; these are the
movements that could still be done twice by a double-click or a retry after a
timeout.

The case that matters is not "two calls, two rows" — it is that the SECOND call
changes nothing: no second credit note, no second stock movement, no second
payment. So each test asserts the row count and the stock/payment position, not
only the returned id.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    Branch,
    CashMovement,
    Customer,
    CustomerLedgerEntry,
    Exchange,
    Expense,
    InvoiceItem,
    Medication,
    MedicationBarcode,
    MedicationBatch,
    MedicationPackaging,
    ParkedSale,
    Payment,
    Return,
    User,
)
from pharmaos_api.services import (
    cashier_service,
    exchange_service,
    expense_service,
    idempotency,
    inventory_service,
    parked_sale_service,
    receivables_service,
    return_service,
    sales_service,
)
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.customer_support import new_customer
from tests.drawer_support import open_drawer


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture(autouse=True)
async def _drawer(db_session: AsyncSession, actor, branch) -> None:
    """A sale belongs to an open drawer (17 Dec): open one for every test here.

    With a real float and only when none is open: two tests in this file open
    their own drawer through _open_drawer (they pay cash OUT, and every outflow
    goes through require_drawer_covers, so a zero float would refuse them with
    E-CSH-003). Opening a second one here would be E-CSH-001 instead, so the
    fixture defers to theirs.
    """
    from pharmaos_api.services import cashier_service as _cs

    if await _cs.get_open_session(db_session, branch_id=branch.id, cashier_id=actor.id) is None:
        await open_drawer(db_session, actor, branch.id, Decimal("500.00"))


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _make_med(db_session: AsyncSession, *, price: str) -> tuple[uuid.UUID, str]:
    unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('علبة') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = Medication(
        trade_name=f"Idem {uuid.uuid4().hex[:8]}", trade_name_ar="صنف", is_medicine=True
    )
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        qty_in_parent=None,
        selling_price=Decimal(price),
        is_default_sale=True,
    )
    db_session.add(box)
    await db_session.flush()
    barcode = f"627{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=box.id, barcode=barcode))
    await db_session.commit()
    return med.id, barcode


async def _receive(
    db_session: AsyncSession, actor: User, branch: Branch, med_id: uuid.UUID, qty: str
) -> MedicationBatch:
    return await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=med_id,
        batch_number=f"B-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal(qty),
        purchase_price=Decimal("1.00"),
    )


async def _sell(db_session: AsyncSession, actor: User, branch: Branch, barcode: str, qty: str):
    return await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(qty), barcode=barcode)],
        cashier=actor,
    )


async def _first_item(db_session: AsyncSession, invoice_id: uuid.UUID) -> InvoiceItem:
    item = (
        (await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice_id)))
        .scalars()
        .first()
    )
    assert item is not None
    return item


async def _cached(db_session: AsyncSession, branch: Branch, med_id: uuid.UUID) -> Decimal:
    return Decimal(
        (
            await db_session.execute(
                text(
                    "SELECT cached_quantity FROM branch_inventory "
                    "WHERE branch_id = :b AND medication_id = :m"
                ).bindparams(b=branch.id, m=med_id)
            )
        ).scalar_one()
    )


async def _stock_position(
    db_session: AsyncSession, branch: Branch, med_id: uuid.UUID
) -> dict[str, object]:
    """Everything a return moves, in one reading, so a retry can be compared to it.

    Why not "how many quarantined batches exist": since F-14 (20261217001000) a
    return credits the LOT IT WAS SOLD FROM and holds the returned units on that
    row (held_quantity) instead of parking them in a new quarantined batch. A test
    that counted quarantined batches therefore read 0 for a return that had
    happened correctly - which is how this file came to be reported as "a retried
    return writes nothing" when the credit note, its line, its movement and its
    refund were all there. The position below is what a return actually writes: one
    row per lot, the returned units held, one return_in movement.
    """
    rows = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) AS n, COALESCE(SUM(quantity), 0) AS qty, "
                "COALESCE(SUM(held_quantity), 0) AS held "
                "FROM medication_batches "
                "WHERE branch_id = :b AND medication_id = CAST(:m AS uuid) AND NOT is_deleted"
            ).bindparams(b=branch.id, m=str(med_id))
        )
    ).one()
    movements = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM stock_movements sm "
                "JOIN medication_batches mb ON mb.id = sm.batch_id "
                "WHERE sm.branch_id = :b AND mb.medication_id = CAST(:m AS uuid) "
                "AND sm.movement_type = 'return_in'"
            ).bindparams(b=branch.id, m=str(med_id))
        )
    ).scalar_one()
    return {
        "batch_rows": int(rows.n),
        "quantity": str(Decimal(rows.qty)),
        "held": str(Decimal(rows.held)),
        "return_in_movements": int(movements),
    }


async def _refunds(db_session: AsyncSession, return_id: uuid.UUID) -> int:
    return int(
        (
            await db_session.execute(
                select(func.count()).select_from(Payment).where(Payment.return_id == return_id)
            )
        ).scalar_one()
    )


async def _return_rows(db_session: AsyncSession, key: str) -> int:
    return int(
        (
            await db_session.execute(
                select(func.count()).select_from(Return).where(Return.idempotency_key == key)
            )
        ).scalar_one()
    )


async def _sell_two_of(
    db_session: AsyncSession, actor: User, branch: Branch
) -> tuple[uuid.UUID, uuid.UUID, InvoiceItem]:
    med_id, barcode = await _make_med(db_session, price="50.00")
    await _receive(db_session, actor, branch, med_id, "10")
    invoice = await _sell(db_session, actor, branch, barcode, "4")
    item = await _first_item(db_session, invoice.id)
    return med_id, invoice.id, item


# ------------------------------ returns ------------------------------


async def test_a_retried_return_creates_one_credit_note_and_one_stock_movement(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    med_id, invoice_id, item = await _sell_two_of(db_session, actor, branch)
    key = f"ret-{uuid.uuid4().hex[:12]}"

    first = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice_id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id,
                quantity=Decimal(2),
                condition="sound",
            )
        ],
        reason="تالف",
        idempotency_key=key,
    )
    second = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice_id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id,
                quantity=Decimal(2),
                condition="sound",
            )
        ],
        reason="تالف",
        idempotency_key=key,
    )

    # The FIRST attempt wrote everything a return writes. Asserted positively,
    # because the defect this guards against is a return that writes NOTHING and
    # still answers 200 - a test that only counted duplicates would pass on it.
    assert await _return_rows(db_session, key) == 1
    assert await _refunds(db_session, first.id) == 1
    after_first = await _stock_position(db_session, branch, med_id)
    assert after_first == {
        "batch_rows": 1,  # the lot it was sold from, not a row per returned unit
        "quantity": "8.000",  # 10 received - 4 sold + 2 returned
        "held": "0.000",  # a sound return is restocked sellable: nothing is held
        "return_in_movements": 1,
    }

    # ...and the RETRY changed nothing: same document, same stock, same refund.
    assert second.id == first.id
    assert await _stock_position(db_session, branch, med_id) == after_first
    assert await _return_rows(db_session, key) == 1
    assert await _refunds(db_session, first.id) == 1


async def test_a_different_key_is_a_second_return(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    med_id, invoice_id, item = await _sell_two_of(db_session, actor, branch)

    first = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice_id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id,
                quantity=Decimal(1),
                condition="sound",
            )
        ],
        idempotency_key=f"ret-{uuid.uuid4().hex[:12]}",
    )
    second = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice_id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id,
                quantity=Decimal(1),
                condition="sound",
            )
        ],
        idempotency_key=f"ret-{uuid.uuid4().hex[:12]}",
    )

    assert second.id != first.id
    # Two real returns: two credit notes, two refunds, and two units back in the
    # SAME lot - one row per lot, whichever way it is returned.
    assert await _stock_position(db_session, branch, med_id) == {
        "batch_rows": 1,
        "quantity": "8.000",
        "held": "0.000",
        "return_in_movements": 2,
    }
    assert await _refunds(db_session, first.id) == 1
    assert await _refunds(db_session, second.id) == 1


async def test_the_same_key_with_a_different_request_conflicts(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    _, invoice_id, item = await _sell_two_of(db_session, actor, branch)
    key = f"ret-{uuid.uuid4().hex[:12]}"

    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice_id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id,
                quantity=Decimal(1),
                condition="sound",
            )
        ],
        idempotency_key=key,
    )

    with pytest.raises(ApiError) as caught:
        await return_service.create_return(
            db_session,
            actor=actor,
            original_invoice_id=invoice_id,
            lines=[
                return_service.ReturnLine(
                    invoice_item_id=item.id,
                    quantity=Decimal(2),
                    condition="sound",
                )
            ],
            idempotency_key=key,
        )
    assert caught.value.code == ErrorCode.SYNC_CONFLICT
    assert await _return_rows(db_session, key) == 1


async def test_a_return_without_a_key_still_works_for_internal_callers(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The exchange path keys its own row and calls this with no key.

    The router is where a key is required (E-IDM-001); the service keeps the
    door open for a caller that is already inside a keyed transaction.
    """
    _, invoice_id, item = await _sell_two_of(db_session, actor, branch)

    credit = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice_id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id,
                quantity=Decimal(1),
                condition="sound",
            )
        ],
    )

    assert credit.idempotency_key is None


# ------------------------------ parked carts ------------------------------

CART: dict[str, object] = {"lines": [{"barcode": "6270000000001", "quantity": 2}], "version": 1}


async def test_a_retried_park_leaves_one_cart(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    key = f"prk-{uuid.uuid4().hex[:12]}"
    first = await parked_sale_service.park(
        db_session, actor=actor, branch_id=branch.id, cart=CART, idempotency_key=key
    )
    second = await parked_sale_service.park(
        db_session, actor=actor, branch_id=branch.id, cart=CART, idempotency_key=key
    )

    assert second.id == first.id
    rows = (
        (await db_session.execute(select(ParkedSale).where(ParkedSale.idempotency_key == key)))
        .scalars()
        .all()
    )
    assert len(rows) == 1


async def test_a_different_key_parks_a_second_cart(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    first = await parked_sale_service.park(
        db_session,
        actor=actor,
        branch_id=branch.id,
        cart=CART,
        idempotency_key=f"prk-{uuid.uuid4().hex[:12]}",
    )
    second = await parked_sale_service.park(
        db_session,
        actor=actor,
        branch_id=branch.id,
        cart=CART,
        idempotency_key=f"prk-{uuid.uuid4().hex[:12]}",
    )

    assert second.id != first.id


async def test_the_same_park_key_with_a_different_cart_conflicts(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    key = f"prk-{uuid.uuid4().hex[:12]}"
    await parked_sale_service.park(
        db_session, actor=actor, branch_id=branch.id, cart=CART, idempotency_key=key
    )

    with pytest.raises(ApiError) as caught:
        await parked_sale_service.park(
            db_session,
            actor=actor,
            branch_id=branch.id,
            cart={"lines": [{"barcode": "6270000000002", "quantity": 1}], "version": 1},
            idempotency_key=key,
        )
    assert caught.value.code == ErrorCode.SYNC_CONFLICT


# ------------------------------ drawer movements ------------------------------


async def _open_drawer(db_session: AsyncSession, actor: User, branch: Branch):
    """The drawer this test sells and pays out of (500.00 float), or the open one."""
    existing = await cashier_service.get_open_session(
        db_session, branch_id=branch.id, cashier_id=actor.id
    )
    if existing is not None:
        return existing
    return await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("500.00")
    )


async def _movements(db_session: AsyncSession, session_id: uuid.UUID) -> list[CashMovement]:
    return list(
        (
            await db_session.execute(
                select(CashMovement).where(CashMovement.cash_session_id == session_id)
            )
        )
        .scalars()
        .all()
    )


async def test_a_retried_pay_out_leaves_the_drawer_once(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    drawer = await _open_drawer(db_session, actor, branch)
    key = f"mv-{uuid.uuid4().hex[:12]}"

    first = await cashier_service.record_movement(
        db_session,
        actor=actor,
        cash_session=drawer,
        direction="out",
        amount=Decimal("50.00"),
        reason_code="safe_drop",
        note="إيداع الخزنة",
        idempotency_key=key,
    )
    second = await cashier_service.record_movement(
        db_session,
        actor=actor,
        cash_session=drawer,
        direction="out",
        amount=Decimal("50.00"),
        reason_code="safe_drop",
        note="إيداع الخزنة",
        idempotency_key=key,
    )

    assert second.id == first.id
    assert len(await _movements(db_session, drawer.id)) == 1
    summary = await cashier_service.session_summary(db_session, drawer)
    assert Decimal(str(summary["expected_cash"])) == Decimal("450.00")


async def test_a_different_key_moves_the_drawer_twice(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    drawer = await _open_drawer(db_session, actor, branch)
    for _ in range(2):
        await cashier_service.record_movement(
            db_session,
            actor=actor,
            cash_session=drawer,
            direction="out",
            amount=Decimal("25.00"),
            reason_code="safe_drop",
            note=None,
            idempotency_key=f"mv-{uuid.uuid4().hex[:12]}",
        )

    assert len(await _movements(db_session, drawer.id)) == 2
    summary = await cashier_service.session_summary(db_session, drawer)
    assert Decimal(str(summary["expected_cash"])) == Decimal("450.00")


# ------------------------------ expenses ------------------------------


async def _category(db_session: AsyncSession, actor: User) -> uuid.UUID:
    category = await expense_service.create_category(
        db_session, actor=actor, name_ar=f"مصروف {uuid.uuid4().hex[:6]}"
    )
    return category.id


async def _expenses(db_session: AsyncSession, key: str) -> int:
    return int(
        (
            await db_session.execute(
                select(func.count()).select_from(Expense).where(Expense.idempotency_key == key)
            )
        ).scalar_one()
    )


async def test_a_retried_expense_is_booked_once(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    category_id = await _category(db_session, actor)
    key = f"exp-{uuid.uuid4().hex[:12]}"
    today = pharmacy_today()

    first = await expense_service.create_expense(
        db_session,
        actor=actor,
        branch_id=branch.id,
        expense_category_id=category_id,
        amount=Decimal("120.00"),
        expense_date=today,
        description="كهرباء",
        payment_method="cash",
        idempotency_key=key,
    )
    second = await expense_service.create_expense(
        db_session,
        actor=actor,
        branch_id=branch.id,
        expense_category_id=category_id,
        amount=Decimal("120.00"),
        expense_date=today,
        description="كهرباء",
        payment_method="cash",
        idempotency_key=key,
    )

    assert second.id == first.id
    assert await _expenses(db_session, key) == 1


async def test_a_different_expense_key_books_a_second_expense(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    category_id = await _category(db_session, actor)
    for _ in range(2):
        await expense_service.create_expense(
            db_session,
            actor=actor,
            branch_id=branch.id,
            expense_category_id=category_id,
            amount=Decimal("10.00"),
            expense_date=pharmacy_today(),
            payment_method="card",
            idempotency_key=f"exp-{uuid.uuid4().hex[:12]}",
        )

    count = int(
        (
            await db_session.execute(
                select(func.count()).select_from(Expense).where(Expense.amount == Decimal("10.00"))
            )
        ).scalar_one()
    )
    assert count >= 2


# ------------------------------ exchanges ------------------------------


async def _exchange_args(db_session: AsyncSession, actor: User, branch: Branch):
    """A sold invoice to trade in, and a second item to trade for."""
    med_id, invoice_id, item = await _sell_two_of(db_session, actor, branch)
    other_id, other_barcode = await _make_med(db_session, price="20.00")
    await _receive(db_session, actor, branch, other_id, "10")
    return invoice_id, item, other_barcode


async def test_a_retried_exchange_refunds_and_sells_once(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    invoice_id, item, other_barcode = await _exchange_args(db_session, actor, branch)
    key = f"exc-{uuid.uuid4().hex[:12]}"

    async def run() -> dict[str, object]:
        return await exchange_service.create_exchange(
            db_session,
            actor=actor,
            branch_id=branch.id,
            original_invoice_id=invoice_id,
            return_lines=[
                return_service.ReturnLine(
                    invoice_item_id=item.id,
                    quantity=Decimal(1),
                    condition="sound",
                )
            ],
            new_lines=[sales_service.SaleLine(quantity=Decimal(1), barcode=other_barcode)],
            payments=[],
            refund_method="cash",
            idempotency_key=key,
        )

    first = await run()
    second = await run()

    assert second["exchange_id"] == first["exchange_id"]
    rows = (
        (await db_session.execute(select(Exchange).where(Exchange.idempotency_key == key)))
        .scalars()
        .all()
    )
    assert len(rows) == 1


async def test_a_different_exchange_key_is_a_second_exchange(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    invoice_id, item, other_barcode = await _exchange_args(db_session, actor, branch)

    async def run() -> dict[str, object]:
        return await exchange_service.create_exchange(
            db_session,
            actor=actor,
            branch_id=branch.id,
            original_invoice_id=invoice_id,
            return_lines=[
                return_service.ReturnLine(
                    invoice_item_id=item.id,
                    quantity=Decimal(1),
                    condition="sound",
                )
            ],
            new_lines=[sales_service.SaleLine(quantity=Decimal(1), barcode=other_barcode)],
            payments=[],
            refund_method="cash",
            idempotency_key=f"exc-{uuid.uuid4().hex[:12]}",
        )

    first = await run()
    second = await run()

    assert second["exchange_id"] != first["exchange_id"]


# ------------------------------ debt collections ------------------------------


async def _indebted_customer(
    db_session: AsyncSession, actor: User, branch: Branch
) -> tuple[Customer, uuid.UUID]:
    """A customer who owes 40.00 on a credit sale."""
    customer = await new_customer(db_session, name=f"عميل {uuid.uuid4().hex[:6]}", is_active=True)
    customer.credit_limit = Decimal("500.00")
    db_session.add(customer)
    await db_session.commit()

    med_id, barcode = await _make_med(db_session, price="40.00")
    await _receive(db_session, actor, branch, med_id, "5")
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=actor,
        customer_id=customer.id,
        payments=[sales_service.PaymentLine(method="credit")],
    )
    return customer, med_id


async def _collections(db_session: AsyncSession, key: str) -> int:
    return int(
        (
            await db_session.execute(
                select(func.count())
                .select_from(CustomerLedgerEntry)
                .where(CustomerLedgerEntry.idempotency_key == key)
            )
        ).scalar_one()
    )


async def test_a_retried_collection_takes_the_money_once(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    customer, _ = await _indebted_customer(db_session, actor, branch)
    key = f"col-{uuid.uuid4().hex[:12]}"

    first = await receivables_service.collect(
        db_session,
        actor=actor,
        customer_id=customer.id,
        branch_id=branch.id,
        amount=Decimal("15.00"),
        method="cash",
        idempotency_key=key,
    )
    second = await receivables_service.collect(
        db_session,
        actor=actor,
        customer_id=customer.id,
        branch_id=branch.id,
        amount=Decimal("15.00"),
        method="cash",
        idempotency_key=key,
    )

    assert second["entry_id"] == first["entry_id"]
    assert await _collections(db_session, key) == 1
    # The debt fell by one collection, not two.
    assert await receivables_service.balance(db_session, customer.id) == Decimal("25.00")


async def test_a_different_collection_key_takes_the_money_twice(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    customer, _ = await _indebted_customer(db_session, actor, branch)

    for _ in range(2):
        await receivables_service.collect(
            db_session,
            actor=actor,
            customer_id=customer.id,
            branch_id=branch.id,
            amount=Decimal("15.00"),
            method="cash",
            idempotency_key=f"col-{uuid.uuid4().hex[:12]}",
        )

    assert await receivables_service.balance(db_session, customer.id) == Decimal("10.00")


# --- where the key comes from, without a database ---------------------------------
#
# The selection rule (body field or header, body wins) used to exist three times: in
# the shared module, inline in the sale route, and not at all on the goods-in receipt.
# These tests pin the one implementation both routes now call. They need no fixtures,
# which is the point: a rule this small should be provable in milliseconds.


def test_read_key_takes_the_key_from_either_place_and_the_body_wins() -> None:
    assert idempotency.read_key(body_key="body-key-01", header_key=None) == "body-key-01"
    assert idempotency.read_key(body_key=None, header_key="header-key-1") == "header-key-1"
    # A screen that sends both is not ambiguous: the body describes the request.
    assert idempotency.read_key(body_key="body-key-01", header_key="header-key-1") == "body-key-01"
    assert idempotency.read_key(body_key="  padded-key-01  ", header_key=None) == "padded-key-01"
    # Padding is stripped before the length rule, so a key that only clears 8 characters WITH its
    # padding is still short. The line above used to read body_key="  padded  " and expect
    # "padded", which contradicts test_both_readers_apply_the_same_length_rule two tests down -
    # the same rule cannot accept a 6-character key there and refuse "short" here.
    with pytest.raises(ApiError) as short_after_strip:
        idempotency.read_key(body_key="  padded  ", header_key=None)
    assert short_after_strip.value.code is ErrorCode.VALIDATION_FAILED


def test_read_key_returns_none_when_the_client_sent_none() -> None:
    # None, not an error: requiredness is the route's decision, not this helper's.
    assert idempotency.read_key(body_key=None, header_key=None) is None
    assert idempotency.read_key(body_key="   ", header_key="") is None


def test_normalize_key_still_refuses_a_missing_key() -> None:
    with pytest.raises(ApiError) as missing:
        idempotency.normalize_key(body_key=None, header_key=None)
    assert missing.value.code is ErrorCode.IDEMPOTENCY_KEY_REQUIRED
    assert missing.value.http_status == 400


def test_both_readers_apply_the_same_length_rule() -> None:
    for key in ("short", "x" * 81):
        with pytest.raises(ApiError) as from_read:
            idempotency.read_key(body_key=key, header_key=None)
        with pytest.raises(ApiError) as from_normalize:
            idempotency.normalize_key(body_key=key, header_key=None)
        assert from_read.value.code is ErrorCode.VALIDATION_FAILED
        assert from_normalize.value.code is ErrorCode.VALIDATION_FAILED
        assert from_read.value.http_status == from_normalize.value.http_status == 422
