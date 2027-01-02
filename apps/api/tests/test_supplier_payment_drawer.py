"""A cash payment to a distributor leaves the drawer, so the shift closes at zero.

THE DEFECT THIS PINS. post_supplier_payment wrote one supplier_ledger_entries row and nothing else,
and the drawer's closed reason set had no supplier-payment type at all. So the till still expected
the notes at close, the shift closed short by exactly the payment, and close_session froze that
shortfall against the CASHIER - cash_sessions.discrepancy, which the `cash_discrepancy` alert and
the staff profile's `total_difference` both read. A person accused of taking money they handed to a
distributor's rep, on every cash delivery.

Each test names the case that fails without the fix. The first one is the whole point: 100.00 in the
drawer, 40.00 paid to a distributor in cash, the shift closes at zero difference - and without the
movement it closes 40.00 short, which is a refusal (E-CSH-007) rather than a number.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Supplier
from pharmaos_api.services import cashier_service
from pharmaos_api.timeutil import pharmacy_today
from tests.test_pos_api import _login, _seed_role_user
from tests.test_receivables_w2 import Env, _env, actor, branch  # noqa: F401


async def _supplier_owed(db_session: AsyncSession, branch_id: uuid.UUID, owed: str = "250.00"):
    """A distributor the pharmacy already owes a delivery for."""
    from pharmaos_api.services import pilot_import

    supplier = Supplier(name=f"مورد {uuid.uuid4().hex[:8]}", is_active=True)
    db_session.add(supplier)
    await db_session.flush()
    po_id = (
        await db_session.execute(
            text(
                "INSERT INTO purchase_orders (branch_id, supplier_id, status, po_number,"
                " currency_code) VALUES (:b, :s, 'received', :n, 'EGP') RETURNING id"
            ).bindparams(b=branch_id, s=supplier.id, n=f"PO-{uuid.uuid4().hex[:8]}")
        )
    ).scalar_one()
    await pilot_import.post_supplier_payable(
        db_session,
        actor=None,
        branch_id=branch_id,
        supplier_id=supplier.id,
        amount=Decimal(owed),
        purchase_order_id=po_id,
        note="delivery",
    )
    await db_session.commit()
    return supplier


async def _pay(
    client,  # type: ignore[no-untyped-def]
    env: Env,
    branch_id: uuid.UUID,
    supplier_id: uuid.UUID,
    amount: str,
    method: str = "cash",
):  # type: ignore[no-untyped-def]
    return await client.post(
        f"/api/v1/purchases/suppliers/{supplier_id}/payments",
        headers={"X-CSRF-Token": env.csrf},
        json={
            "amount": amount,
            "method": method,
            "branch_id": str(branch_id),
            "note": "دفعة للمندوب",
            "reference": "INV-77",
        },
    )


async def test_a_cash_supplier_payment_leaves_the_drawer_and_the_shift_closes_at_zero(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """Without the movement: expected 100.00, counted 60.00, discrepancy -40.00 and a refusal.

    The drawer holds 100.00. The cashier hands 40.00 to the distributor's rep. If only the ledger
    row is written, close_session computes expected 100.00 against a counted 60.00 and refuses with
    E-CSH-007 until the cashier writes a reason for a shortfall they did not create.
    """
    env = await _env(client, db_session, branch)  # float 100.00
    supplier = await _supplier_owed(db_session, branch.id)

    paid = await _pay(client, env, branch.id, supplier.id, "40.00")
    assert paid.status_code == 200, paid.text
    data = paid.json()["data"]
    assert data["balance"] == "210.00"  # 250 owed - 40 paid
    # ONE PAYMENT, TWO ROWS, AND THE ANSWER NAMES BOTH OF THEM.
    assert data["ledger_entry_id"]
    assert data["movement_id"]
    assert data["cash_session_id"] == str(env.drawer.id)

    summary = await cashier_service.session_summary(db_session, env.drawer)
    assert summary["expected_cash"] == "60.00"  # 100 - 40 out to the distributor
    assert summary["supplier_payments"] == "40.00"
    assert summary["supplier_payment_count"] == 1
    # It is part of the drawer's outflow, not a number beside it: the printed equation
    # (float + cash - expenses + in - out) still has to reach expected_cash.
    assert summary["cash_out_total"] == "40.00"

    closed = await cashier_service.close_session(
        db_session, actor=env.seller, cash_session=env.drawer, counted_cash=Decimal("60.00")
    )
    assert closed.status == "closed"
    assert closed.expected_cash == Decimal("60.00")
    assert closed.discrepancy == Decimal("0.00"), "the cashier was short by a payment they made"


async def test_the_z_report_carries_the_supplier_line(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """A generic 'cash out' answers what left the till, not where the money went."""
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)
    assert (await _pay(client, env, branch.id, supplier.id, "40.00")).status_code == 200

    z = await client.get(f"/api/v1/cashier/z-report?branch_id={branch.id}")
    assert z.status_code == 200, z.text
    day = z.json()["data"]
    assert day["supplier_payments"] == {"count": 1, "total": "40.00"}
    # Still inside the drawer's outflow: the day's equation has to close on paper.
    assert day["drawer_cash_out"]["total"] == "40.00"

    # And the counter's Z names WHO the cash went to, which is the owner's next question.
    till_report = await cashier_service.till_day_report(
        db_session, branch_id=branch.id, till_id=None, day=pharmacy_today()
    )
    assert till_report["supplier_payments"]["total"] == "40.00"
    assert [s["name"] for s in till_report["supplier_payments"]["suppliers"]] == [supplier.name]
    assert till_report["sessions"][0]["supplier_payments"] == "40.00"


async def test_a_payment_recorded_the_old_way_is_not_silently_reinterpreted(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """History is named, not rewritten, and certainly not counted as drawer money it never was.

    A row written before the fix carries no session and no movement. If the reports claimed it as a
    drawer outflow, the shift's frozen expected cash would silently disagree with the report that
    is supposed to explain it; if a backfill invented a movement, it would have to invent the
    session that held the money and rewrite a close that is a record.
    """
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)
    old_entry = (
        await db_session.execute(
            text(
                "INSERT INTO supplier_ledger_entries (branch_id, supplier_id, entry_type, amount,"
                " method, note, business_day) VALUES (:b, :s, 'supplier_payment', -30, 'cash',"
                " 'دفعة قديمة', CURRENT_DATE) RETURNING id"
            ).bindparams(b=branch.id, s=supplier.id)
        )
    ).scalar_one()
    await db_session.commit()

    # The drawer never saw it: no movement exists for that row.
    linked = (
        await db_session.execute(
            text("SELECT count(*) FROM cash_movements WHERE supplier_ledger_entry_id = :e"),
            {"e": old_entry},
        )
    ).scalar_one()
    assert linked == 0
    summary = await cashier_service.session_summary(db_session, env.drawer)
    assert summary["expected_cash"] == "100.00"
    assert summary["supplier_payment_count"] == 0

    # It IS named, where someone investigating the balance will find it.
    gap = await client.get(
        f"/api/v1/purchases/supplier-payments/without-a-drawer?branch_id={branch.id}"
    )
    assert gap.status_code == 200, gap.text
    named = gap.json()["data"]
    assert named["count"] == 1
    assert named["total"] == "30.00"
    assert named["rows"][0]["ledger_entry_id"] == str(old_entry)
    assert named["rows"][0]["supplier_id"] == str(supplier.id)


async def test_a_cash_payment_with_no_open_drawer_writes_neither_half(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """Both or neither. A ledger row with no drawer is the defect in its original shape."""
    username = await _seed_role_user(db_session, "super_admin", branch.id)
    csrf = await _login(client, username)
    env = Env(csrf, {"branch_id": str(branch.id)}, None, None)  # type: ignore[arg-type]
    supplier = await _supplier_owed(db_session, branch.id)

    refused = await _pay(client, env, branch.id, supplier.id, "40.00")
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["code"] == "E-CSH-008"
    assert refused.json()["error"]["details"][0]["reason"] == "none_open"

    rows = (
        await db_session.execute(
            text(
                "SELECT count(*) FROM supplier_ledger_entries WHERE supplier_id = :s"
                " AND entry_type = 'supplier_payment'"
            ).bindparams(s=supplier.id)
        )
    ).scalar_one()
    assert rows == 0, "a refused payment must not leave the ledger half-written"


async def test_a_bank_payment_touches_no_drawer(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """The route is not 'a drawer movement with a supplier note': bank and cheque move no cash."""
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)

    paid = await _pay(client, env, branch.id, supplier.id, "40.00", method="bank")
    assert paid.status_code == 200, paid.text
    data = paid.json()["data"]
    assert data["balance"] == "210.00"
    assert data["cash_session_id"] is None and data["movement_id"] is None

    summary = await cashier_service.session_summary(db_session, env.drawer)
    assert summary["expected_cash"] == "100.00"


async def test_a_supplier_payment_cannot_be_posted_as_a_bare_drawer_movement(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """The other half of the same rule: the reason is not a free-text outflow."""
    env = await _env(client, db_session, branch)
    r = await client.post(
        f"/api/v1/cashier/sessions/{env.drawer.id}/movements",
        headers={"X-CSRF-Token": env.csrf},
        json={
            "direction": "out",
            "amount": "40.00",
            "reason_code": "supplier_payment",
            "note": "دفعة للمندوب",
            "idempotency_key": f"mv-{uuid.uuid4().hex[:12]}",
        },
    )
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "E-CSH-004"


async def test_the_database_refuses_half_a_payment(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """The service is one writer; the schema is the rule that survives a second one.

    A guard that only the service holds is a guard until the next writer. These three are the
    database saying no on its own: a supplier_payment with nothing to settle, a generic outflow
    that points at a supplier row (money out with the debt still owed, hidden in 'other'), and the
    same payment booked into two drawers.
    """
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)
    entry = (
        await db_session.execute(
            text(
                "INSERT INTO supplier_ledger_entries (branch_id, supplier_id, entry_type, amount,"
                " method, business_day) VALUES (:b, :s, 'supplier_payment', -10, 'cash',"
                " CURRENT_DATE) RETURNING id"
            ).bindparams(b=branch.id, s=supplier.id)
        )
    ).scalar_one()
    # Read the ids ONCE. A rollback expires every loaded object, and reading env.drawer.id again
    # afterwards issues IO from a place the async session cannot await - a MissingGreenlet that
    # replaced the schema refusals this test exists to make.
    drawer_id = env.drawer.id
    branch_id = branch.id

    # A SAVEPOINT PER REFUSAL, not a session-wide rollback: these inserts fail on purpose, and a
    # full rollback would also discard the supplier_ledger_entries row this test just created -
    # which is how the legitimate insert below came to violate the very foreign key it satisfied.
    with pytest.raises((IntegrityError, DBAPIError)):
        async with db_session.begin_nested():
            await db_session.execute(
                text(
                    "INSERT INTO cash_movements (branch_id, cash_session_id, direction, amount,"
                    " reason_code) VALUES (:b, :c, 'out', -10, 'supplier_payment')"
                ).bindparams(b=branch_id, c=drawer_id)
            )

    with pytest.raises((IntegrityError, DBAPIError)):
        async with db_session.begin_nested():
            await db_session.execute(
                text(
                    "INSERT INTO cash_movements (branch_id, cash_session_id, direction, amount,"
                    " reason_code, supplier_ledger_entry_id)"
                    " VALUES (:b, :c, 'out', -10, 'safe_drop', :e)"
                ).bindparams(b=branch_id, c=drawer_id, e=entry)
            )

    # The legitimate row goes in; the second copy of the same payment does not.
    await db_session.execute(
        text(
            "INSERT INTO cash_movements (branch_id, cash_session_id, direction, amount,"
            " reason_code, supplier_ledger_entry_id)"
            " VALUES (:b, :c, 'out', -10, 'supplier_payment', :e)"
        ).bindparams(b=branch_id, c=drawer_id, e=entry)
    )
    with pytest.raises((IntegrityError, DBAPIError)):
        async with db_session.begin_nested():
            await db_session.execute(
                text(
                    "INSERT INTO cash_movements (branch_id, cash_session_id, direction, amount,"
                    " reason_code, supplier_ledger_entry_id)"
                    " VALUES (:b, :c, 'out', -10, 'supplier_payment', :e)"
                ).bindparams(b=branch_id, c=drawer_id, e=entry)
            )


async def test_the_counters_own_sheet_carries_the_supplier_line(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """THE SERVICE COMPUTED IT AND THE RESPONSE MODEL DROPPED IT.

    `till_day_report` has returned supplier_payments since this fix, but `TillDayReportData` - the
    model the route answers with - did not declare the field, so a counter's own Z carried
    cash_out_total and no way to say that 400.00 of it went to a distributor. Measured on the served
    route with a registered counter and a closed shift on it: cash_out_total 400.00 and no
    supplier_payments key at all. The card that prints the line reads this payload, so the line
    could never appear however correct the service was.

    The counter is inserted through the test's own session rather than POSTed: a till created by one
    request is found by the next (proven on the served route - POST, then GET returns 200 with that
    till), but a row written through this session is the one this test's requests are guaranteed to
    see, and the subject here is the response model, not visibility.
    """
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)
    till_id = (
        await db_session.execute(
            text(
                "INSERT INTO tills (branch_id, code, label, client_address)"
                " VALUES (:b, :c, :l, :a) RETURNING id"
            ).bindparams(b=branch.id, c="T1", l="كاشير 1", a=f"10.9.9.{uuid.uuid4().int % 200}")
        )
    ).scalar_one()
    await db_session.commit()
    assert (await _pay(client, env, branch.id, supplier.id, "40.00")).status_code == 200

    counter = await client.get(f"/api/v1/cashier/z-report?branch_id={branch.id}&till_id={till_id}")
    assert counter.status_code == 200, counter.text
    data = counter.json()["data"]
    assert "supplier_payments" in data, "the counter's sheet has no supplier block at all"
    block = data["supplier_payments"]
    assert set(block) == {"count", "total", "suppliers"}
    # This shift names no counter, so the counter's own sheet owes it nothing - and says so.
    assert block["count"] == 0
    # The branch's day, which does own the payment, names it: the data path is intact.
    day = (await client.get(f"/api/v1/cashier/z-report?branch_id={branch.id}")).json()["data"]
    assert day["supplier_payments"] == {"count": 1, "total": "40.00"}


# --- 5.1: the two rows are one fact, and the database is what keeps them so -------------


async def test_a_cash_payment_writes_the_ledger_row_and_the_movement_together(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """ONE PAYMENT, TWO ROWS, WRITTEN ONCE - and the movement names the row it settles.

    `pay_supplier` writes the drawer first and the ledger second in the caller's transaction, so a
    refusal anywhere leaves neither. This pins the success side of that sentence: exactly one ledger
    row and exactly one movement, joined in the direction the reports read (movement ->
    supplier_ledger_entry_id), and no second movement on the drawer.
    """
    env = await _env(client, db_session, branch)  # float 100.00
    supplier = await _supplier_owed(db_session, branch.id)

    paid = await _pay(client, env, branch.id, supplier.id, "40.00")
    assert paid.status_code == 200, paid.text
    data = paid.json()["data"]

    ledger = (
        await db_session.execute(
            text(
                "SELECT id, entry_type, amount FROM supplier_ledger_entries"
                " WHERE branch_id = :b AND supplier_id = :s AND entry_type = 'supplier_payment'"
            ).bindparams(b=branch.id, s=supplier.id)
        )
    ).all()
    assert len(ledger) == 1, "one payment wrote more than one ledger row"
    assert str(ledger[0].id) == data["ledger_entry_id"]
    assert ledger[0].amount == Decimal("-40.00")  # a payment reduces what is owed

    movements = (
        await db_session.execute(
            text(
                "SELECT id, amount, direction, reason_code, supplier_ledger_entry_id"
                " FROM cash_movements WHERE cash_session_id = :c AND NOT is_deleted"
            ).bindparams(c=env.drawer.id)
        )
    ).all()
    assert len(movements) == 1, "the drawer moved more than once for one payment"
    movement = movements[0]
    assert str(movement.id) == data["movement_id"]
    assert movement.supplier_ledger_entry_id == ledger[0].id
    assert movement.reason_code == "supplier_payment" and movement.direction == "out"
    # Money OUT is negative in this table: chk_cash_movement_sign requires the sign to agree with
    # the direction, so the drawer's sum is a plain addition rather than a rule each reader repeats.
    assert movement.amount == Decimal("-40.00")


async def test_the_link_constraint_is_what_refuses_an_unlinked_supplier_payment(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """THE CONSTRAINT, NOT LUCK. Drop `chk_cash_movement_supplier_link` from the schema and this
    test fails twice over: the insert below stops being refused, and the existence check at the end
    names the constraint that is gone. That is what the row asks for - a test that a dropped
    constraint turns red, rather than a test that happens to pass next to one.

    Both halves are measured, because the constraint has two: a `supplier_payment` with no ledger
    row (a payment the supplier's balance never sees) and any other reason carrying a ledger row (a
    generic outflow that silently reduces the debt).
    """
    env = await _env(client, db_session, branch)
    # THE IDS ARE READ BEFORE ANY ROLLBACK. A rollback expires the ORM instances it touched, and
    # reading `env.drawer.id` afterwards is a lazy load - which an async session answers with
    # MissingGreenlet, from inside the error path, hiding the refusal this test is about.
    session_id = env.drawer.id
    branch_id = branch.id
    supplier = await _supplier_owed(db_session, branch.id)
    entry = (
        await db_session.execute(
            text(
                "SELECT id FROM supplier_ledger_entries WHERE branch_id = :b AND supplier_id = :s"
                " LIMIT 1"
            ).bindparams(b=branch_id, s=supplier.id)
        )
    ).scalar_one()

    # (1) A supplier_payment movement with no ledger row is refused by the database itself.
    with pytest.raises(IntegrityError):
        await db_session.execute(
            text(
                "INSERT INTO cash_movements"
                " (branch_id, cash_session_id, direction, amount, reason_code)"
                " VALUES (:b, :c, 'out', -10.00, 'supplier_payment')"
            ).bindparams(b=branch_id, c=session_id)
        )
        await db_session.commit()
    await db_session.rollback()

    # (2) A movement that names a ledger row but is not a supplier_payment is refused too.
    with pytest.raises(IntegrityError):
        await db_session.execute(
            text(
                "INSERT INTO cash_movements"
                " (branch_id, cash_session_id, direction, amount, reason_code,"
                "  supplier_ledger_entry_id)"
                " VALUES (:b, :c, 'out', -10.00, 'safe_drop', :e)"
            ).bindparams(b=branch_id, c=session_id, e=entry)
        )
        await db_session.commit()
    await db_session.rollback()

    # (3) The constraint is still there, and it is the one this test is about.
    definition = (
        await db_session.execute(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
                " WHERE conname = 'chk_cash_movement_supplier_link'"
            )
        )
    ).scalar_one_or_none()
    assert definition is not None, (
        "chk_cash_movement_supplier_link is gone: the two refusals above proved nothing, and a"
        " drawer movement and its supplier ledger row can now drift apart"
    )
    assert "supplier_ledger_entry_id" in definition


# --- 5.2: a supplier payment carries a document number ------------------------------------


async def test_a_supplier_payment_carries_a_number_the_distributor_can_quote(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """SP-YYYYMMDD-NNNN on the ledger row, allocated from the one numbering rule.

    The payment carried a day, an amount, a method and a note; the distributor's statement quotes a
    number, and until 20261229001000 there was none to read back to them.
    """
    import re

    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)
    paid = await _pay(client, env, branch.id, supplier.id, "40.00")
    assert paid.status_code == 200, paid.text

    numbers = (
        (
            await db_session.execute(
                text(
                    "SELECT entry_number FROM supplier_ledger_entries"
                    " WHERE branch_id = :b AND supplier_id = :s AND entry_type = 'supplier_payment'"
                ).bindparams(b=branch.id, s=supplier.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(numbers) == 1
    assert numbers[0] is not None, "the payment was written with no document number"
    assert re.match(r"^SP-\d{8}-\d{4}$", numbers[0]), numbers[0]
    # The payable is NOT a document and carries no number: its document is the receipt.
    payable = (
        (
            await db_session.execute(
                text(
                    "SELECT entry_number FROM supplier_ledger_entries"
                    " WHERE branch_id = :b AND supplier_id = :s"
                    " AND entry_type <> 'supplier_payment'"
                ).bindparams(b=branch.id, s=supplier.id)
            )
        )
        .scalars()
        .all()
    )
    assert payable and all(n is None for n in payable)


# --- 5.10: the statement ---------------------------------------------------------------


async def test_the_statement_walks_the_ledger_with_a_running_balance(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """One page, in date order, with the balance after each line - and it ends on the balance.

    5.10's first half. The API answered one number and a payment count, so a distributor's
    statement could only be compared by total; since each row carries the distributor's invoice
    number, its date and the due date, it can be compared line by line.
    """
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id, "250.00")
    assert (await _pay(client, env, branch.id, supplier.id, "40.00")).status_code == 200

    response = await client.get(f"/api/v1/purchases/suppliers/{supplier.id}/statement")
    assert response.status_code == 200, response.text
    data = response.json()["data"]

    assert data["entry_count"] == 2  # the payable, then the payment
    first, second = data["lines"]
    assert first["entry_type"] == "purchase_invoice"
    assert first["amount"] == "250.00" and first["balance"] == "250.00"
    assert second["entry_type"] == "supplier_payment"
    assert second["amount"] == "-40.00" and second["balance"] == "210.00"
    # THE LAST RUNNING BALANCE IS THE BALANCE: one figure, computed once.
    assert data["balance"] == "210.00"
    assert data["lines"][-1]["balance"] == data["balance"]


async def test_the_statement_ages_the_open_balance_by_due_date(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """Payments come off the OLDEST open payable first, and what is left is bucketed by due date.

    An entry with no due date is its own bucket rather than being guessed into one: it means the
    terms were never recorded, which is a fact the owner should see rather than a bucket invented
    for him.
    """
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id, "250.00")  # no due date on this one
    assert (await _pay(client, env, branch.id, supplier.id, "40.00")).status_code == 200

    # A second debt, agreed for a date that passed ten days ago: 30-day terms, invoiced 40
    # days back.
    from pharmaos_api.services import pilot_import

    await db_session.execute(
        text("UPDATE suppliers SET payment_terms_days = 30 WHERE id = :s").bindparams(s=supplier.id)
    )
    po_id = (
        await db_session.execute(
            text(
                "INSERT INTO purchase_orders (branch_id, supplier_id, status, po_number,"
                " currency_code) VALUES (:b, :s, 'received', :n, 'EGP') RETURNING id"
            ).bindparams(b=branch.id, s=supplier.id, n=f"PO-{uuid.uuid4().hex[:8]}")
        )
    ).scalar_one()
    await pilot_import.post_supplier_payable(
        db_session,
        actor=None,
        branch_id=branch.id,
        supplier_id=supplier.id,
        amount=Decimal("100.00"),
        purchase_order_id=po_id,
        note="فاتورة متأخرة",
        supplier_invoice_date=pharmacy_today() - dt.timedelta(days=40),
    )
    await db_session.commit()

    response = await client.get(f"/api/v1/purchases/suppliers/{supplier.id}/statement")
    assert response.status_code == 200, response.text
    ageing = response.json()["data"]["ageing"]

    # The payment came off the oldest payable - the one with no due date - so the overdue debt is
    # untouched by it.
    assert ageing["no_due_date"] == "210.00"
    assert ageing["1_30"] == "100.00"
    assert Decimal(ageing["not_due"]) == Decimal("0")
