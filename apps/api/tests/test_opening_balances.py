"""Opening balances: a claim until approved, a fact after, history once locked.

The owner's rule, accepted 2026-12-14 23:50 EET with «خلاص ضيف كل حاجة بالصور»:
opening balances are a draft until approved, then locked. Source:
/memory/knowledge/decisions/pharmaos-ui-pharma-sync-structure.md.

What is asserted, in order:
  1. a draft is NOT counted in any balance the branch holds, and the state says so;
  2. approval posts the ledger entries, records who signed, and marks a self-approval;
  3. a second approval of the same draft is refused;
  4. an approved balance is LOCKED once the branch posts a real document on that
     side, and a locked balance cannot be reversed;
  5. an approved balance that is not yet locked can be reversed as a document, and
     the ledger nets back to zero;
  6. a balance posted before this table existed reads as predates_approval, never
     as approved and never as a draft.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Branch, Role, User
from pharmaos_api.services import opening_balance_service as svc
from pharmaos_api.services import receivables_service, supplier_service
from pharmaos_api.timeutil import pharmacy_today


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


async def _customer(db_session: AsyncSession) -> uuid.UUID:
    return (
        await db_session.execute(
            # customers.name moved to data_subjects in 20261220000400 (the customer is the
            # account, the subject is the person).
            text(
                "WITH s AS (INSERT INTO data_subjects (full_name) VALUES (:n) RETURNING id) "
                "INSERT INTO customers (subject_id) SELECT id FROM s RETURNING id"
            ),
            {"n": f"عميل {uuid.uuid4().hex[:6]}"},
        )
    ).scalar_one()


async def _supplier(db_session: AsyncSession) -> uuid.UUID:
    return (
        await db_session.execute(
            text("INSERT INTO suppliers (name) VALUES (:n) RETURNING id"),
            {"n": f"مورد {uuid.uuid4().hex[:6]}"},
        )
    ).scalar_one()


async def _ledger_sum(db_session: AsyncSession, branch_id, table: str) -> Decimal:
    return Decimal(
        (
            await db_session.execute(
                text(
                    f"SELECT COALESCE(SUM(amount), 0) FROM {table} "  # noqa: S608
                    "WHERE branch_id = :b AND entry_type = 'opening_balance' AND NOT is_deleted"
                ).bindparams(b=branch_id)
            )
        ).scalar_one()
    )


async def _draft(db_session, actor, branch, party_id, amount="120.00", side="customer"):
    return await svc.save_draft(
        db_session,
        actor=actor,
        branch_id=branch.id,
        side=side,
        lines=[svc.OpeningLine(party_id=party_id, amount=Decimal(amount))],
        switch_date=dt.date(2026, 12, 18),
        currency_code="EGP",
        note="cutover",
    )


async def test_a_draft_is_not_counted_in_any_balance(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    party = await _customer(db_session)
    state = await _draft(db_session, actor, branch, party)

    assert state["state"] == "draft"
    assert state["total_amount"] == "120.00"
    # Nothing reached the ledger: the pharmacy's books do not show a debt nobody
    # has approved.
    assert state["posted_total"] == "0.00"
    assert await _ledger_sum(db_session, branch.id, "customer_ledger_entries") == Decimal("0.00")

    full = await svc.get_state(db_session, branch_id=branch.id)
    customer_side = next(s for s in full["sides"] if s["side"] == "customer")
    assert customer_side["state"] == "draft" and customer_side["posted_rows"] == 0


async def test_approval_posts_the_entries_and_records_who_signed(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    party = await _customer(db_session)
    draft = await _draft(db_session, actor, branch, party)

    approved = await svc.approve(db_session, actor=actor, balance_id=uuid.UUID(draft["id"]))
    assert approved["state"] == "approved"
    assert approved["approved_by"] == str(actor.id)
    # The drafter and the approver are the same person here, and the row says so
    # rather than pretending four eyes saw it.
    assert approved["self_approved"] is True
    assert await _ledger_sum(db_session, branch.id, "customer_ledger_entries") == Decimal("120.00")

    with pytest.raises(ApiError) as exc:
        await svc.approve(db_session, actor=actor, balance_id=uuid.UUID(draft["id"]))
    assert exc.value.code == ErrorCode.VALIDATION_FAILED


async def test_a_real_document_locks_it_and_a_locked_balance_cannot_be_reversed(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    party = await _customer(db_session)
    draft = await _draft(db_session, actor, branch, party)
    await svc.approve(db_session, actor=actor, balance_id=uuid.UUID(draft["id"]))

    # The customer pays something: the opening figure is now the first term of a
    # running balance, so it is history.
    await db_session.execute(
        text(
            "INSERT INTO customer_ledger_entries"
            " (branch_id, customer_id, entry_type, amount, method, note, business_day,"
            " created_by)"
            " VALUES (:b, CAST(:c AS uuid), 'collection', -20.00, 'cash', 'first payment',"
            " :d, :u)"
        ).bindparams(b=branch.id, c=str(party), u=actor.id, d=pharmacy_today())
    )
    await db_session.commit()

    state = await svc.get_state(db_session, branch_id=branch.id)
    customer_side = next(s for s in state["sides"] if s["side"] == "customer")
    assert customer_side["state"] == "locked"
    assert customer_side["locked"] is True

    with pytest.raises(ApiError) as exc:
        await svc.reverse(
            db_session, actor=actor, balance_id=uuid.UUID(draft["id"]), reason="wrong figure"
        )
    assert exc.value.code == ErrorCode.VALIDATION_FAILED
    assert "locked" in exc.value.message


async def test_an_unlocked_approved_balance_can_be_reversed_as_a_document(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    party = await _customer(db_session)
    draft = await _draft(db_session, actor, branch, party)
    await svc.approve(db_session, actor=actor, balance_id=uuid.UUID(draft["id"]))
    assert await _ledger_sum(db_session, branch.id, "customer_ledger_entries") == Decimal("120.00")

    after = await svc.reverse(
        db_session,
        actor=actor,
        balance_id=uuid.UUID(draft["id"]),
        reason="the sheet double-counted this customer",
    )
    # The reversal is a document, not an edit: both rows stay in the ledger and net
    # to zero, and the side is free for a corrected draft.
    assert after["state"] == "reversed"
    assert after["reversal_reason"] == "the sheet double-counted this customer"
    assert await _ledger_sum(db_session, branch.id, "customer_ledger_entries") == Decimal("0.00")
    again = await _draft(db_session, actor, branch, party, amount="60.00")
    assert again["state"] == "draft" and again["total_amount"] == "60.00"


async def test_a_balance_posted_before_the_states_existed_reads_as_predates_approval(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    party = await _supplier(db_session)
    await db_session.execute(
        text(
            "INSERT INTO supplier_ledger_entries"
            " (branch_id, supplier_id, entry_type, amount, note, business_day, created_by)"
            " VALUES (:b, CAST(:s AS uuid), 'opening_balance', 500.00, 'cutover, old path',"
            " CURRENT_DATE, :u)"
        ).bindparams(b=branch.id, s=str(party), u=actor.id)
    )
    await db_session.commit()

    state = await svc.get_state(session=db_session, branch_id=branch.id)
    supplier_side = next(s for s in state["sides"] if s["side"] == "supplier")
    assert supplier_side["state"] == "predates_approval"
    assert supplier_side["approved_by"] is None
    assert supplier_side["posted_total"] == "500.00"
    assert supplier_side["locked"] is True

    # And it cannot be replaced as if it were a draft.
    with pytest.raises(ApiError) as exc:
        await _draft(db_session, actor, branch, party, side="supplier")
    assert exc.value.code == ErrorCode.VALIDATION_FAILED


async def test_an_import_stages_a_draft_keeps_the_invoice_numbers_and_replaces_on_re_run(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The cutover is where the rule has to hold: the import posts nothing.

    A corrected file re-uploaded the same night must replace the draft rather than
    stack a second claim, and approving it must post one entry per distributor
    invoice with the distributor's own number still on it.
    """
    from pharmaos_api.services import pilot_import as pi

    supplier = f"مورد {uuid.uuid4().hex[:6]}"
    mapping = pi.OpeningBalanceMapping(
        source_system="pilot_suppliers_v1", name="supplier_name", balance="balance"
    )
    invoices = [
        pi.SupplierInvoiceLine(supplier=supplier, invoice_no="INV-1", amount=Decimal("300.00")),
        pi.SupplierInvoiceLine(supplier=supplier, invoice_no="INV-2", amount=Decimal("200.00")),
    ]

    await pi.apply_supplier_opening_balances(
        db_session,
        actor=actor,
        branch_id=branch.id,
        rows=[],
        mapping=mapping,
        switch_date=dt.date(2026, 12, 18),
        invoices=invoices,
    )
    await db_session.commit()

    state = await svc.get_state(db_session, branch_id=branch.id)
    supplier_side = next(s for s in state["sides"] if s["side"] == "supplier")
    assert supplier_side["state"] == "draft"
    assert supplier_side["total_amount"] == "500.00"
    # Nothing reached the ledger: the pharmacy's books do not show a debt nobody signed.
    assert await _ledger_sum(db_session, branch.id, "supplier_ledger_entries") == Decimal("0.00")

    # A corrected file, re-uploaded the same night, replaces the draft.
    await pi.apply_supplier_opening_balances(
        db_session,
        actor=actor,
        branch_id=branch.id,
        rows=[],
        mapping=mapping,
        switch_date=dt.date(2026, 12, 18),
        invoices=invoices[:1],
    )
    await db_session.commit()
    rows = (
        await db_session.execute(
            text(
                "SELECT count(*), max(version) FROM opening_balances"
                " WHERE branch_id = :b AND side = 'supplier' AND status = 'draft'"
            ).bindparams(b=branch.id)
        )
    ).one()
    assert rows[0] == 1 and rows[1] == 2, "one claim, replaced in place"

    approved = await svc.approve(db_session, actor=actor, balance_id=uuid.UUID(supplier_side["id"]))
    assert approved["state"] == "approved"
    posted = (
        await db_session.execute(
            text(
                "SELECT reference, amount FROM supplier_ledger_entries"
                " WHERE branch_id = :b AND entry_type = 'opening_balance'"
                " ORDER BY reference"
            ).bindparams(b=branch.id)
        )
    ).all()
    assert [row[0] for row in posted] == ["INV-1"]
    assert Decimal(str(posted[0][1])) == Decimal("300.00")


async def _scoped_manager(db_session: AsyncSession, branch: Branch) -> str:
    """A branch_manager whose ONLY membership is `branch`.

    The legacy suites run with a QA shim that grants every user every branch, so a
    test of the real rule has to ask for `strict_branches`; without it the manager
    below silently reaches every branch and this whole file would assert nothing.
    """
    from pharmaos_api.models import Role, UserBranch
    from pharmaos_api.security.passwords import hash_password

    role = (
        await db_session.execute(select(Role).where(Role.code == "branch_manager"))
    ).scalar_one()
    username = f"mgr_{uuid.uuid4().hex[:8]}"
    manager = User(
        username=username,
        full_name="مدير فرع",
        password_hash=hash_password("T3st@user!"),
        role_id=role.id,
    )
    db_session.add(manager)
    await db_session.flush()
    db_session.add(UserBranch(user_id=manager.id, branch_id=branch.id))
    await db_session.commit()
    assert await _branches_of(db_session, manager.id) == {branch.id}
    return username


async def _branches_of(db_session: AsyncSession, user_id: uuid.UUID) -> set[uuid.UUID]:
    return set(
        (
            await db_session.execute(
                text("SELECT branch_id FROM user_branches WHERE user_id = :u"), {"u": user_id}
            )
        ).scalars()
    )


async def _login(client: object, username: str) -> dict[str, str]:
    r = await client.post(  # type: ignore[attr-defined]
        "/api/v1/auth/login", json={"username": username, "password": "T3st@user!"}
    )
    assert r.status_code == 200, r.text
    return {"X-CSRF-Token": r.json()["data"]["csrf_token"]}


async def _owner(db_session: AsyncSession) -> User:
    owner = (
        (
            await db_session.execute(
                select(User).where(
                    User.role_id.in_(select(Role.id).where(Role.code == "super_admin"))
                )
            )
        )
        .scalars()
        .first()
    )
    if owner is None:
        pytest.skip("no super_admin in the seeded database to write the draft")
    return owner


async def test_a_manager_cannot_approve_another_branchs_opening_balance(
    strict_branches: None, db_session: AsyncSession, client: object, branch: Branch
) -> None:
    """The guard's own question, asked of the route that posts money.

    Approval is the act that writes the ledger entries, and the claim is addressed by
    id alone. Without the entity registration the branch-scope guard never looked at
    `balance_id`, so a manager scoped to one branch could approve another branch's
    opening claim and post money into books they cannot see. The answer is 404 rather
    than 403: a 403 would confirm the row exists somewhere the caller cannot reach.
    """
    other = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(other)
    await db_session.commit()

    draft = await _draft(db_session, await _owner(db_session), other, await _customer(db_session))
    username = await _scoped_manager(db_session, branch)
    headers = await _login(client, username)

    r = await client.post(  # type: ignore[attr-defined]
        f"/api/v1/inventory/opening/{draft['id']}/approve", headers=headers
    )
    assert r.status_code == 404, f"another branch's claim must not be reachable: {r.text}"

    assert await _ledger_sum(db_session, other.id, "customer_ledger_entries") == Decimal("0.00")
    status_now = (
        await db_session.execute(
            text("SELECT status FROM opening_balances WHERE id = :i"), {"i": draft["id"]}
        )
    ).scalar_one()
    assert status_now == "draft", "a refused approval must leave the claim a draft"


async def test_a_manager_can_approve_their_own_branchs_opening_balance_over_http(
    strict_branches: None, db_session: AsyncSession, client: object, branch: Branch
) -> None:
    """The control that makes the 404 mean something.

    A refusal proves isolation only if the same caller succeeds on their own branch.
    It also proves the route works at all: `approve` used to commit inside the
    request, which the request boundary refuses, so every approval over HTTP raised
    instead of approving and no test noticed because every test called the service.
    """
    draft = await _draft(db_session, await _owner(db_session), branch, await _customer(db_session))
    username = await _scoped_manager(db_session, branch)
    headers = await _login(client, username)

    r = await client.post(  # type: ignore[attr-defined]
        f"/api/v1/inventory/opening/{draft['id']}/approve", headers=headers
    )
    assert r.status_code == 200, r.text
    assert await _ledger_sum(db_session, branch.id, "customer_ledger_entries") == Decimal("120.00")


async def test_a_draft_can_be_staged_over_http(
    strict_branches: None, db_session: AsyncSession, client: object, branch: Branch
) -> None:
    """The third write route on this surface, and the one the other two need.

    Every opening-balance test staged its draft by calling the service, so
    `POST /inventory/opening/draft` was the one route in the round with no test over
    HTTP at all - and it ended with the same `session.commit()` the request boundary
    refuses. Staging a claim is what the pharmacy does on the day it switches over, so
    it is worth proving rather than assuming the service test covers it.
    """
    party = await _customer(db_session)
    headers = await _login(client, await _scoped_manager(db_session, branch))

    r = await client.post(  # type: ignore[attr-defined]
        "/api/v1/inventory/opening/draft",
        headers=headers,
        json={
            "branch_id": str(branch.id),
            "side": "customer",
            "lines": [{"party_id": str(party), "amount": "120.00"}],
            "switch_date": "2026-12-18",
            "currency_code": "EGP",
            "note": "cutover",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["state"] == "draft"
    assert await _ledger_sum(db_session, branch.id, "customer_ledger_entries") == Decimal("0.00")


async def test_a_retried_approval_says_it_stands_and_does_not_post_twice(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """THE RETRY AFTER A LOST RESPONSE, and the ledger it must not touch again.

    Approval posts the opening entries. A client whose connection dropped retries, and the retry
    used to be answered "Only a draft can be approved" - true about the state, silent about the
    outcome, because the approval HAD landed and the entries HAD posted. It now names the approval
    and says it stands, and the ledger is read before and after to prove nothing posted twice.
    """
    party = await _customer(db_session)
    draft = await _draft(db_session, actor, branch, party)

    first = await svc.approve(db_session, actor=actor, balance_id=uuid.UUID(draft["id"]))
    assert first["state"] == "approved"  # noqa: S101 - a test asserts
    posted = await _ledger_sum(db_session, branch.id, "customer_ledger_entries")

    with pytest.raises(ApiError) as exc:
        await svc.approve(db_session, actor=actor, balance_id=uuid.UUID(draft["id"]))
    error = exc.value
    assert error.code == ErrorCode.VALIDATION_FAILED  # noqa: S101 - the code is unchanged
    assert error.http_status == 409, error.http_status  # noqa: S101
    assert "the approval stands" in error.message, error.message  # noqa: S101
    assert "nothing to retry" in error.message  # noqa: S101

    after = await _ledger_sum(db_session, branch.id, "customer_ledger_entries")
    assert after == posted, f"the retry posted {after - posted} more"  # noqa: S101


async def test_a_retried_approval_with_the_same_key_answers_with_the_document(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """THE KEY THE CLIENT SENDS IS ANSWERED, NOT DISCARDED.

    The ledger posts once and a repeat is a named 409, so the money was safe; the answer was not.
    The app sends an Idempotency-Key on every mutating request, and a client whose response was lost
    retried into "there is nothing to retry" - an error for an operation that succeeded. Same key on
    the same balance now returns the same document; a different key is a second approval and is
    still refused.
    """
    party = await _customer(db_session)
    draft = await _draft(db_session, actor, branch, party)
    balance_id = uuid.UUID(draft["id"])
    key = "opening-retry-0001"

    first = await svc.approve(db_session, actor=actor, balance_id=balance_id, idempotency_key=key)
    assert first["state"] == "approved"
    posted_once = await _ledger_sum(db_session, branch.id, "customer_ledger_entries")

    second = await svc.approve(db_session, actor=actor, balance_id=balance_id, idempotency_key=key)
    assert second["state"] == "approved"
    assert second["approved_by"] == first["approved_by"]
    assert await _ledger_sum(db_session, branch.id, "customer_ledger_entries") == posted_once

    with pytest.raises(ApiError) as exc:
        await svc.approve(
            db_session, actor=actor, balance_id=balance_id, idempotency_key="opening-retry-0002"
        )
    assert "There is nothing to retry." in exc.value.message
    assert await _ledger_sum(db_session, branch.id, "customer_ledger_entries") == posted_once


async def test_a_cheque_that_came_back_locks_the_cutover(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A reversal is a movement, and the guard that asks "has anything happened since the cutover"
    has to see it.

    THE DEFECT THIS PINS. `_LATER_REAL_SQL["supplier"]` counted `purchase_invoice` and
    `supplier_payment` and stopped there. A pharmacy that cleared a cheque before the cutover,
    approved its opening balances, and then had that cheque come back posts a
    `supplier_payment_reversal` - money moving on the account - and the guard still answered
    "approved", which reads as "nothing has moved, the figures are still the cutover's". They are
    not: the payable rose after the balances were signed.
    """
    supplier = (
        await db_session.execute(
            text(
                "INSERT INTO suppliers (name, is_active) VALUES (:n, TRUE) RETURNING id"
            ).bindparams(n=f"مورد {uuid.uuid4().hex[:8]}")
        )
    ).scalar_one()

    # A cheque cleared BEFORE the cutover: the payment is real, and it is on the right side of it.
    paid = await supplier_service.pay_supplier(
        db_session,
        actor=actor,
        branch_id=branch.id,
        supplier_id=supplier,
        amount=Decimal("100.00"),
        method="cheque",
        reference="CHQ-9001",
    )
    cheque_id = uuid.UUID(str(paid["cheque_id"]))
    await supplier_service.clear_cheque(db_session, actor=actor, cheque_id=cheque_id)
    await db_session.commit()

    draft = await _draft(db_session, actor, branch, supplier, amount="300.00", side="supplier")
    approved = await svc.approve(db_session, actor=actor, balance_id=uuid.UUID(draft["id"]))
    assert approved["state"] == "approved", "a cleared cheque before the cutover does not lock it"

    # The bank sends it back AFTER the balances were signed: the payable moves again.
    await supplier_service.bounce_cheque(
        db_session, actor=actor, cheque_id=cheque_id, reason="الرصيد لا يكفي"
    )
    await db_session.commit()

    state = await svc._side_state(db_session, branch_id=branch.id, side="supplier")
    assert state["state"] == "locked", (
        "a cheque that came back moved the ledger after the cutover, and the guard still calls "
        "the opening balances approved"
    )


async def test_a_reversed_collection_locks_the_cutover(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The customer side of the same statement, which listed the collection and not its reversal.

    A collection taken before the cutover and reversed after it moves the customer's balance in the
    other direction. The guard answered "approved" - the figures signed at cutover - over a ledger
    that had changed since, which is the same wrong answer the supplier side gave for a bounced
    cheque.
    """
    customer = await _customer(db_session)
    collection_id = (
        await db_session.execute(
            text(
                "INSERT INTO customer_ledger_entries"
                " (branch_id, customer_id, entry_type, amount, method, business_day)"
                " VALUES (:b, :c, 'collection', -60.00, 'wallet', CAST(:d AS date)) RETURNING id"
            ).bindparams(b=branch.id, c=customer, d=pharmacy_today())
        )
    ).scalar_one()
    await db_session.commit()

    draft = await _draft(db_session, actor, branch, customer, amount="120.00", side="customer")
    approved = await svc.approve(db_session, actor=actor, balance_id=uuid.UUID(draft["id"]))
    assert approved["state"] == "approved", "a collection before the cutover does not lock it"

    await receivables_service.reverse_collection(
        db_session, actor=actor, entry_id=collection_id, reason="العميل لم يحوّل فعلاً"
    )
    await db_session.commit()

    state = await svc._side_state(db_session, branch_id=branch.id, side="customer")
    assert state["state"] == "locked", (
        "a collection was reversed after the cutover and the guard still calls the opening "
        "balances approved"
    )
