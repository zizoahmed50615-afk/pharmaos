"""Dashboard counter endpoints (plan item 18): the five paths the web asked for.

The web badge list (``apps/web/src/lib/home-counters.ts``) pointed at five
``/counters`` paths and the API served none of them, so every badge was hidden by
its own failure rule and the feature was dead without looking broken. These tests
pin the four routes that the schema can answer, at the exact paths the web uses,
with the branch scoping every other read has.

What is asserted, and why each assertion can fail:

* the exact path from the web list answers 200 — a typo or an unregistered router
  fails here;
* the count is the number of rows that qualify and nothing else — a missing
  predicate (a closed shortage, a resumed cart, a quarantined batch, a zero-quantity
  batch) changes the number;
* another branch's rows never appear — dropping the branch filter changes it;
* the expired/expiring split does not double count today's expiries — moving a
  boundary by one day changes it;
* an unauthenticated caller gets 401 — removing the dependency changes it.

"Out for delivery" has no route on purpose: there is no delivery model to count.
That gap is pinned in the last test, so the day someone adds the route this test
tells them the badge list has to change with it.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, ParkedSale, ShortageItem, User
from pharmaos_api.timeutil import pharmacy_today

PENDING = "/api/v1/sales/counters/pending"
LOW_STOCK = "/api/v1/inventory/counters/low-stock"
EXPIRED = "/api/v1/inventory/counters/expired"
EXPIRING_90 = "/api/v1/inventory/counters/expiring-90"


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع عدّاد {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _other_branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع آخر {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _medication(db_session: AsyncSession) -> Medication:
    med = Medication(trade_name=f"عدّاد {uuid.uuid4().hex[:6]}", trade_name_ar="دواء العدّاد")
    db_session.add(med)
    await db_session.commit()
    return med


async def _batch(
    db_session: AsyncSession,
    branch: Branch,
    med: Medication,
    *,
    days: int,
    quantity: str = "10",
    status: str = "active",
) -> None:
    """One batch, written directly so the expiry date can be any day (receiving
    refuses a past date, and a past-expiry batch is exactly what the expired
    counter has to count)."""
    await db_session.execute(
        text(
            "INSERT INTO medication_batches "
            "(branch_id, medication_id, batch_number, expiry_date, quantity, "
            " purchase_price, status) "
            "VALUES (:b, :m, :n, :e, :q, :p, :s)"
        ),
        {
            "b": branch.id,
            "m": med.id,
            "n": f"B-{uuid.uuid4().hex[:8]}",
            "e": pharmacy_today() + dt.timedelta(days=days),
            "q": Decimal(quantity),
            "p": Decimal("2.00"),
            "s": status,
        },
    )
    await db_session.commit()


async def _parked(db_session: AsyncSession, branch: Branch, status: str) -> None:
    """A parked cart in the given lifecycle state.

    chk_parked_sale_lifecycle requires the matching timestamp for resumed and
    cancelled rows, so the row is built the way the service builds it rather than
    by writing the status alone.
    """
    now = dt.datetime.now(dt.UTC)
    db_session.add(
        ParkedSale(
            branch_id=branch.id,
            cart={"lines": [{"medication_id": str(uuid.uuid4()), "qty": 1}]},
            line_count=1,
            status=status,
            resumed_at=now if status == "resumed" else None,
            cancelled_at=now if status == "cancelled" else None,
        )
    )
    await db_session.commit()


async def _shortage(db_session: AsyncSession, branch: Branch, status: str) -> None:
    db_session.add(
        ShortageItem(
            branch_id=branch.id,
            kind="pharmacy",
            source="manual",
            name_text=f"صنف {uuid.uuid4().hex[:6]}",
            status=status,
        )
    )
    await db_session.commit()


async def _login(client: httpx.AsyncClient, user: dict) -> str:
    r = await client.post(
        "/api/v1/auth/login", json={"username": user["username"], "password": user["password"]}
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]["csrf_token"]


async def _get(client: httpx.AsyncClient, path: str, branch: Branch) -> int:
    r = await client.get(path, params={"branch_id": str(branch.id)})
    assert r.status_code == 200, r.text
    body = r.json()["data"]
    assert set(body) == {"count"}, f"{path} must answer with one count, got {body}"
    return int(body["count"])


async def test_every_counter_path_the_web_asks_for_is_served(
    client: httpx.AsyncClient, seeded_user: dict, branch: Branch
) -> None:
    """The four paths from the web list, unauthenticated and then authenticated.

    An unauthenticated request must not answer with a number: a dashboard counter
    is branch data, and the route is behind a login like every other read.
    """
    for path in (PENDING, LOW_STOCK, EXPIRED, EXPIRING_90):
        anon = await client.get(path, params={"branch_id": str(branch.id)})
        assert anon.status_code == 401, f"{path} answered {anon.status_code} without a login"

    await _login(client, seeded_user)
    for path in (PENDING, LOW_STOCK, EXPIRED, EXPIRING_90):
        assert await _get(client, path, branch) == 0


async def test_pending_counts_parked_carts_only(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,
) -> None:
    other = await _other_branch(db_session)
    for status in ("parked", "parked", "resumed", "cancelled"):
        await _parked(db_session, branch, status)
    await _parked(db_session, other, "parked")

    await _login(client, seeded_user)

    # Two parked: resumed is on a till being worked, cancelled is gone, and the
    # other branch's cart belongs to the other branch.
    assert await _get(client, PENDING, branch) == 2
    assert await _get(client, PENDING, other) == 1


async def test_low_stock_counts_open_shortages_only(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,
) -> None:
    other = await _other_branch(db_session)
    for status in ("open", "open", "open", "ordered", "received", "unavailable", "cancelled"):
        await _shortage(db_session, branch, status)
    await _shortage(db_session, other, "open")

    await _login(client, seeded_user)

    assert await _get(client, LOW_STOCK, branch) == 3
    assert await _get(client, LOW_STOCK, other) == 1


async def test_expired_and_expiring_split_on_todays_date(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,
) -> None:
    """The boundary that decides both numbers.

    -1 day is expired, 0 (today) and +90 are expiring, +91 is neither, and a
    quarantined or empty batch is in no counter at all. Counted wrong, the two
    badges either double count today or drop the last day of the window.
    """
    other = await _other_branch(db_session)
    med = await _medication(db_session)
    await _batch(db_session, branch, med, days=-1)  # expired
    await _batch(db_session, branch, med, days=-30)  # expired
    await _batch(db_session, branch, med, days=0)  # expires today: expiring
    await _batch(db_session, branch, med, days=90)  # last day of the window
    await _batch(db_session, branch, med, days=91)  # just outside
    await _batch(db_session, branch, med, days=5, quantity="0")  # nothing to lose
    await _batch(db_session, branch, med, days=5, status="quarantined")
    await _batch(db_session, other, med, days=-2)

    await _login(client, seeded_user)

    assert await _get(client, EXPIRED, branch) == 2
    assert await _get(client, EXPIRING_90, branch) == 2
    assert await _get(client, EXPIRED, other) == 1
    assert await _get(client, EXPIRING_90, other) == 0


async def test_expired_tile_and_expired_alert_are_one_predicate(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,
) -> None:
    """The tile and the alert must answer the same question.

    They used to answer two: the tile counted status='active' AND expiry < today, which is
    structurally 0 the moment the expiry sweep runs, and the alert counted status='expired', which
    keeps firing about units the sweep already wrote off. So the tile went blind exactly when the
    system did its job, and the alert cried about an empty shelf - the two ways one fact can be
    wrong, side by side on the owner's home screen.

    The fact is stock past its date, so both read expiry_date < today AND quantity > 0:

    * an active past-date batch with 20 units - tile 1, alert 1;
    * after the sweep marks it 'expired' and leaves the units - both still 1, because the stock is
      still on the shelf;
    * after the write-off takes the units - both 0, because a row with nothing on hand is not stock.
    """
    from pharmaos_api.services.alerts_service import _eval_expired

    med = await _medication(db_session)
    await _batch(db_session, branch, med, days=-5, quantity="20")
    await db_session.commit()

    await _login(client, seeded_user)
    assert await _get(client, EXPIRED, branch) == 1
    assert len(await _eval_expired(db_session, branch.id)) == 1

    # The sweep: same row, same units, status now 'expired'.
    await db_session.execute(
        text(
            "UPDATE medication_batches SET status = 'expired'"
            " WHERE branch_id = :b AND medication_id = :m"
        ),
        {"b": branch.id, "m": med.id},
    )
    await db_session.commit()
    assert await _get(client, EXPIRED, branch) == 1, "the sweep left the stock on the shelf"
    assert len(await _eval_expired(db_session, branch.id)) == 1

    # The write-off: the units are gone, so the fact is gone with them.
    await db_session.execute(
        text(
            "UPDATE medication_batches SET quantity = 0"
            " WHERE branch_id = :b AND medication_id = :m"
        ),
        {"b": branch.id, "m": med.id},
    )
    await db_session.commit()
    assert await _get(client, EXPIRED, branch) == 0
    assert len(await _eval_expired(db_session, branch.id)) == 0


async def test_out_for_delivery_has_no_route_because_there_is_nothing_to_count(
    client: httpx.AsyncClient, seeded_user: dict, branch: Branch
) -> None:
    """The fifth path in the web list is still unserved, and that is deliberate.

    The schema has no delivery model, so a route here would have to invent a
    number. The badge hides when its read fails, which is honest. When deliveries
    become data, this test fails and the badge list has to be updated with it.
    """
    await _login(client, seeded_user)
    r = await client.get(
        "/api/v1/sales/counters/out-for-delivery", params={"branch_id": str(branch.id)}
    )
    assert r.status_code == 404, "a delivery counter was added: update home-counters.ts too"
