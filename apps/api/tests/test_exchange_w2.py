"""WAVE 2 (B19): exchange (الاستبدال) — a return and its replacement in one movement.

Pinned here: only the DIFFERENCE moves money (equal value moves none), the credit
note and the replacement invoice are one atomic unit (a refused replacement books
neither), the trade-in cannot be forged as a payment method by a client, a credit
sale cannot be exchanged (its return has to cancel debt first), the drawer and the
Z report stay right, and the permission tier needs BOTH sales.return and
sales.create.
"""

import uuid
from decimal import Decimal

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    AuditLog,
    Branch,
    Exchange,
    Invoice,
    MedicationBatch,
    Payment,
    Return,
    ReturnItem,
)
from pharmaos_api.services import cashier_service, inventory_service
from pharmaos_api.timeutil import pharmacy_today
from tests.test_pos_api import (  # noqa: F401 - imported so pytest can resolve the fixture by name
    _login,
    _make_pos_med,
    _seed_role_user,
)
from tests.test_receivables_w2 import (  # noqa: F401  (fixtures + helpers)
    Env,
    _customer,
    _env,
    _post,
    _sale,
    actor,
    branch,
)


async def _item_id(db: AsyncSession, invoice_id: str) -> uuid.UUID:
    return (
        await db.execute(
            text("SELECT id FROM invoice_items WHERE invoice_id = :i"),
            {"i": uuid.UUID(invoice_id)},
        )
    ).scalar_one()


def _exchange_body(
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    env: Env,
    original_invoice_id: str,
    invoice_item_id: uuid.UUID,
    *,
    return_qty: str = "2",
    new_qty: str = "2",
    payments: list[dict[str, str]] | None = None,
    refund_method: str = "cash",
    condition: str = "unrecorded",
) -> dict[str, object]:
    # The body carries a condition because the route now REQUIRES one (2026-12-22): the
    # panel asks the pharmacist and sends the answer. These tests are about money and
    # atomicity, not about the pack's state, so they state "unrecorded" - the value that
    # holds the units for inspection - and the two tests at the bottom of this file are
    # the ones that pin what the answer does.
    return {
        "branch_id": str(branch.id),
        "original_invoice_id": original_invoice_id,
        "return_lines": [
            {
                "invoice_item_id": str(invoice_item_id),
                "quantity": return_qty,
                "condition": condition,
            }
        ],
        "new_lines": [
            {
                "medication_id": env.ids["med_id"],
                "packaging_id": env.ids["strip_id"],
                "quantity": new_qty,
            }
        ],
        "payments": payments or [],
        "refund_method": refund_method,
        "reason": "مقاس غير مناسب",
    }


async def _exchange(
    client: httpx.AsyncClient, env: Env, body: dict, *, key: str | None = None
) -> httpx.Response:
    """Post one exchange. A fresh key by default: since the route reads the key, every
    call needs one, and a test that reused one would be testing the replay path by
    accident."""
    return await client.post(
        "/api/v1/exchanges",
        headers={
            "X-CSRF-Token": env.csrf,
            "Idempotency-Key": key or f"exc-{uuid.uuid4().hex[:12]}",
        },
        json=body,
    )


async def _sellable(
    db: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    env: Env,  # noqa: F811 - parameter shadows the pytest fixture Env (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> (
    Decimal
):  # noqa: F811 - parameter shadows the pytest fixture Env (from tests.test_receivables_w2), branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    stock = await inventory_service.get_sellable_stock_map(
        db, branch_id=branch.id, medication_ids=[uuid.UUID(env.ids["med_id"])]
    )
    return Decimal(stock[env.ids["med_id"]])


async def test_equal_value_exchange_moves_no_money(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    branch_id = branch.id
    sale = (await _post(client, env, _sale(branch, env, [{"method": "cash"}]))).json()["data"]
    item_id = await _item_id(db_session, sale["invoice_id"])
    before = await _sellable(db_session, branch, env)  # 500 - 20 tablets

    r = await _exchange(client, env, _exchange_body(branch, env, sale["invoice_id"], item_id))
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["return_total"] == "60.00"
    assert data["new_total"] == "60.00"
    assert data["exchange_credit"] == "60.00"
    assert data["difference"] == "0.00"
    assert data["settlement_method"] == "none"
    assert data["original_invoice_id"] == sale["invoice_id"]
    assert data["return_number"].startswith("RET-")
    assert data["new_invoice_number"] != sale["invoice_number"]

    # Two strips out on the replacement, two strips back in: the returned strips go
    # back into the lot they were sold from and are HELD there (branch policy
    # quarantines returns), so they are on the shelf but not sellable.
    assert await _sellable(db_session, branch, env) == before - Decimal("20")
    returned = (
        await db_session.execute(
            select(Return.total, Return.exchange_credit).where(
                Return.id == uuid.UUID(data["return_id"])
            )
        )
    ).one()
    assert returned[0] == Decimal("60.00") and returned[1] == Decimal("60.00")

    # The money ledger carries the trade-in pair and nothing else: -60 on the
    # credit note, +60 on the replacement invoice.
    rows = (
        await db_session.execute(
            select(Payment.method, Payment.amount).where(Payment.branch_id == branch_id)
        )
    ).all()
    assert sorted((str(m), Decimal(a)) for m, a in rows) == [
        ("cash", Decimal("60.00")),
        ("exchange", Decimal("-60.00")),
        ("exchange", Decimal("60.00")),
    ]

    # Drawer: the sale's 60 in, and nothing else.
    summary = await cashier_service.session_summary(db_session, env.drawer)
    assert summary["expected_cash"] == "160.00"
    assert summary["cash_refunded"] == "0.00"

    report = await cashier_service.day_report(db_session, branch_id=branch_id, day=pharmacy_today())
    assert report["total_sales"] == "120.00"
    assert report["exchange_sales"] == {"count": 1, "total": "60.00"}
    assert report["refunds_exchange"] == {"count": 1, "total": "60.00"}
    assert report["refunds_cash"]["total"] == "0.00"
    assert report["total_refunds"] == "60.00"
    assert report["net_total_sales"] == "60.00"

    exchange_row = (
        await db_session.execute(select(Exchange).where(Exchange.branch_id == branch_id))
    ).scalar_one()
    assert exchange_row.exchange_credit == Decimal("60.00")
    assert exchange_row.difference == Decimal("0.00")
    assert str(exchange_row.original_invoice_id) == sale["invoice_id"]
    assert exchange_row.settlement_method == "none"

    actions = (
        (await db_session.execute(select(AuditLog.action).where(AuditLog.branch_id == branch_id)))
        .scalars()
        .all()
    )
    assert "exchange.created" in actions and "return.created" in actions


async def test_cheaper_replacement_refunds_only_the_difference(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    branch_id = branch.id
    sale = (await _post(client, env, _sale(branch, env, [{"method": "cash"}]))).json()["data"]
    item_id = await _item_id(db_session, sale["invoice_id"])

    r = await _exchange(
        client,
        env,
        _exchange_body(branch, env, sale["invoice_id"], item_id, new_qty="1"),
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["return_total"] == "60.00" and data["new_total"] == "30.00"
    assert data["exchange_credit"] == "30.00"
    assert data["difference"] == "-30.00"
    assert data["settlement_method"] == "cash"

    # The customer gets 30.00 back, not 60.00: float 100 + 60 sale - 30 refund.
    summary = await cashier_service.session_summary(db_session, env.drawer)
    assert summary["expected_cash"] == "130.00"
    assert summary["cash_refunded"] == "30.00"

    report = await cashier_service.day_report(db_session, branch_id=branch_id, day=pharmacy_today())
    assert report["total_sales"] == "90.00"
    assert report["refunds_cash"]["total"] == "30.00"
    assert report["refunds_exchange"]["total"] == "30.00"
    assert report["total_refunds"] == "60.00"
    assert report["net_total_sales"] == "30.00"


async def test_more_expensive_replacement_is_paid_at_the_counter(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    sale = (await _post(client, env, _sale(branch, env, [{"method": "cash"}]))).json()["data"]
    item_id = await _item_id(db_session, sale["invoice_id"])

    # 60.00 of goods back, 90.00 of goods out: the customer pays the 30.00 rest.
    r = await _exchange(
        client,
        env,
        _exchange_body(
            branch,
            env,
            sale["invoice_id"],
            item_id,
            new_qty="3",
            payments=[{"method": "cash"}],
        ),
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["return_total"] == "60.00" and data["new_total"] == "90.00"
    assert data["exchange_credit"] == "60.00"
    assert data["difference"] == "30.00"
    assert data["settlement_method"] == "cash"

    summary = await cashier_service.session_summary(db_session, env.drawer)
    assert summary["expected_cash"] == "190.00"  # float 100 + 60 + 30

    new_invoice = (
        await db_session.execute(
            select(Invoice).where(Invoice.id == uuid.UUID(data["new_invoice_id"]))
        )
    ).scalar_one()
    assert new_invoice.payment_method == "mixed"
    assert new_invoice.total == Decimal("90.00")
    tenders = (
        await db_session.execute(
            select(Payment.method, Payment.amount).where(
                Payment.invoice_id == new_invoice.id, Payment.is_deleted.is_(False)
            )
        )
    ).all()
    assert sorted((str(m), Decimal(a)) for m, a in tenders) == [
        ("cash", Decimal("30.00")),
        ("exchange", Decimal("60.00")),
    ]


async def test_exchange_of_a_credit_sale_is_refused(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    branch_id = branch.id
    cust = await _customer(db_session, branch, limit="500.00")
    sale = (
        await _post(
            client, env, _sale(branch, env, [{"method": "credit"}], customer_id=str(cust.id))
        )
    ).json()["data"]
    item_id = await _item_id(db_session, sale["invoice_id"])

    r = await _exchange(client, env, _exchange_body(branch, env, sale["invoice_id"], item_id))
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "E-EXC-001"
    # Nothing booked: no credit note, no replacement invoice, stock untouched.
    assert (
        await db_session.execute(select(Return.id).where(Return.branch_id == branch_id))
    ).first() is None
    invoices = (
        (await db_session.execute(select(Invoice.id).where(Invoice.branch_id == branch_id)))
        .scalars()
        .all()
    )
    assert len(invoices) == 1


async def test_a_missing_difference_payment_books_nothing(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    branch_id = branch.id
    sale = (await _post(client, env, _sale(branch, env, [{"method": "cash"}]))).json()["data"]
    item_id = await _item_id(db_session, sale["invoice_id"])
    before = await _sellable(db_session, branch, env)

    r = await _exchange(
        client,
        env,
        _exchange_body(branch, env, sale["invoice_id"], item_id, new_qty="3"),  # 90 vs 60
    )
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "E-EXC-003"
    # All-or-nothing: the credit note, its stock movement and the replacement
    # invoice are all gone, and the sellable stock is exactly what it was.
    assert (
        await db_session.execute(select(Return.id).where(Return.branch_id == branch_id))
    ).first() is None
    invoices = (
        (await db_session.execute(select(Invoice.id).where(Invoice.branch_id == branch_id)))
        .scalars()
        .all()
    )
    assert len(invoices) == 1
    assert await _sellable(db_session, branch, env) == before


async def test_exchange_needs_both_sides(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    sale = (await _post(client, env, _sale(branch, env, [{"method": "cash"}]))).json()["data"]
    item_id = await _item_id(db_session, sale["invoice_id"])
    body = _exchange_body(branch, env, sale["invoice_id"], item_id)
    body["new_lines"] = []
    r = await _exchange(client, env, body)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] in {"E-EXC-002", "E-VAL-001"}


async def test_the_trade_in_tender_cannot_be_forged(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """`exchange` is not a client-tenderable method: only the exchange flow sets it."""
    env = await _env(client, db_session, branch)
    r = await _post(
        client,
        env,
        _sale(branch, env, [{"method": "exchange", "amount": "60.00"}]),
    )
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "E-VAL-001"
    assert (
        await db_session.execute(select(Invoice.id).where(Invoice.branch_id == branch.id))
    ).first() is None


async def test_returning_more_than_was_sold_books_nothing(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    branch_id = branch.id
    sale = (await _post(client, env, _sale(branch, env, [{"method": "cash"}]))).json()["data"]
    item_id = await _item_id(db_session, sale["invoice_id"])
    r = await _exchange(
        client,
        env,
        _exchange_body(branch, env, sale["invoice_id"], item_id, return_qty="3"),
    )
    assert r.status_code == 422, r.text
    assert (
        await db_session.execute(select(Return.id).where(Return.branch_id == branch_id))
    ).first() is None


async def test_exchange_permission_tier(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """An exchange is a return AND a sale: it needs both grants."""
    env = await _env(client, db_session, branch)
    sale = (await _post(client, env, _sale(branch, env, [{"method": "cash"}]))).json()["data"]
    item_id = await _item_id(db_session, sale["invoice_id"])

    # sales.create, no sales.return
    cashier = await _seed_role_user(db_session, "cashier", branch.id)
    csrf = await _login(client, cashier)
    # The route reads a key now, so every call carries one: this test is about the permission
    # tier, and without a key it never reaches it - it is refused with E-IDM-001 first.
    denied = await client.post(
        "/api/v1/exchanges",
        headers={
            "X-CSRF-Token": csrf,
            "Idempotency-Key": f"exc-{uuid.uuid4().hex[:12]}",
        },
        json=_exchange_body(branch, env, sale["invoice_id"], item_id),
    )
    assert denied.status_code == 403, denied.text
    assert denied.json()["error"]["code"] == "E-AUTH-002"

    # A pharmacist holds both sales.return and sales.create.
    pharmacist = await _seed_role_user(db_session, "pharmacist", branch.id)
    ph_csrf = await _login(client, pharmacist)
    allowed = await client.post(
        "/api/v1/exchanges",
        headers={
            "X-CSRF-Token": ph_csrf,
            "Idempotency-Key": f"exc-{uuid.uuid4().hex[:12]}",
        },
        json=_exchange_body(branch, env, sale["invoice_id"], item_id),
    )
    assert allowed.status_code == 200, allowed.text


async def test_an_exchange_without_a_key_is_refused_before_it_books_anything(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The key is the thing that makes a retry land on the movement it already made.

    Before this the route read no key at all, so a double-click was caught only by the
    sold-quantity guard - protection by consequence, not by identity, and no help at
    all to two concurrent submits that both arrive before either has written.
    """
    env = await _env(client, db_session, branch)
    sale = (await _post(client, env, _sale(branch, env, [{"method": "cash"}]))).json()["data"]
    item_id = await _item_id(db_session, sale["invoice_id"])

    # Counted before and after rather than asserted empty. The empty-table form was true only
    # when nothing earlier in the session had booked an exchange, so it passed or failed on test
    # order and said nothing about this request; the property in the docstring is that THIS call
    # booked nothing, which is what the difference measures.
    exchanges_before = (await db_session.execute(select(func.count(Exchange.id)))).scalar_one()
    returns_before = (await db_session.execute(select(func.count(Return.id)))).scalar_one()

    r = await client.post(
        "/api/v1/exchanges",
        headers={"X-CSRF-Token": env.csrf},
        json=_exchange_body(branch, env, sale["invoice_id"], item_id),
    )
    assert r.status_code == 400, r.text
    assert r.json()["error"]["code"] == "E-IDM-001"
    # Nothing was booked by it: no exchange, no credit note.
    exchanges_after = (await db_session.execute(select(func.count(Exchange.id)))).scalar_one()
    returns_after = (await db_session.execute(select(func.count(Return.id)))).scalar_one()
    assert exchanges_after == exchanges_before, "the refused exchange booked an exchange row"
    assert returns_after == returns_before, "the refused exchange booked a credit note"


async def test_the_same_exchange_key_replays_and_a_changed_body_conflicts(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    branch_id = branch.id
    sale = (await _post(client, env, _sale(branch, env, [{"method": "cash"}]))).json()["data"]
    item_id = await _item_id(db_session, sale["invoice_id"])
    body = _exchange_body(branch, env, sale["invoice_id"], item_id)
    key = f"exc-{uuid.uuid4().hex[:12]}"

    first = await _exchange(client, env, body, key=key)
    assert first.status_code == 200, first.text
    replay = await _exchange(client, env, body, key=key)
    assert replay.status_code == 200, replay.text
    # The SAME movement, answered again - not a second credit note and a second sale.
    assert replay.json()["data"]["return_id"] == first.json()["data"]["return_id"]
    assert replay.json()["data"]["new_invoice_id"] == first.json()["data"]["new_invoice_id"]
    exchanges = (
        await db_session.execute(select(Exchange.id).where(Exchange.branch_id == branch_id))
    ).all()
    assert len(exchanges) == 1

    # The same key with a different request is a conflict, not an invitation to
    # exchange something else under a key that already means something.
    changed = await _exchange(client, env, {**body, "reason": "سبب مختلف"}, key=key)
    assert changed.status_code == 409, changed.text
    assert changed.json()["error"]["code"] == "E-SYN-001"


# --------------------------------------------------------------------------- #
# 7. THE TRADE-IN'S CONDITION IS ASKED FOR AND RECORDED (2026-12-22).
#
# The exchange is the one flow where the pharmacy definitely knows the pack came
# back and can say what state it is in - and it was the one flow that threw the
# answer away: the route defaulted every line to "unrecorded", so the units were
# held for inspection and a damaged trade-in was never recorded as damaged. These
# three tests read the STORED rows, not the response status.
# --------------------------------------------------------------------------- #


async def test_an_exchange_line_must_say_what_condition_it_came_back_in(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """No condition, no exchange: the field has no server-side default any more."""
    env = await _env(client, db_session, branch)
    sale = (await _post(client, env, _sale(branch, env, [{"method": "cash"}]))).json()["data"]
    item_id = await _item_id(db_session, sale["invoice_id"])
    body = _exchange_body(branch, env, sale["invoice_id"], item_id)
    (body["return_lines"][0]).pop("condition")  # type: ignore[index,union-attr]

    returns_before = (await db_session.execute(select(func.count(Return.id)))).scalar_one()
    exchanges_before = (await db_session.execute(select(func.count(Exchange.id)))).scalar_one()

    r = await _exchange(client, env, body)
    assert r.status_code == 422, r.text

    # A refused exchange books neither half.
    assert (await db_session.execute(select(func.count(Return.id)))).scalar_one() == returns_before
    assert (
        await db_session.execute(select(func.count(Exchange.id)))
    ).scalar_one() == exchanges_before


async def test_the_exchange_stores_the_condition_the_pharmacist_gave(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """A damaged trade-in is stored as damaged, held, and never sellable again.

    The assertion is the return_items row: a test that only read the 200 would pass
    with the condition missing, because the response never carried it.
    """
    env = await _env(client, db_session, branch)
    sale = (await _post(client, env, _sale(branch, env, [{"method": "cash"}]))).json()["data"]
    item_id = await _item_id(db_session, sale["invoice_id"])
    before = await _sellable(db_session, branch, env)

    r = await _exchange(
        client,
        env,
        _exchange_body(branch, env, sale["invoice_id"], item_id, condition="damaged"),
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]

    line = (
        await db_session.execute(
            select(ReturnItem).where(ReturnItem.return_id == uuid.UUID(data["return_id"]))
        )
    ).scalar_one()
    assert line.condition == "damaged", "the answer the pharmacist gave, on the line"
    assert line.stock_disposition == "damaged_not_sellable"

    # And the shelf agrees with the record: the units are inside the lot's count and
    # inside its hold, so the two strips that came back cannot be sold again while the
    # two that went out on the replacement cannot be sold either.
    batch = await db_session.get(MedicationBatch, line.batch_id)
    assert batch is not None
    assert batch.damaged_quantity >= Decimal("20")
    assert await _sellable(db_session, branch, env) == before - Decimal("20")


async def test_a_retry_that_changes_a_lines_condition_is_a_new_request(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The condition is part of the idempotency fingerprint.

    Without it a correction - "actually it was damaged" - hashed identically to the
    first attempt and replayed that exchange, so the stored credit note kept saying
    sound while the screen had already told the pharmacist otherwise.
    """
    env = await _env(client, db_session, branch)
    sale = (await _post(client, env, _sale(branch, env, [{"method": "cash"}]))).json()["data"]
    item_id = await _item_id(db_session, sale["invoice_id"])
    key = f"exc-{uuid.uuid4().hex[:12]}"

    first = await _exchange(
        client,
        env,
        _exchange_body(branch, env, sale["invoice_id"], item_id, condition="sound"),
        key=key,
    )
    assert first.status_code == 200, first.text

    corrected = await _exchange(
        client,
        env,
        _exchange_body(branch, env, sale["invoice_id"], item_id, condition="damaged"),
        key=key,
    )
    assert corrected.status_code == 409, corrected.text
    assert corrected.json()["error"]["code"] == "E-SYN-001"
