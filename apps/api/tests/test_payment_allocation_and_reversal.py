"""One payment can settle several invoices, and a payment is undone by a movement.

Two things the spec asks for, and they depend on each other:

* ONE PAYMENT ACROSS SEVERAL INVOICES - a single collection settles more than one
  document, and which ones is RECORDED (`customer_payment_allocations`) rather than
  re-derived at read time. The per-invoice answer is then a fact: the ageing report
  reads what the cashier took, and a reversal has something exact to undo.
* REVERSAL AS A MOVEMENT - deleting a financial record is forbidden, so undoing a
  collection writes its opposite (a positive `collection_reversal` entry plus a
  negative payment row) and leaves the original exactly where it was.

The invariant that ties them together and makes both checkable: a collection's
allocations sum to the collection's own amount, and the ageing documents always add
up to the balance the same report prints.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import Branch, Customer, User
from pharmaos_api.services import cashier_service, receivables_service, sales_service
from pharmaos_api.services.sales_service import PaymentLine, SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.customer_support import new_customer
from tests.drawer_support import open_drawer_for_username
from tests.test_pos_api import _seed_role_user
from tests.test_reports_m1 import _make_med


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def seller(db_session: AsyncSession, branch: Branch) -> User:
    username = await _seed_role_user(db_session, "super_admin", branch.id)
    await open_drawer_for_username(db_session, username, branch.id)
    return (await db_session.execute(select(User).where(User.username == username))).scalar_one()


async def _two_credit_sales(
    db_session: AsyncSession, branch: Branch, seller: User
) -> tuple[Customer, uuid.UUID, uuid.UUID]:
    customer = await new_customer(db_session, name="عميل الفواتير", credit_limit=Decimal("500.00"))
    await db_session.commit()
    barcode = await _make_med(db_session, branch.id)
    ids = []
    for _ in range(2):
        invoice = await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],
            cashier=seller,
            customer_id=customer.id,
            payments=[PaymentLine(method="credit")],
        )
        ids.append(invoice.id)
    await db_session.commit()
    return customer, ids[0], ids[1]


async def _allocations(db_session: AsyncSession, collection_entry_id: uuid.UUID) -> dict:
    rows = (
        await db_session.execute(
            text(
                "SELECT invoice_id, amount FROM customer_payment_allocations "
                "WHERE collection_entry_id = :c AND NOT is_deleted"
            ).bindparams(c=collection_entry_id)
        )
    ).all()
    return {str(r[0]): Decimal(str(r[1])) for r in rows}


async def test_one_collection_settles_both_invoices_and_says_so(
    db_session: AsyncSession, branch: Branch, seller: User
) -> None:
    customer, first, second = await _two_credit_sales(db_session, branch, seller)

    result = await receivables_service.collect(
        db_session,
        actor=seller,
        customer_id=customer.id,
        branch_id=branch.id,
        amount=Decimal("120.00"),
        method="cash",
    )
    await db_session.commit()

    recorded = await _allocations(db_session, uuid.UUID(result["entry_id"]))
    assert recorded == {
        str(first): Decimal("60.00"),
        str(second): Decimal("60.00"),
    }, f"one payment of 120 did not record settling both invoices: {recorded}"
    assert sum(recorded.values()) == Decimal("120.00")

    payload = await receivables_service.ageing(db_session, customer_id=customer.id)
    assert payload["allocation"] == "recorded"
    assert {d["invoice_id"]: d["outstanding"] for d in payload["documents"]} == {
        str(first): "0.00",
        str(second): "0.00",
    }
    assert Decimal(payload["outstanding_total"]) - Decimal(payload["unapplied_credit"]) == (
        Decimal(payload["balance"])
    )


async def test_a_named_invoice_is_paid_before_the_older_one(
    db_session: AsyncSession, branch: Branch, seller: User
) -> None:
    """The cashier can say which invoice the customer is paying; the rest still FIFO."""
    customer, first, second = await _two_credit_sales(db_session, branch, seller)

    result = await receivables_service.collect(
        db_session,
        actor=seller,
        customer_id=customer.id,
        branch_id=branch.id,
        amount=Decimal("90.00"),
        method="card",
        invoice_ids=[second],
    )
    await db_session.commit()

    recorded = await _allocations(db_session, uuid.UUID(result["entry_id"]))
    assert recorded == {
        str(second): Decimal("60.00"),
        str(first): Decimal("30.00"),
    }, "the named invoice was not paid first, or the remainder did not go to the oldest"

    payload = await receivables_service.ageing(db_session, customer_id=customer.id)
    outstanding = {d["invoice_id"]: d["outstanding"] for d in payload["documents"]}
    assert outstanding == {str(first): "30.00", str(second): "0.00"}
    assert Decimal(payload["outstanding_total"]) == Decimal(payload["balance"]) == Decimal("30.00")


async def test_a_collection_written_before_the_table_still_reads_by_the_rule(
    db_session: AsyncSession, branch: Branch, seller: User
) -> None:
    """A converted or pre-20261222000400 collection has no rows: say so, and use the rule."""
    customer, first, second = await _two_credit_sales(db_session, branch, seller)
    await db_session.execute(
        text(
            "INSERT INTO customer_ledger_entries (branch_id, customer_id, entry_type, amount, "
            "method, business_day) VALUES (:b, :c, 'collection', -60.00, 'cash', "
            "CAST(:d AS date))"
        ).bindparams(b=branch.id, c=customer.id, d=pharmacy_today())
    )
    await db_session.commit()

    payload = await receivables_service.ageing(db_session, customer_id=customer.id)
    assert payload["allocation"] == "oldest_document_first", (
        "a collection with no recorded split must say it was allocated by rule, not pretend "
        "it recorded one"
    )
    outstanding = {d["invoice_id"]: d["outstanding"] for d in payload["documents"]}
    assert outstanding == {str(first): "0.00", str(second): "60.00"}


async def test_reversing_a_collection_is_a_movement_and_the_original_stays(
    db_session: AsyncSession, branch: Branch, seller: User
) -> None:
    customer, first, second = await _two_credit_sales(db_session, branch, seller)
    collected = await receivables_service.collect(
        db_session,
        actor=seller,
        customer_id=customer.id,
        branch_id=branch.id,
        amount=Decimal("60.00"),
        method="wallet",
    )
    await db_session.commit()
    original_id = uuid.UUID(collected["entry_id"])
    assert await receivables_service.balance(db_session, customer.id) == Decimal("60.00")

    reversal = await receivables_service.reverse_collection(
        db_session, actor=seller, entry_id=original_id, reason="العميل لم يحوّل فعلاً"
    )
    await db_session.commit()

    # The original row is untouched: same amount, same type, still there.
    original = (
        await db_session.execute(
            text(
                "SELECT amount, entry_type, is_deleted FROM customer_ledger_entries WHERE id = :i"
            ).bindparams(i=original_id)
        )
    ).one()
    assert Decimal(str(original[0])) == Decimal("-60.00")
    assert (
        original[1] == "collection" and original[2] is False
    ), "the collection was edited or deleted instead of being reversed"

    assert reversal["reverses"] == str(original_id)
    assert Decimal(reversal["amount"]) == Decimal("60.00")
    assert await receivables_service.balance(db_session, customer.id) == Decimal(
        "120.00"
    ), "the reversal did not put the debt back"

    # The money left the same way it came in, as its own payment row.
    money = (
        await db_session.execute(
            text(
                "SELECT amount, method FROM payments WHERE ledger_entry_id = :e AND NOT is_deleted"
            ).bindparams(e=uuid.UUID(reversal["entry_id"]))
        )
    ).one()
    assert Decimal(str(money[0])) == Decimal("-60.00") and money[1] == "wallet"

    # ONE FACT, TWO FIELDS, AND THEY HAVE TO AGREE. The constraint reads `reversal_reason`; the
    # timeline and the printed ledger read `note`. A writer that fills one and not the other either
    # trips the constraint or leaves the reader with a blank line, and a writer that fills both from
    # different values leaves two answers to one question. Asserted, not assumed.
    reason_row = (
        await db_session.execute(
            text(
                "SELECT reversal_reason, note FROM customer_ledger_entries WHERE id = :i"
            ).bindparams(i=uuid.UUID(reversal["entry_id"]))
        )
    ).one()
    assert reason_row[0] == "العميل لم يحوّل فعلاً", "the reversal row does not carry its reason"
    assert reason_row[1] == "العميل لم يحوّل فعلاً", "the reversal row lost its note"
    assert (
        reason_row[0] == reason_row[1]
    ), "reversal_reason and note disagree about why the money went back"

    payload = await receivables_service.ageing(db_session, customer_id=customer.id)
    assert Decimal(payload["outstanding_total"]) == Decimal(payload["balance"]) == Decimal("120.00")
    assert {d["invoice_id"]: d["outstanding"] for d in payload["documents"]} == {
        str(first): "60.00",
        str(second): "60.00",
    }, "the reversed collection is still being counted as paid"

    # The day report shows the collection and its reversal as two lines. This assertion used
    # to demand they NET to 0.00, the presentation defect the split fixed: 60 in and 60 back
    # out is two movements, and count 2 / total 0.00 says nothing happened twice.
    day = await cashier_service.day_report(db_session, branch_id=branch.id, day=pharmacy_today())
    assert day["collections_wallet"] == {"count": 1, "total": "60.00"}, "what came in"
    assert day["collection_reversals_wallet"] == {
        "count": 1,
        "total": "60.00",
    }, "what went back out"


async def test_a_collection_cannot_be_reversed_twice(
    db_session: AsyncSession, branch: Branch, seller: User
) -> None:
    customer, _, _ = await _two_credit_sales(db_session, branch, seller)
    collected = await receivables_service.collect(
        db_session,
        actor=seller,
        customer_id=customer.id,
        branch_id=branch.id,
        amount=Decimal("60.00"),
        method="cash",
    )
    await db_session.commit()
    await receivables_service.reverse_collection(
        db_session, actor=seller, entry_id=uuid.UUID(collected["entry_id"]), reason="خطأ في التحصيل"
    )
    await db_session.commit()

    with pytest.raises(ApiError) as refused:
        await receivables_service.reverse_collection(
            db_session,
            actor=seller,
            entry_id=uuid.UUID(collected["entry_id"]),
            reason="مرة أخرى",
        )
    # THE RETRY IS TOLD THE REVERSAL STANDS, and the shape is the one the money routes were brought
    # to tonight: 409, naming the reversal that exists, saying the money went back once and there is
    # nothing to retry. A 422 "already been reversed" leaves the caller unable to tell "I did this"
    # from "I did something wrong", and the next move after "wrong" is a hand-written second refund.
    assert refused.value.http_status == 409, refused.value.http_status
    assert "was reversed already" in refused.value.message
    assert "There is nothing to retry." in refused.value.message
    assert refused.value.details["reversal_entry_id"], refused.value.details
    await db_session.rollback()


async def test_two_entries_written_in_one_transaction_keep_the_order_they_were_written(
    db_session: AsyncSession, branch: Branch
) -> None:
    """The tie the allocation rule used to break with a random uuid.

    `created_at` is server_default NOW(), the transaction's start time, so two entries one request
    writes carry the same value to the microsecond and the old read fell through to `id` - a random
    uuid. Here the SECOND-written row is given the SMALLER id on purpose, so the old order and the
    written order disagree every time instead of half the time. On the tree before 20261223001100
    this test fails, and it fails for the reason it names; with the sequence column it passes
    because the read now asks the rows what order they were written in.

    Why it matters beyond a list: `_walk_ledger` allocates a collection oldest-document-first, so an
    order that comes from a coin toss settles a different invoice on a different run.
    """
    customer = await new_customer(
        db_session, name="عميل ترتيب الدفتر", credit_limit=Decimal("500.00")
    )
    # Unique per run (the ledger is append-only and a run leaves its rows behind), and the top bit
    # is forced so the FIRST-written row always carries the HIGHER id: the old order and the written
    # order then disagree every time rather than half the time.
    first_written = uuid.UUID(int=uuid.uuid4().int | (1 << 126))
    second_written = uuid.UUID(int=uuid.uuid4().int & ~(1 << 126))
    day = pharmacy_today()
    # One transaction, one business_day: nothing but the sequence can order these two rows.
    for entry_id, amount in (
        (first_written, Decimal("-100.00")),
        (second_written, Decimal("-50.00")),
    ):
        await db_session.execute(
            text(
                "INSERT INTO customer_ledger_entries (id, branch_id, customer_id, entry_type, "
                "amount, method, business_day) VALUES (:id, :b, :c, 'collection', :a, 'cash', "
                "CAST(:d AS date))"
            ).bindparams(id=entry_id, b=branch.id, c=customer.id, a=amount, d=day)
        )
    await db_session.commit()

    rows = await receivables_service._ledger_rows(  # noqa: SLF001 - the read under test
        db_session, customer.id
    )
    assert [row.id for row in rows] == [first_written, second_written], (
        "the ledger is not in the order it was written, so a collection can settle a different "
        "document on a different run"
    )
