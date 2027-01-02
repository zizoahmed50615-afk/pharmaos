"""Undoing a supplier payment: a reversal row, its own permission, and the drawer it came from.

THE RULE THESE TESTS PIN. `supplier_ledger_entries` is append-only, so a payment is never deleted
and never edited: it is undone by a POSITIVE entry of type `supplier_payment_reversal` that points
at the row it reverses (20261226002100). Three things follow, and each one is a test below:

1. THE PERMISSION IS ITS OWN. Reversing moves a distributor's balance and can move cash, so it is
   `purchases.reverse_payment` and not the permission that records a payment. The route also keeps
   `cashier.cash_movement`, because a reversal of a CASH payment puts money back in a drawer and the
   route cannot know which kind it is before it reads the row. A role holding only one of the two is
   refused, and the refusal is a 403 rather than a 422: the caller may not ask, not "asked wrongly".

2. THE DRAWER HALF IS CONDITIONAL ON THE ORIGINAL. A cash payment took money out of a drawer, so its
   reversal puts the same money back; a bank or cheque payment touched no drawer, so its reversal
   must not grow one. The condition is read from the original's own movement, not assumed from the
   method - payments recorded before 20261225000400 are cash and have no movement either.

3. THE CORRECTION IS A CORRECTION. The order that was paid reads as owed again and the supplier's
   balance rises by the same amount: the two readers answer one fact, not two versions of it.
"""

import uuid
from decimal import Decimal
from pathlib import Path

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    Branch,
    Permission,
    Role,
    RolePermission,
    Supplier,
    User,
    UserBranch,
)
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import cashier_service, pilot_import, purchase_service
from tests.test_pos_api import _login, _seed_role_user
from tests.test_receivables_w2 import Env, _env, actor, branch  # noqa: F401

#: The migration under test, read once at import: the backfill test runs the file's own statements
#: rather than a copy of them, and pathlib in an async test trips the suite's ASYNC240 rule.
_REVERSAL_MIGRATION_TEXT = (
    Path(__file__).resolve().parents[3]
    / "supabase/migrations/20261230006000_supplier_payment_reversal.sql"
).read_text(encoding="utf-8")


async def _supplier_owed(db: AsyncSession, branch_id: uuid.UUID, owed: str = "250.00") -> Supplier:
    """A distributor the pharmacy already owes a delivery for, and the delivery that did it."""
    supplier = Supplier(name=f"مورد {uuid.uuid4().hex[:8]}", is_active=True)
    db.add(supplier)
    await db.flush()
    po_id = (
        await db.execute(
            text(
                "INSERT INTO purchase_orders (branch_id, supplier_id, status, po_number,"
                " currency_code) VALUES (:b, :s, 'received', :n, 'EGP') RETURNING id"
            ).bindparams(b=branch_id, s=supplier.id, n=f"PO-{uuid.uuid4().hex[:8]}")
        )
    ).scalar_one()
    await pilot_import.post_supplier_payable(
        db,
        actor=None,
        branch_id=branch_id,
        supplier_id=supplier.id,
        amount=Decimal(owed),
        purchase_order_id=po_id,
        note="delivery",
    )
    await db.commit()
    return supplier


async def _pay(
    client: httpx.AsyncClient,
    env: Env,
    branch_id: uuid.UUID,
    supplier_id: uuid.UUID,
    amount: str,
    method: str = "cash",
) -> httpx.Response:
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


async def _reverse(
    client: httpx.AsyncClient,
    env: Env,
    supplier_id: uuid.UUID,
    entry_id: str,
    reason: str = "المندوب رجّع المبلغ - الشيك ارتد",
) -> httpx.Response:
    return await client.post(
        f"/api/v1/purchases/suppliers/{supplier_id}/payments/{entry_id}/reverse",
        headers={"X-CSRF-Token": env.csrf},
        json={"reason": reason},
    )


async def _payment_entry(db: AsyncSession, supplier_id: uuid.UUID) -> str:
    return str(
        (
            await db.execute(
                text(
                    "SELECT id FROM supplier_ledger_entries"
                    " WHERE supplier_id = :s AND entry_type = 'supplier_payment' AND NOT is_deleted"
                    " ORDER BY created_at DESC, id DESC LIMIT 1"
                ).bindparams(s=supplier_id)
            )
        ).scalar_one()
    )


async def _reversal_rows(db: AsyncSession, supplier_id: uuid.UUID) -> list[tuple]:
    return list(
        (
            await db.execute(
                text(
                    "SELECT id, amount, reverses_entry_id, reversal_reason"
                    " FROM supplier_ledger_entries"
                    " WHERE supplier_id = :s AND entry_type = 'supplier_payment_reversal'"
                    "   AND NOT is_deleted ORDER BY created_at"
                ).bindparams(s=supplier_id)
            )
        ).all()
    )


async def _movements_for(db: AsyncSession, entry_id: str) -> list[tuple]:
    return list(
        (
            await db.execute(
                text(
                    "SELECT direction, amount, reason_code FROM cash_movements"
                    " WHERE supplier_ledger_entry_id = CAST(:i AS uuid) AND NOT is_deleted"
                ).bindparams(i=entry_id)
            )
        ).all()
    )


async def _role_user(
    db: AsyncSession, branch_id: uuid.UUID, permissions: list[str], code: str
) -> str:
    """A user whose role holds EXACTLY `permissions`, and nothing inherited.

    A system role would bring its whole matrix with it, and then a refusal could be about any one
    of sixty grants. This role holds only what the test names, so a 403 names the missing half.
    """
    role = Role(code=f"{code}_{uuid.uuid4().hex[:8]}", name_ar="مراجعة", is_system=False)
    db.add(role)
    await db.flush()
    for perm_code in permissions:
        perm = (
            await db.execute(select(Permission).where(Permission.code == perm_code))
        ).scalar_one()
        db.add(RolePermission(role_id=role.id, permission_id=perm.id))
    username = f"{code}_{uuid.uuid4().hex[:8]}"
    user = User(
        username=username,
        full_name="م مراجعة",
        password_hash=hash_password("T3st@user!"),
        role_id=role.id,
    )
    db.add(user)
    await db.flush()
    db.add(UserBranch(user_id=user.id, branch_id=branch_id))
    await db.commit()
    return username


# ------------------------------- 1. the permission -------------------------------


async def test_reversing_needs_its_own_permission_and_the_drawer_one(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Two permissions, and each half is refused on its own.

    THE CASHIER. The cashier role holds `cashier.cash_movement` and does not hold
    `purchases.reverse_payment`: the person at the counter can take money out to a distributor's
    rep and cannot put it back on their own word. That is the point of the separate permission -
    a cashier who has just been handed cash back cannot make the payable disappear.

    THE REVERSE HOLDER. A role holding `purchases.reverse_payment` alone is refused too, because a
    cash reversal puts money back in a drawer. Without this half, a manager could be granted the
    reversal and move cash sideways through it.

    NEITHER REFUSAL WRITES ANYTHING: a 403 that left a reversal row behind would be a correction
    the pharmacy never approved.
    """
    env = await _env(client, db_session, branch)  # float 100.00, super_admin
    supplier = await _supplier_owed(db_session, branch.id)
    paid = await _pay(client, env, branch.id, supplier.id, "40.00")
    assert paid.status_code == 200, paid.text
    entry_id = paid.json()["data"]["ledger_entry_id"]

    cashier = await _role_user(db_session, branch.id, ["cashier.cash_movement"], "revcash")
    rev_only = await _role_user(db_session, branch.id, ["purchases.reverse_payment"], "revperm")

    for username, missing in (
        (cashier, "purchases.reverse_payment"),
        (rev_only, "cashier.cash_movement"),
    ):
        csrf = await _login(client, username)
        refused = await _reverse(
            client, Env(csrf, env.ids, env.seller, env.drawer), supplier.id, entry_id
        )
        assert refused.status_code == 403, refused.text
        assert missing in refused.text

    assert await _reversal_rows(db_session, supplier.id) == []


# ------------------------------ 2. the drawer half ------------------------------


async def test_a_bank_payment_reverses_with_no_movement(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """A payment that touched no drawer must not grow one when it is undone.

    The original is a bank transfer: the ledger row is the whole of it. If the reversal always wrote
    a movement - or always skipped one - the drawer would disagree with the ledger for every
    non-cash correction, in one direction or the other.
    """
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)
    paid = await _pay(client, env, branch.id, supplier.id, "40.00", method="bank")
    assert paid.status_code == 200, paid.text
    assert paid.json()["data"]["movement_id"] is None
    entry_id = paid.json()["data"]["ledger_entry_id"]

    reversed_ = await _reverse(client, env, supplier.id, entry_id)
    assert reversed_.status_code == 200, reversed_.text
    data = reversed_.json()["data"]
    assert data["movement_id"] is None
    assert data["balance"] == "250.00"  # the payable is back
    assert await _movements_for(db_session, data["reversal_entry_id"]) == []


async def test_a_cash_payment_reversal_puts_the_money_back_in_the_drawer(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The mirror of 20261225000400: money handed back must re-enter the drawer's expected cash.

    Without the movement, a cashier who paid 40.00 and then took the 40.00 back from the rep closes
    the shift 40.00 over - the same kind of false accusation as the shortfall the payment movement
    was added to prevent, with the sign flipped.
    """
    env = await _env(client, db_session, branch)  # float 100.00
    supplier = await _supplier_owed(db_session, branch.id)
    paid = await _pay(client, env, branch.id, supplier.id, "40.00")
    assert paid.status_code == 200, paid.text
    assert paid.json()["data"]["movement_id"]
    entry_id = paid.json()["data"]["ledger_entry_id"]
    after_payment = await cashier_service.session_summary(db_session, env.drawer)
    assert after_payment["expected_cash"] == "60.00"

    reversed_ = await _reverse(client, env, supplier.id, entry_id)
    assert reversed_.status_code == 200, reversed_.text
    data = reversed_.json()["data"]
    assert data["movement_id"]

    movements = await _movements_for(db_session, data["reversal_entry_id"])
    assert len(movements) == 1
    direction, amount, reason_code = movements[0]
    assert direction == "in"
    assert amount == Decimal("40.00")
    assert reason_code == "supplier_payment_reversal"

    summary = await cashier_service.session_summary(db_session, env.drawer)
    assert summary["expected_cash"] == "100.00"


# --------------------------- 3 and 4. one correction only ---------------------------


async def test_a_reversal_cannot_itself_be_reversed(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """A reversal is not a payment, so it is not reversible.

    Two corrections of one correction is how a ledger grows a second version of the same fact: the
    way back is a NEW payment, which is a fact about money that moved again, not an edit of history.
    """
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)
    paid = await _pay(client, env, branch.id, supplier.id, "40.00")
    entry_id = paid.json()["data"]["ledger_entry_id"]
    first = await _reverse(client, env, supplier.id, entry_id)
    assert first.status_code == 200, first.text
    reversal_id = first.json()["data"]["reversal_entry_id"]

    second = await _reverse(client, env, supplier.id, reversal_id)
    assert second.status_code == 422, second.text
    assert len(await _reversal_rows(db_session, supplier.id)) == 1


async def test_a_payment_cannot_be_reversed_twice(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The unique index on reverses_entry_id is the rule; the 422 is its sentence.

    A second reversal would double the correction: 250.00 owed turns into 330.00 owed because a
    button was pressed twice. The database refuses it, so a race between two operators refuses too.
    """
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)
    paid = await _pay(client, env, branch.id, supplier.id, "40.00")
    entry_id = paid.json()["data"]["ledger_entry_id"]
    assert (await _reverse(client, env, supplier.id, entry_id)).status_code == 200

    again = await _reverse(client, env, supplier.id, entry_id)
    assert again.status_code == 422, again.text
    rows = await _reversal_rows(db_session, supplier.id)
    assert len(rows) == 1
    assert rows[0][1] == Decimal("40.00")


# ----------------------------- 5. the two readers -----------------------------


async def test_the_order_and_the_balance_agree_after_a_reversal(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """One correction, two screens, one answer.

    The orders list says what is still owed on an order and the supplier card says what is owed on
    the account. They read the same ledger, so after a payment is reversed the order has to read as
    owed again and the balance has to rise by the same figure. A reversal the orders list cannot see
    is a paid order the supplier's account says is unpaid - the operator then pays it twice.
    """
    from tests.test_purchase_settlement import _delivered_order

    env = await _env(client, db_session, branch)
    supplier = Supplier(name=f"مورد {uuid.uuid4().hex[:8]}", is_active=True)
    db_session.add(supplier)
    await db_session.commit()
    po = await _delivered_order(db_session, env.seller, branch, supplier)  # 10 x 25.00 billed
    await db_session.commit()

    paid = await _pay(client, env, branch.id, supplier.id, "250.00", method="bank")
    assert paid.status_code == 200, paid.text
    entry_id = paid.json()["data"]["ledger_entry_id"]

    async def settlement() -> dict[str, object]:
        rows, _ = await purchase_service.list_purchase_orders(db_session, branch_id=branch.id)
        await purchase_service.attach_settlement(db_session, rows)
        row = next(r for r in rows if str(r["po_number"]) == po.po_number)
        return row["settlement"]  # type: ignore[return-value]

    async def balance() -> str:
        r = await client.get(f"/api/v1/purchases/suppliers/{supplier.id}/balance")
        assert r.status_code == 200, r.text
        return str(r.json()["data"]["balance"])

    assert (await settlement())["state"] == "paid"
    assert await balance() == "0.00"

    reversed_ = await _reverse(client, env, supplier.id, entry_id)
    assert reversed_.status_code == 200, reversed_.text
    await db_session.commit()

    after = await settlement()
    assert after["state"] == "unpaid"
    assert after["settled"] == "0.00"
    assert after["outstanding"] == "250.00"
    assert await balance() == "250.00"


# ----------------------------- 6. another branch -----------------------------


async def test_reversing_another_branchs_payment_is_404(
    client: httpx.AsyncClient, db_session: AsyncSession, strict_branches: None
) -> None:
    """The branch guard reads the ledger row, not the supplier in the path.

    A manager of A who learns B's payment id must not be able to undo it. The refusal is a 404 and
    not a 403 because the row is addressed by id: answering "forbidden" would confirm the id exists
    in a branch they cannot see. This holds only because `payment_entry_id` is registered in
    branch_access.ENTITY_PATH_PARAMS against supplier_ledger_entries - the guard checks the table
    the name maps to, and a name reused from another router would check the wrong one.
    """
    branch_a = Branch(name=f"أ {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    branch_b = Branch(name=f"ب {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add_all([branch_a, branch_b])
    await db_session.commit()

    manager_a = await _seed_role_user(db_session, "branch_manager", branch_a.id)
    env_b = await _env(client, db_session, branch_b)  # super_admin in B, drawer open
    supplier = await _supplier_owed(db_session, branch_b.id)
    paid = await _pay(client, env_b, branch_b.id, supplier.id, "40.00")
    assert paid.status_code == 200, paid.text
    entry_id = paid.json()["data"]["ledger_entry_id"]

    csrf = await _login(client, manager_a)
    as_manager = Env(csrf, env_b.ids, env_b.seller, env_b.drawer)
    refused = await _reverse(client, as_manager, supplier.id, entry_id)
    assert refused.status_code == 404, refused.text
    assert await _reversal_rows(db_session, supplier.id) == []


async def test_the_backfill_fills_the_pointer_once_and_is_idempotent(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The riskiest line in this set: a pointer written onto rows another writer created.

    WHAT IS PROVEN. A cheque bounce recorded BEFORE 20261230006000 has no `reverses_entry_id` and
    no `reversal_reason` of its own; the cheque row holds both facts. The migration's two UPDATEs
    copy them across. This test builds exactly that row - it drops the pointer constraint inside a
    savepoint, writes the row the old writer would have written, and rolls the schema back at the
    end - then runs the migration's own statements twice.

    WHY TWICE. A backfill that is not idempotent is a migration you can only run once, which is the
    same as one you cannot run: the second attempt either changes a row that was already right or
    fails. The second run here must change nothing.
    """
    from sqlalchemy import text

    # The migration file is the one source of truth for these statements; a copy of them in the test
    # would be the second version of the thing under test. Read at import time, below.
    migration = _REVERSAL_MIGRATION_TEXT
    statements = [
        stmt.strip()
        for stmt in migration.split(";")
        if "SET reverses_entry_id = c.ledger_entry_id" in stmt
        or "SET reversal_reason = left(btrim(c.bounce_reason), 200)" in stmt
    ]
    assert len(statements) == 2, "the migration's two backfill statements were not found"

    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)
    paid = await _pay(client, env, branch.id, supplier.id, "40.00", method="cheque")
    cheque_id = uuid.UUID(str(paid.json()["data"]["cheque_id"]))
    cleared = await client.post(
        f"/api/v1/purchases/cheques/{cheque_id}/clear", headers={"X-CSRF-Token": env.csrf}
    )
    assert cleared.status_code == 200, cleared.text
    # The clearing response names the payment row it wrote; that is the row the backfill must find
    # through the cheque, so the test takes it from the same place a reader would.
    payment_id = cleared.json()["data"]["ledger_entry_id"]
    assert payment_id, "clearing a cheque wrote no payment row"
    await db_session.commit()

    # THE OLD SHAPE, written the way 20261229001500's bounce_cheque wrote it: no pointer, no reason,
    # the cheque holding both facts. The constraint that now forbids it is dropped inside a
    # savepoint so the schema goes back untouched.
    await db_session.execute(text("SAVEPOINT old_shape"))
    # The three rules this migration added would each refuse the row it is about to write, which is
    # the invariant working: a pointer-less, reason-less reversal cannot be written TODAY. They are
    # removed inside the savepoint so the pre-migration shape can exist at all, and the rollback
    # puts them back.
    await db_session.execute(
        text("ALTER TABLE supplier_ledger_entries DROP CONSTRAINT chk_supplier_ledger_entry_source")
    )
    await db_session.execute(
        text("ALTER TABLE supplier_ledger_entries DROP CONSTRAINT chk_supplier_reversal_reason")
    )
    await db_session.execute(
        text("ALTER TABLE supplier_ledger_entries DISABLE TRIGGER trg_supplier_reversal_checks")
    )
    legacy_id = (
        await db_session.execute(
            text(
                "INSERT INTO supplier_ledger_entries"
                " (branch_id, supplier_id, entry_type, amount, method, note, business_day,"
                "  created_by)"
                " VALUES (:b, :s, 'supplier_payment_reversal', 40.00, 'cheque',"
                "         'cheque CHQ-77 came back unpaid', CURRENT_DATE, :u) RETURNING id"
            ).bindparams(b=branch.id, s=supplier.id, u=env.seller.id)
        )
    ).scalar_one()
    await db_session.execute(
        text(
            "UPDATE supplier_cheques SET bounce_entry_id = :r, status = 'bounced',"
            " bounce_reason = 'الرصيد لا يكفي', bounced_at = NOW(), bounced_by = :u"
            " WHERE id = :c"
        ).bindparams(r=legacy_id, c=cheque_id, u=env.seller.id)
    )

    # The migration runs its backfill inside the documented window - USER triggers off, UPDATE,
    # triggers back on - because the ledger refuses every UPDATE by design. The test uses the same
    # window, which is also what makes this test about the backfill rather than about the trigger.
    await db_session.execute(text("ALTER TABLE supplier_ledger_entries DISABLE TRIGGER USER"))
    first_run = [await db_session.execute(text(statement)) for statement in statements]
    # The first run has work to do, and each statement has to say so. Without this the second-run
    # assertion below could pass over a backfill that never matched anything at all.
    assert [r.rowcount for r in first_run] == [
        1,
        1,
    ], f"the first run matched {[r.rowcount for r in first_run]} row(s), not one per statement"

    row = (
        await db_session.execute(
            text(
                "SELECT reverses_entry_id, reversal_reason"
                " FROM supplier_ledger_entries WHERE id = :i"
            ).bindparams(i=legacy_id)
        )
    ).one()
    assert str(row[0]) == str(payment_id), "the backfill did not name the payment it undoes"
    assert row[1] == "الرصيد لا يكفي", "the backfill did not carry the cheque's reason across"

    # THE SECOND RUN CHANGES NOTHING: both statements are guarded by IS NULL.
    #
    # ROWCOUNT, NOT ONLY THE VALUES. Comparing the two columns before and after proves the data is
    # unchanged, which an unguarded UPDATE writing the same source values would also satisfy - it
    # would rewrite the row with what is already there. What makes a backfill idempotent is that the
    # second run matches nothing, so that is what is asserted: zero rows touched, statement by
    # statement. A guard removed from the migration makes this line read [1, 1] and fails.
    second_run = [await db_session.execute(text(statement)) for statement in statements]
    assert [r.rowcount for r in second_run] == [0, 0], (
        f"the second run matched {[r.rowcount for r in second_run]} row(s): the backfill is not "
        "idempotent, it only writes the same values twice"
    )
    again = (
        await db_session.execute(
            text(
                "SELECT reverses_entry_id, reversal_reason"
                " FROM supplier_ledger_entries WHERE id = :i"
            ).bindparams(i=legacy_id)
        )
    ).one()
    assert (str(again[0]), again[1]) == (str(row[0]), row[1])
    await db_session.execute(text("ALTER TABLE supplier_ledger_entries ENABLE TRIGGER USER"))

    await db_session.execute(text("ROLLBACK TO SAVEPOINT old_shape"))
    await db_session.commit()
