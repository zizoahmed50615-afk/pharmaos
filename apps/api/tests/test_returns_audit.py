"""The return path read as code, not as a screen: the four invariants no frame can show.

Written after an outside audit of the POS page found six state-and-timing defects that four
seats scoring 36 frames per round could not see. The same question applied here: what can go
wrong on the return path that a photograph of a correct screen cannot reveal?

Each test names the invariant, the line that is supposed to hold it, and - where the answer
today is "nothing stops it" - says so in the assertion message rather than passing quietly.
"""

from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import Branch, MedicationBatch, User
from pharmaos_api.services import return_service
from tests.test_returns_m7 import (  # noqa: F401  (fixtures + helpers)
    _cached,
    _first_item,
    _make_med,
    _receive,
    _sell,
    actor,
    branch,
)


async def _sell_paid_by_card(db_session, actor, branch, barcode, qty):  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_returns_m7), branch (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
    """The same sale as the shared `_sell`, paid by CARD.

    A LOCAL COPY ON PURPOSE. The shared helper lives in another lane's file and rings every sale
    in three files; changing it to take a tender would change what those three files prove, and
    a shared fixture edited by one lane is how a second file goes red for a reason nobody can
    find. `create_sale` already takes `payment_method` (sales_service.py:559), so the copy is
    four lines and the precondition is the test's own.

    Without it the card-refund test failed on its own guard on every run, which is a red test
    that teaches people to ignore the file.
    """
    from pharmaos_api.services import cashier_service, sales_service
    from pharmaos_api.services.sales_service import SaleLine
    from tests.drawer_support import open_drawer

    if (
        await cashier_service.get_open_session(db_session, branch_id=branch.id, cashier_id=actor.id)
        is None
    ):
        # A DRAWER WITH CASH IN IT. A card sale adds none, so a refund from a drawer opened at
        # 0.00 is refused by require_drawer_covers - correctly, and that refusal would mask
        # every assertion the override test makes. Overriding the tender does not conjure cash.
        await open_drawer(db_session, actor, branch.id, opening_float=Decimal("100.00"))
    return await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(qty), barcode=barcode)],
        cashier=actor,
        payment_method="card",
    )


async def _return(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
    invoice_id,
    item_id,
    qty: str,
    condition: str = "sound",  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
):  # type: ignore[no-untyped-def]
    return await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice_id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item_id, quantity=Decimal(qty), condition=condition
            )
        ],
    )


async def test_the_sum_of_returns_never_exceeds_the_sold_quantity(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """INVARIANT: returned <= sold, per sale line, cumulatively.

    Held by return_service.py:437-441, which compares the SUM requested for a sale line
    against `item.quantity - already`. No test asserted the cumulative half before this one:
    the concurrency test covers two full returns racing, not a second request arriving after
    the first has committed.
    """
    med_id, bc = await _make_med(db_session, is_medicine=True, price="50.00")
    await _receive(db_session, actor, branch, med_id, qty="100")
    invoice = await _sell(db_session, actor, branch, bc, "3")
    item = await _first_item(db_session, invoice.id)

    await _return(db_session, actor, invoice.id, item.id, "2")
    with pytest.raises(ApiError) as refused:
        await _return(db_session, actor, invoice.id, item.id, "2")
    assert "this line sold 3" in str(refused.value).lower()
    # The third unit is still returnable: the refusal must not have spent it.
    await _return(db_session, actor, invoice.id, item.id, "1")


async def test_a_credit_note_cannot_be_returned(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """INVARIANT: a return is not a sale, so a return of a return is refused.

    TWO fences, and they are not the same fence. A credit note is a `returns` row, not an
    `invoices` row, so passing its id as the original invoice fails the lookup at
    return_service.py:363 with 404 "Invoice not found" - the type guard at :395-396 never runs
    for it. That guard is for an INVOICE row whose invoice_type is 'return' (the column defaults
    to 'retail', operations.py:126), which is the shape a different path could create.

    No test asserted either fence; both could be deleted with the suite green.
    """
    med_id, bc = await _make_med(db_session, is_medicine=True, price="50.00")
    await _receive(db_session, actor, branch, med_id, qty="100")
    invoice = await _sell(db_session, actor, branch, bc, "3")
    item = await _first_item(db_session, invoice.id)
    credit = await _return(db_session, actor, invoice.id, item.id, "1")

    with pytest.raises(ApiError) as refused:
        await _return(db_session, actor, credit.id, item.id, "1")
    assert "invoice not found" in str(refused.value).lower()


async def test_a_deleted_batch_is_not_silently_restocked(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """INVARIANT: stock never goes back into a batch that is no longer on the shelf.

    return_service.py:637 selects the batch by id WITHOUT `MedicationBatch.is_deleted.is_(False)`,
    while every other service that touches a batch filters it (inventory_service.py:1553, 1588,
    1643, 1676). So a soft-deleted batch is restocked silently, and the units vanish from every
    screen that filters deleted rows. This test fails today, and that is the finding.
    """
    med_id, bc = await _make_med(db_session, is_medicine=True, price="50.00")
    await _receive(db_session, actor, branch, med_id, qty="100")
    invoice = await _sell(db_session, actor, branch, bc, "3")
    item = await _first_item(db_session, invoice.id)
    batch = (
        await db_session.execute(select(MedicationBatch).where(MedicationBatch.id == item.batch_id))
    ).scalar_one()
    before = batch.quantity
    batch.is_deleted = True
    await db_session.flush()

    with pytest.raises(ApiError) as refused:
        await _return(db_session, actor, invoice.id, item.id, "1")
    assert (
        "no longer exists" in str(refused.value).lower() or "deleted" in str(refused.value).lower()
    )

    await db_session.refresh(batch)
    assert batch.quantity == before, "a deleted batch must not receive returned units"


async def test_a_refund_in_a_tender_the_sale_did_not_take_is_refused(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """INVARIANT: a refund leaves the way the money came in (owner's ruling, 19 Dec).

    Refused by default; the override path is the next test. Before this rule, `refund_method`
    was checked only against the allowed set and booked verbatim, so a card sale could be
    refunded in cash out of a drawer that sale never filled.
    """
    med_id, bc = await _make_med(db_session, is_medicine=True, price="50.00")
    await _receive(db_session, actor, branch, med_id, qty="100")
    invoice = await _sell_paid_by_card(db_session, actor, branch, bc, "3")
    item = await _first_item(db_session, invoice.id)
    paid_by = set(
        (
            await db_session.execute(
                text("SELECT DISTINCT method FROM payments WHERE invoice_id = :i").bindparams(
                    i=invoice.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert "cash" not in paid_by, "the sale took cash; this test needs a non-cash sale"
    assert "card" in paid_by, "the sale did not record a card payment - the precondition is broken"

    with pytest.raises(ApiError) as refused:
        await return_service.create_return(
            db_session,
            actor=actor,
            original_invoice_id=invoice.id,
            lines=[
                return_service.ReturnLine(
                    invoice_item_id=item.id, quantity=Decimal("1"), condition="sound"
                )
            ],
            refund_method="cash",
        )
    assert refused.value.code == "E-RET-001"
    assert "manager" in str(refused.value).lower()


async def test_a_manager_override_records_both_tenders_and_the_reason(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """INVARIANT: the override is a decision with a name on it, not a flag.

    Records who approved it (the audit actor), what the sale took, what the refund asks for,
    the amount and the reason. The permission is `sales.override_price`, the manager-only code
    the price override already uses - one manager permission, not a second one that means the
    same thing.
    """
    med_id, bc = await _make_med(db_session, is_medicine=True, price="50.00")
    await _receive(db_session, actor, branch, med_id, qty="100")
    invoice = await _sell_paid_by_card(db_session, actor, branch, bc, "3")
    item = await _first_item(db_session, invoice.id)

    credit = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal("1"), condition="sound"
            )
        ],
        refund_method="cash",
        tender_override_reason="الجهاز رفض البطاقة والعميل استلم كاش",
    )
    assert credit.refund_method == "cash"
    audit = (
        await db_session.execute(
            text(
                "SELECT metadata FROM audit_logs WHERE entity_id = :r AND action = 'return.created'"
            ).bindparams(r=credit.id)
        )
    ).scalar_one()
    meta = audit if isinstance(audit, dict) else __import__("json").loads(audit)
    override = meta.get("tender_override")
    assert override is not None, "the override must be in the audit row, not only in the request"
    assert override["requested"] == "cash"
    assert override["sale_tenders"], "the sale's own tender has to be recorded with it"
    assert override["reason"]


async def test_an_ordinary_refund_carries_no_override_key_at_all(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """INVARIANT: the override field is ABSENT when it did not happen, not null.

    A literal that evaluates to None still writes the key, and `metadata or {}` downstream keeps
    it - so the first version of the rule wrote `tender_override: null` on every ordinary refund
    while the comment beside it said the opposite. The absence is the whole point: a trail that
    always carries the field cannot tell an override from a normal return, and `null` is a value
    a reader has to interpret rather than a key that is not there.
    """
    med_id, bc = await _make_med(db_session, is_medicine=True, price="50.00")
    await _receive(db_session, actor, branch, med_id, qty="100")
    invoice = await _sell(db_session, actor, branch, bc, "3")
    item = await _first_item(db_session, invoice.id)

    credit = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal("1"), condition="sound"
            )
        ],
        refund_method="cash",
    )
    meta = (
        await db_session.execute(
            text(
                "SELECT metadata FROM audit_logs WHERE entity_id = :r AND action = 'return.created'"
            ).bindparams(r=credit.id)
        )
    ).scalar_one()
    meta = meta if isinstance(meta, dict) else __import__("json").loads(meta)
    assert "tender_override" not in meta, "an ordinary refund wrote the override key as " + repr(
        meta.get("tender_override")
    )


async def test_a_failed_stock_write_leaves_no_credit_note(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
    monkeypatch,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_returns_m7), branch (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """INVARIANT: stock back and money out are one transaction, and it has been made to fail.

    A transaction boundary that has never been made to fail is a claim about the boundary. The
    stock pass runs before the payment booking, so a raise there must leave no credit note and
    no refund behind - the case where a partial commit means stock that came back and money
    that did not.
    """
    from pharmaos_api.services import inventory_service

    med_id, bc = await _make_med(db_session, is_medicine=True, price="50.00")
    await _receive(db_session, actor, branch, med_id, qty="100")
    invoice = await _sell(db_session, actor, branch, bc, "3")
    item = await _first_item(db_session, invoice.id)

    async def _boom(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise RuntimeError("stock cache recompute failed")

    monkeypatch.setattr(inventory_service, "recompute_cached_quantity", _boom)
    with pytest.raises(RuntimeError):
        await return_service.create_return(
            db_session,
            actor=actor,
            original_invoice_id=invoice.id,
            lines=[
                return_service.ReturnLine(
                    invoice_item_id=item.id, quantity=Decimal("1"), condition="sound"
                )
            ],
            refund_method="cash",
        )
    await db_session.rollback()
    rows = (
        await db_session.execute(
            text("SELECT COUNT(*) FROM returns WHERE original_invoice_id = :i").bindparams(
                i=invoice.id
            )
        )
    ).scalar_one()
    assert rows == 0, "a stock failure must not leave a credit note behind"


async def test_the_returns_triggers_are_backstops_the_service_answers_first(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_returns_m7); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """THE SEVEN E-RET CODES ARE UNREACHABLE THROUGH THIS PATH, AND THAT IS THE POINT.

    A sweep on 28 Dec 2026 found fifteen coded rules raised by database triggers and only three of
    them in the API's registry. The returns seven were the ones that looked dangerous - a cashier
    can reach a return by mistyping a quantity - so each was traced to the Python check that answers
    before the trigger can fire. This test is that trace, executable: the three paths that would
    reach the ledger triggers (a line from another invoice, a line that does not exist, an invoice
    that does not exist) all answer a 4xx from return_service, not a 500 from the database.
    """
    import uuid as _uuid

    med_id, bc = await _make_med(db_session, is_medicine=True, price="50.00")
    await _receive(db_session, actor, branch, med_id, qty="100")
    invoice_a = await _sell(db_session, actor, branch, bc, "3")
    invoice_b = await _sell(db_session, actor, branch, bc, "2")
    item_a = await _first_item(db_session, invoice_a.id)
    item_b = await _first_item(db_session, invoice_b.id)

    # E-RET-015: a line that belongs to a DIFFERENT invoice than the one named.
    with pytest.raises(ApiError) as foreign_line:
        await _return(db_session, actor, invoice_a.id, item_b.id, "1")
    assert foreign_line.value.http_status == 404

    # E-RET-014: a line that does not exist at all.
    with pytest.raises(ApiError) as no_line:
        await _return(db_session, actor, invoice_a.id, _uuid.uuid4(), "1")
    assert no_line.value.http_status == 404

    # E-RET-010: an invoice that does not exist.
    with pytest.raises(ApiError) as no_invoice:
        await _return(db_session, actor, _uuid.uuid4(), item_a.id, "1")
    assert no_invoice.value.http_status == 404

    # E-RET-016: more than the line sold - the money-moving one a person CAN reach.
    with pytest.raises(ApiError) as too_many:
        await _return(db_session, actor, invoice_a.id, item_a.id, "4")
    assert too_many.value.http_status == 422
    # THE SENTENCE NAMES ALL THREE NUMBERS, because the cashier is in front of the customer and has
    # to know which one to change.
    assert str(too_many.value) == (
        "This line sold 3, 0 already returned, and this return asks for 4."
    ), too_many.value

    # AND THE SENTENCES ARE NOT ALL THE SAME: two of the three 404s are distinguishable, and the
    # third (a foreign line) reads exactly like a missing one. That is recorded here rather than
    # fixed, because no screen sends a line id the invoice did not list.
    assert "invoice line not found" in str(foreign_line.value).lower()
    assert str(foreign_line.value) == str(no_line.value), (
        "a line from another invoice and a line that does not exist now read differently - "
        "if that is a fix, this assertion is the place to record which sentence won"
    )
