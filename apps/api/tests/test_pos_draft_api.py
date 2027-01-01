"""The POS draft invoice: the cart survives a refresh, and says what changed.

The defect these tests are built around, measured on a fresh baseline: a cashier
refreshed, walked to another screen and back, closed the tab or restarted the
browser, and the whole cart was gone - with a patient at the counter. The device
copy answers the reload; this row answers everything else, and it is the copy
that wins when the two disagree.

What is pinned here, one test each:

* a saved draft comes back with its lines, its quantities and its total;
* ONE draft per till: a second save moves the same row instead of adding one;
* a restore RE-PRICES per line and reports the change (old price, new price);
* a line that went out of stock comes back flagged, not silently short;
* a completed sale leaves no draft behind, in the same transaction;
* the TTL (12 hours from the last modification) is one of the three ways a draft
  dies, and it says so rather than the cart vanishing;
* an explicit discard removes it, and both deaths are audited.

The till is resolved from the request (security/client_identity.py), so the
tests name a counter on the loopback address the test client presents - the same
way a real till is placed.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session_factory
from pharmaos_api.models import (
    AuditLog,
    Branch,
    MedicationPackaging,
    Till,
    User,
)
from tests.device_state_support import clear_tills
from tests.session_rollback_probe import session_that_must_roll_back
from tests.test_pos_api import _seed_role_user
from tests.test_receivables_w2 import (  # noqa: F401  (fixtures + helpers)
    Env,  # noqa: F401 - imported so pytest can resolve the fixture by name
    _env,
    _sale,
    branch,
)

TILL_ADDRESS = "127.0.0.1"


@pytest.fixture(autouse=True)
async def _clean_drafts() -> object:
    """pos_draft_invoices is device state on a SHARED test database - and so is the till.

    `_till` keeps ONE LIVE TILL PER ADDRESS and commits it, and the counter a request comes from is
    resolved by that address (routers/cashier.py:463 -> till_service.get_by_address, which skips
    soft-deleted rows). So a row this module leaves live at 127.0.0.1 is the till every later test
    in the same process is standing at: test_cashier_m10 and test_critical_path_journey open a
    session for their own branch on this module's till and are refused with E-VAL-001 "Unknown till
    for this branch". Measured on a fresh database at c65ab89's tree: this module alone, then those
    two files, is 2 failed; the same two files alone are 2 passed.

    The reset is tests/device_state_support.clear_tills, the one the till tests already run around
    themselves: it deletes what nothing points at and parks what money history pins, so the address
    is free for the next file whatever order the chunk runs in. Not a relaxation - the guards the
    helper works within are the point.
    """

    async def _clear() -> None:
        async with get_session_factory()() as session:
            await session.execute(text("DELETE FROM pos_draft_invoices"))
            await session.commit()
            await clear_tills(session)
            await session.commit()

    await _clear()
    yield
    await _clear()


async def _till(db: AsyncSession, branch_row: Branch) -> Till:
    """The counter this request comes from: one live row per address."""
    existing = (
        await db.execute(
            select(Till).where(Till.client_address == TILL_ADDRESS, Till.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.branch_id = branch_row.id
        existing.is_deleted = False
        existing.is_active = True
        await db.commit()
        return existing
    till = Till(
        branch_id=branch_row.id,
        code=f"T{uuid.uuid4().hex[:4]}",
        label="كاشير 1",
        client_address=TILL_ADDRESS,
    )
    db.add(till)
    await db.commit()
    return till


def _line(env: Env, quantity: str = "2", unit_price: str = "30.00") -> dict[str, object]:
    """One cart line, in the POS's own shape (apps/web/src/lib/parked-cart.ts)."""
    return {
        "medicationId": env.ids["med_id"],
        "packagingId": env.ids["strip_id"],
        "quantity": quantity,
        "name": "باراسيتامول 500",
        "unitName": "شريط",
        "unitPrice": unit_price,
        "shelfLocation": None,
        "levels": [],
        "requiresPrescription": False,
        "controlled": False,
        "prescriptionItemId": None,
        "prescriptionRemainingHint": None,
    }


async def _save(
    client: httpx.AsyncClient, env: Env, branch_row: Branch, lines: list[dict]
) -> httpx.Response:
    return await client.put(
        "/api/v1/pos/draft",
        headers={"X-CSRF-Token": env.csrf},
        json={
            "branch_id": str(branch_row.id),
            "cart": {"lines": lines},
            "currency_code": "EGP",
        },
    )


async def _read(client: httpx.AsyncClient) -> dict:
    r = await client.get("/api/v1/pos/draft")
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def test_a_saved_draft_comes_back_with_its_lines(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    await _till(db_session, branch)

    saved = await _save(client, env, branch, [_line(env), _line(env, "1")])
    assert saved.status_code == 200, saved.text
    draft = saved.json()["data"]["draft"]
    assert draft["line_count"] == 2
    assert draft["cashier_name"]
    assert draft["cart"]["lines"][0]["quantity"] == "2"

    restored = await _read(client)
    assert restored["draft"]["id"] == draft["id"]
    assert [line["quantity"] for line in restored["lines"]] == ["2", "1"]
    total = sum(
        Decimal(line["quantity"]) * Decimal(line["unitPrice"]) for line in restored["lines"]
    )
    assert total == Decimal("90.00")
    # Nothing changed since it was saved, so nothing is reported as changed.
    assert [d for d in restored["diff"] if d["price_changed"] or d["out_of_stock"]] == []


async def test_one_draft_per_till_is_moved_not_duplicated(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    await _till(db_session, branch)

    first = (await _save(client, env, branch, [_line(env)])).json()["data"]["draft"]
    second = (await _save(client, env, branch, [_line(env), _line(env, "3")])).json()["data"][
        "draft"
    ]

    assert second["id"] == first["id"]
    assert second["line_count"] == 2
    rows = (
        await db_session.execute(
            text("SELECT count(*) FROM pos_draft_invoices WHERE NOT is_deleted")
        )
    ).scalar_one()
    assert rows == 1
    assert dt.datetime.fromisoformat(second["last_modified_at"]) > dt.datetime.fromisoformat(
        first["last_modified_at"]
    )


async def test_a_restore_re_prices_and_reports_the_change_per_line(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The price moved while the cart sat: the restore shows the new one and says
    so. A cart restored at yesterday's price is a wrong sale with a confident
    total, and the cashier will not catch it because the number looks plausible."""
    env = await _env(client, db_session, branch)
    await _till(db_session, branch)
    await _save(client, env, branch, [_line(env, "2", "30.00"), _line(env, "1", "30.00")])

    strip = await db_session.get(MedicationPackaging, uuid.UUID(env.ids["strip_id"]))
    strip.selling_price = Decimal("35.00")
    await db_session.commit()

    restored = await _read(client)
    diffs = restored["diff"]
    assert [d["price_changed"] for d in diffs] == [True, True]
    assert {d["old_price"] for d in diffs} == {"30.00"}
    assert {d["new_price"] for d in diffs} == {"35.00"}
    # The stored line keeps the price the cashier was shown; the diff is what
    # carries the new one, so the screen can show both without guessing.
    assert restored["lines"][0]["unitPrice"] == "30.00"


async def test_a_line_that_went_out_of_stock_comes_back_flagged(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    await _till(db_session, branch)
    await _save(client, env, branch, [_line(env, "2")])

    # The shelf was emptied while the cart sat (another till sold the pack).
    await db_session.execute(
        text(
            "UPDATE medication_batches SET quantity = 0 "
            "WHERE branch_id = :b AND medication_id = :m"
        ),
        {"b": str(branch.id), "m": env.ids["med_id"]},
    )
    await db_session.commit()

    restored = await _read(client)
    entry = restored["diff"][0]
    assert entry["out_of_stock"] is True
    assert entry["reason"] == "insufficient_stock"
    assert Decimal(entry["available_units"]) < Decimal("2")
    assert entry["price_changed"] is False


async def test_a_completed_sale_leaves_no_draft_behind(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """A completed sale that leaves its draft behind is a cart that can be sold
    twice. The draft is deleted inside the sale's own transaction."""
    env = await _env(client, db_session, branch)
    till = await _till(db_session, branch)
    await _save(client, env, branch, [_line(env, "2")])

    sale = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": f"draft-{uuid.uuid4().hex[:10]}"},
        json=_sale(branch, env, [{"method": "cash", "amount": "60.00"}]),
    )
    assert sale.status_code == 200, sale.text

    restored = await _read(client)
    assert restored["draft"] is None
    assert restored["lines"] == []
    live = (
        await db_session.execute(
            text("SELECT count(*) FROM pos_draft_invoices WHERE till_id = :t AND NOT is_deleted"),
            {"t": str(till.id)},
        )
    ).scalar_one()
    assert live == 0
    actions = (
        (await db_session.execute(select(AuditLog.action).where(AuditLog.branch_id == branch.id)))
        .scalars()
        .all()
    )
    assert "pos_draft.cleared_by_sale" in actions


async def test_a_failed_sale_keeps_the_draft(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The other half of "same transaction": a sale that is refused (no drawer,
    no stock) must leave the cart exactly where it was. A draft that dies with a
    failed sale is the original defect wearing a different hat."""
    env = await _env(client, db_session, branch)
    await _till(db_session, branch)
    await _save(client, env, branch, [_line(env, "2")])

    refused = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": f"draft-{uuid.uuid4().hex[:10]}"},
        json=_sale(
            branch,
            env,
            [{"method": "cash", "amount": "60.00"}],
            lines=[
                {
                    "medication_id": env.ids["med_id"],
                    "packaging_id": env.ids["strip_id"],
                    "quantity": "999",
                }
            ],
        ),
    )
    assert refused.status_code >= 400, refused.text

    restored = await _read(client)
    assert restored["draft"] is not None
    assert restored["lines"][0]["quantity"] == "2"


async def test_a_failure_after_the_clear_rolls_the_draft_back(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The clear happens before the commit, in the same transaction, so a failure at
    the commit has to take the clear with it. "Same transaction" is a claim about
    behaviour, not about the order of two lines, so it is proved by failing the
    commit and reading the draft back: a cart that vanishes with a sale that never
    happened is the original defect with a new trigger."""
    env = await _env(client, db_session, branch)
    till = await _till(db_session, branch)
    await _save(client, env, branch, [_line(env, "2")])

    from pharmaos_api.db import get_session_factory
    from pharmaos_api.services import sales_service

    async def boom() -> None:
        raise RuntimeError("the commit failed after the draft was cleared")

    # THE BOUNDARY IS WHAT FAILS, because since 626d922 the boundary is what commits:
    # create_sale flushes (that is where the draft clear lands) and the request commits
    # once at the end. This test used to fail create_sale's own commit, which no longer
    # exists - so the sale completed, pytest.raises saw nothing, and the leaked session
    # held its row locks until the fixture's truncate waited on them forever. The
    # session is closed in a finally for the same reason.
    async with session_that_must_roll_back() as session:
        await sales_service.create_sale(
            session,
            branch_id=branch.id,
            lines=[
                sales_service.SaleLine(
                    quantity=Decimal("2"),
                    medication_id=uuid.UUID(env.ids["med_id"]),
                    packaging_id=uuid.UUID(env.ids["strip_id"]),
                )
            ],
            cashier=env.seller,
            payment_method="cash",
            till_id=till.id,
        )
        monkeypatch.setattr(session, "commit", boom)
        with pytest.raises(RuntimeError):
            await session.commit()
        await session.rollback()
    monkeypatch.undo()

    # Read it back on a session of its own: the claim is about what the database
    # holds after the failed commit, not about what a route says afterwards.
    async with get_session_factory()() as check:
        live = (
            await check.execute(
                text(
                    "SELECT count(*) FROM pos_draft_invoices "
                    "WHERE till_id = :t AND NOT is_deleted"
                ),
                {"t": str(till.id)},
            )
        ).scalar_one()
    assert live == 1


async def test_an_expired_draft_is_cleared_and_says_so(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Twelve hours from the LAST MODIFICATION. Past that the cart is yesterday's
    prices in front of today's patient, so it goes - and the screen is told it
    expired instead of showing an empty till as if nothing had been rung."""
    env = await _env(client, db_session, branch)
    await _till(db_session, branch)
    await _save(client, env, branch, [_line(env)])

    await db_session.execute(
        text("UPDATE pos_draft_invoices SET expires_at = NOW() - INTERVAL '1 minute'")
    )
    await db_session.commit()

    restored = await _read(client)
    assert restored["draft"] is None
    assert restored["expired"] is True
    live = (
        await db_session.execute(
            text("SELECT count(*) FROM pos_draft_invoices WHERE NOT is_deleted")
        )
    ).scalar_one()
    assert live == 0
    actions = (
        (await db_session.execute(select(AuditLog.action).where(AuditLog.branch_id == branch.id)))
        .scalars()
        .all()
    )
    assert "pos_draft.expired" in actions


async def test_a_draft_expires_at_the_end_of_the_local_day(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """23:59 to 00:01, the boundary the sliding twelve hours did not have.

    The rule is the pharmacy's own day, so the assertion is the same day boundary every
    other local-day semantic uses: the draft's expiry is the next local midnight, and it
    does not move when the cart is saved again the same evening.
    """
    env = await _env(client, db_session, branch)
    await _till(db_session, branch)
    draft = (await _save(client, env, branch, [_line(env)])).json()["data"]["draft"]
    expires_at = dt.datetime.fromisoformat(draft["expires_at"])
    saved_at = dt.datetime.fromisoformat(draft["last_modified_at"])

    # The expiry is the end of the local day the save happened in - the session timezone,
    # which is what CURRENT_DATE reads - and never a fixed number of hours from the save.
    expected = await db_session.scalar(text("SELECT date_trunc('day', now()) + interval '1 day'"))
    assert expires_at == expected, (
        f"a draft must expire at the end of its local day ({expected}), not "
        f"{expires_at} - the sliding twelve hours is what let a 23:00 cart greet the morning"
    )
    assert expires_at > saved_at
    assert expires_at - saved_at <= dt.timedelta(days=1)

    # Working on the cart the same evening does not extend it past that day: the boundary
    # belongs to the calendar, not to the cashier's last keystroke.
    again = (await _save(client, env, branch, [_line(env), _line(env)])).json()["data"]["draft"]
    assert dt.datetime.fromisoformat(again["expires_at"]) == expires_at


async def test_a_cart_from_another_cashier_is_labelled_an_earlier_shift(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The counter is shared, so "not mine" is the ordinary morning, not an error.

    The row keeps the cashier who built it. When the person at the till now is somebody
    else, the restore answer says so, and the banner says it in Arabic - a cart that comes
    back silently as "yours" is the defect this table exists to fix. The other direction is
    asserted too: a cart this cashier built is not labelled, because a label that is always
    on is not a label.
    """
    env = await _env(client, db_session, branch)
    till = await _till(db_session, branch)
    mine = (await _save(client, env, branch, [_line(env)])).json()["data"]["draft"]
    assert mine["from_earlier_shift"] is False
    assert (await _read(client))["draft"]["from_earlier_shift"] is False

    # Somebody else's shift built this cart on the same till.
    other_username = await _seed_role_user(db_session, "cashier", branch.id)
    other_id = await db_session.scalar(select(User.id).where(User.username == other_username))
    await db_session.execute(
        text("UPDATE pos_draft_invoices SET cashier_id = :cid WHERE till_id = :tid"),
        {"cid": other_id, "tid": till.id},
    )
    await db_session.commit()

    restored = await _read(client)
    assert restored["draft"] is not None, "the cart is still there - it is labelled, not hidden"
    assert restored["draft"]["from_earlier_shift"] is True


async def test_a_new_session_with_the_same_cashier_labels_the_cart_and_drops_the_prescription(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """THE MORNING CASE: the same person, a new drawer, yesterday's cart on the counter.

    The flag used to compare cashier ids, so this exact case - the night cashier back on
    the same till - read as "this shift's cart". It is now the shift boundary: a draft last
    written before the drawer that is open now was opened belongs to a shift that ended.

    And the prescription does not cross that boundary. The line comes back with its
    medication, quantity and price; prescriptionItemId and prescriptionRemainingHint are
    removed and the line says so, because a confirm dialog is a thing a cashier taps
    through at nine in the morning. Within the same session the linkage survives - that is
    the other half of the rule, asserted first.
    """
    env = await _env(client, db_session, branch)
    till = await _till(db_session, branch)
    from pharmaos_api.services import cashier_service

    line = _line(env)
    line["prescriptionItemId"] = str(uuid.uuid4())
    line["prescriptionRemainingHint"] = "3"
    await _save(client, env, branch, [line])

    # Same session: the linkage is the patient's and the cashier still sees it.
    same = await _read(client)
    assert same["draft"]["from_earlier_shift"] is False
    assert same["lines"][0]["prescriptionItemId"] == line["prescriptionItemId"]

    # Close the drawer and open a new one on the same till, same cashier.
    open_session = await cashier_service.get_open_session(
        db_session, branch_id=branch.id, cashier_id=env.seller.id
    )
    assert open_session is not None
    await cashier_service.close_session(
        db_session, actor=env.seller, cash_session=open_session, counted_cash=Decimal("100.00")
    )
    await db_session.commit()
    await cashier_service.open_session(
        db_session,
        actor=env.seller,
        branch_id=branch.id,
        opening_float=Decimal("0.00"),
        till_id=till.id,
    )
    await db_session.commit()

    after = await _read(client)
    assert after["draft"] is not None, "the cart is still offered - it is labelled, not hidden"
    assert after["draft"]["from_earlier_shift"] is True, (
        "a new session with the SAME cashier is a new shift: the cart was last written "
        "before this drawer was opened"
    )
    restored_line = after["lines"][0]
    assert restored_line["prescriptionItemId"] is None
    assert restored_line["prescriptionRemainingHint"] is None
    assert restored_line["prescriptionDropped"] is True
    assert restored_line["medicationId"] == line["medicationId"]
    assert restored_line["quantity"] == line["quantity"]


async def test_a_draft_on_another_till_is_not_returned(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Two counters, one branch, one database: till B must not read till A's cart.

    The route resolves the till from the request's address and keys every query on it, so
    this is a claim about the key rather than about luck. Asserted at the service layer,
    which is the layer that owns the key: the route only supplies the id.
    """
    env = await _env(client, db_session, branch)
    till_a = await _till(db_session, branch)
    await _save(client, env, branch, [_line(env)])

    # A unique address per run: the till address is unique across the table, and this
    # database is shared with every other run that has ever executed this test.
    tag = uuid.uuid4().int
    other = Till(
        branch_id=branch.id,
        code=f"T{uuid.uuid4().hex[:4]}",
        label="كاشير 2",
        client_address=f"10.{(tag >> 16) & 255}.{(tag >> 8) & 255}.{tag & 255}",
    )
    db_session.add(other)
    await db_session.commit()

    from pharmaos_api.services import pos_draft_service as svc

    row_a, _ = await svc.load(db_session, till_id=till_a.id)
    row_b, _ = await svc.load(db_session, till_id=other.id)
    assert row_a is not None
    assert row_b is None, "till B must not be handed till A's cart, whoever is logged in"


async def test_a_draft_from_another_branch_is_never_moved_onto_this_till(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The same cashier, another branch: the prices and the stock are not this branch's."""
    env = await _env(client, db_session, branch)
    till = await _till(db_session, branch)
    await _save(client, env, branch, [_line(env)])

    from pharmaos_api.models import Branch as BranchModel

    other_branch = BranchModel(
        name=f"فرع آخر {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP"
    )
    db_session.add(other_branch)
    await db_session.commit()

    # Point the draft at the other branch, then save from this one: refused, not moved.
    await db_session.execute(
        text("UPDATE pos_draft_invoices SET branch_id = :bid WHERE till_id = :tid"),
        {"bid": other_branch.id, "tid": till.id},
    )
    await db_session.commit()

    response = await client.put(
        "/api/v1/pos/draft",
        json={"branch_id": str(branch.id), "cart": {"lines": [_line(env)]}},
        headers={"X-CSRF-Token": env.csrf},
    )
    assert response.status_code == 409, response.text


async def test_discard_removes_the_draft_and_is_audited(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    await _till(db_session, branch)
    await _save(client, env, branch, [_line(env)])

    discarded = await client.request(
        "DELETE",
        "/api/v1/pos/draft",
        headers={"X-CSRF-Token": env.csrf},
        json={"reason": "العميل غيّر رأيه"},
    )
    assert discarded.status_code == 200, discarded.text
    assert discarded.json()["data"]["discarded"] is True

    restored = await _read(client)
    assert restored["draft"] is None
    assert restored["expired"] is False
    actions = (
        (await db_session.execute(select(AuditLog.action).where(AuditLog.branch_id == branch.id)))
        .scalars()
        .all()
    )
    assert "pos_draft.discarded" in actions


async def test_a_cart_line_without_a_quantity_is_refused(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    await _till(db_session, branch)
    line = _line(env)
    line["quantity"] = "0"
    refused = await _save(client, env, branch, [line])
    assert refused.status_code == 422, refused.text


async def test_a_draft_from_another_branch_is_refused(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    await _till(db_session, branch)
    refused = await client.put(
        "/api/v1/pos/draft",
        headers={"X-CSRF-Token": env.csrf},
        json={"branch_id": str(uuid.uuid4()), "cart": {"lines": [_line(env)]}},
    )
    assert refused.status_code == 422, refused.text
