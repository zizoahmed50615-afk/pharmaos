"""The stock rules are one definition, and every surface that shows them agrees.

`services/stock_rules.py` owns "low stock", "out of stock", "expiring soon" and
the expiry buckets. This file is the test that fails when a surface stops using
it — the failure mode that motivated the module: the same question answered in
two places, drifting silently, with the phone showing a different number of low
items than the screen the pharmacist is standing at and nothing going red.

Each test compares surfaces that a person actually looks at against each other
AND against a hand-counted expected number, so a rule that is shared but wrong
still fails:

* the mobile overview screen, the mobile dashboard card, the stock-level report
  summary and the filtered stock list — four answers to "how many are low";
* the expiring-90 counter route, the expiry screen, the expiry-alerts report and
  the overview's "expiring soon" — four answers to "how many expire soon";
* the alert engine's findings against the tracked-only rule, because the alert
  board and the shortage list deliberately exclude items the branch has switched
  tracking off for while the stock list still shows them.

The seeded branch below is built to break a careless implementation: a low item
at exactly its threshold, a low item that only has a minimum level, an untracked
low item, an untracked out-of-stock item, an item with no policy at all, a
deleted medication, a batch expiring today, one at 30, one at 31, one at 90 and
one at 91 days, a zero-quantity batch and a quarantined batch.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, User
from pharmaos_api.services import alerts_service, inventory_service, mobile_read, stock_rules
from pharmaos_api.timeutil import pharmacy_today

EXPIRING_90 = "/api/v1/inventory/counters/expiring-90"


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع قواعد {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _medication(db_session: AsyncSession, *, deleted: bool = False) -> Medication:
    med = Medication(
        trade_name=f"صنف {uuid.uuid4().hex[:8]}",
        trade_name_ar=f"صنف {uuid.uuid4().hex[:4]}",
        is_deleted=deleted,
    )
    db_session.add(med)
    await db_session.commit()
    return med


async def _cache_row(
    db_session: AsyncSession,
    branch: Branch,
    med: Medication,
    *,
    quantity: str,
    reorder_point: str | None = None,
    min_stock_level: str | None = None,
    tracked: bool = True,
) -> None:
    await db_session.execute(
        text(
            "INSERT INTO branch_inventory (branch_id, medication_id, cached_quantity, "
            "reorder_point, min_stock_level, is_tracked) "
            "VALUES (:b, :m, :q, :r, :n, :t)"
        ).bindparams(
            b=branch.id,
            m=med.id,
            q=Decimal(quantity),
            r=Decimal(reorder_point) if reorder_point is not None else None,
            n=Decimal(min_stock_level) if min_stock_level is not None else None,
            t=tracked,
        )
    )
    await db_session.commit()


async def _batch(
    db_session: AsyncSession,
    branch: Branch,
    med: Medication,
    *,
    days: int,
    quantity: str = "5",
    status: str = "active",
) -> None:
    await db_session.execute(
        text(
            "INSERT INTO medication_batches (branch_id, medication_id, batch_number, "
            "expiry_date, quantity, purchase_price, status) "
            "VALUES (:b, :m, :n, :e, :q, :p, :s)"
        ).bindparams(
            b=branch.id,
            m=med.id,
            n=f"B{uuid.uuid4().hex[:8]}",
            e=pharmacy_today() + dt.timedelta(days=days),
            q=Decimal(quantity),
            p=Decimal("10.0000"),
            s=status,
        )
    )
    await db_session.commit()


async def _seed(db_session: AsyncSession, branch: Branch) -> dict[str, Medication]:
    """The branch the docstring describes. Returns the items by short name."""
    items: dict[str, Medication] = {}
    rows = {
        # name: (tracked, reorder_point, min_stock_level, quantity)
        "low_at_threshold": (True, "5", None, "5"),
        "low_by_minimum": (True, None, "10", "9"),
        "low_untracked": (False, "5", None, "1"),
        "out_tracked": (True, "3", None, "0"),
        "out_untracked": (False, None, None, "0"),
        "ok": (True, "2", None, "50"),
        "no_policy": (True, None, None, "0"),
        "deleted_medication": (True, "5", None, "1"),
    }
    for name, (tracked, reorder, minimum, quantity) in rows.items():
        med = await _medication(db_session, deleted=name == "deleted_medication")
        await _cache_row(
            db_session,
            branch,
            med,
            quantity=quantity,
            reorder_point=reorder,
            min_stock_level=minimum,
            tracked=tracked,
        )
        items[name] = med

    expiry_med = await _medication(db_session)
    items["expiry_medication"] = expiry_med
    # -1 expired | 0 and 30 critical | 31, 60, 90 warning | 91 outside | 0 qty and
    # quarantined excluded.
    for days, quantity, status in (
        (-1, "5", "active"),
        (0, "5", "active"),
        (30, "5", "active"),
        (31, "5", "active"),
        (60, "5", "active"),
        (90, "5", "active"),
        (91, "5", "active"),
        (10, "0", "active"),
        (10, "5", "quarantined"),
    ):
        await _batch(db_session, branch, expiry_med, days=days, quantity=quantity, status=status)
    return items


def _card(cards: list[dict[str, object]], key: str) -> int:
    return int(next(c for c in cards if c["key"] == key)["value"])  # type: ignore[arg-type]


async def test_low_stock_is_one_number_on_every_surface(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    await _seed(db_session, branch)

    # Listing rule: the two tracked low items plus the untracked one the branch
    # still sees on its own shelf. Zero-quantity items are out, not low.
    expected_low = 3

    overview = await mobile_read.overview(db_session, branch.id)
    dashboard = await mobile_read.dashboard(db_session, actor, branch.id)
    report = await inventory_service.stock_level_report(db_session, branch_id=branch.id)
    rows, total = await inventory_service.list_inventory(
        db_session, branch_id=branch.id, low_stock_only=True
    )
    counted = await stock_rules.count_low_stock(db_session, branch.id)

    assert overview["low_stock"] == expected_low
    assert _card(dashboard["cards"], "low_stock") == expected_low
    assert report["summary"]["low_stock_count"] == expected_low  # type: ignore[index]
    assert total == expected_low
    assert len(rows) == expected_low
    assert counted == expected_low

    # ...and the row-level flag agrees with the row-level status, which is the
    # other half of the same rule.
    page = await mobile_read.inventory(
        db_session, actor, branch.id, status=None, q=None, limit=100, skip=0
    )
    for item in page["items"]:
        assert item["is_low_stock"] is (item["status"] == "low"), item


async def test_out_of_stock_is_disjoint_from_low_and_one_number_everywhere(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    await _seed(db_session, branch)

    expected_out = 3  # tracked out, untracked out, and the item with no policy

    report = await inventory_service.stock_level_report(db_session, branch_id=branch.id)
    counted = await stock_rules.count_out_of_stock(db_session, branch.id)
    low = await stock_rules.count_low_stock(db_session, branch.id)

    assert report["summary"]["out_of_stock_count"] == expected_out  # type: ignore[index]
    assert counted == expected_out
    # Disjoint: an item with nothing left is counted once, in one total.
    assert low == 3

    page = await mobile_read.inventory(
        db_session, actor, branch.id, status="out", q=None, limit=100, skip=0
    )
    assert len(page["items"]) == expected_out
    assert all(not i["is_low_stock"] for i in page["items"])


async def test_alert_rule_is_the_tracked_rule_and_says_so(
    db_session: AsyncSession, branch: Branch
) -> None:
    items = await _seed(db_session, branch)

    findings = await alerts_service._eval_low_stock(db_session, branch.id)
    out_findings = await alerts_service._eval_out_of_stock(db_session, branch.id)

    tracked_low = {str(items["low_at_threshold"].id), str(items["low_by_minimum"].id)}
    tracked_out = {str(items["out_tracked"].id), str(items["no_policy"].id)}

    assert {str(f.entity_id) for f in findings} == tracked_low
    assert {str(f.entity_id) for f in out_findings} == tracked_out
    # The counts the same rule produces with tracked_only=True agree with them.
    assert await stock_rules.count_low_stock(db_session, branch.id, tracked_only=True) == 2
    assert await stock_rules.count_out_of_stock(db_session, branch.id, tracked_only=True) == 2
    # And the difference between the two rules is exactly the untracked items —
    # not a rounding, not an accident.
    assert await stock_rules.count_low_stock(db_session, branch.id) - len(findings) == 1
    assert await stock_rules.count_out_of_stock(db_session, branch.id) - len(out_findings) == 1


async def test_expiring_soon_is_one_number_on_every_surface(
    db_session: AsyncSession,
    actor: User,
    client: httpx.AsyncClient,
    seeded_user: dict,
    branch: Branch,
) -> None:
    await _seed(db_session, branch)

    # Batches expiring in 0, 30, 31, 60 and 90 days hold stock; the 91-day one is
    # outside the horizon, and the zero-quantity and quarantined ones do not count.
    expected = 5

    overview = await mobile_read.overview(db_session, branch.id)
    dashboard = await mobile_read.dashboard(db_session, actor, branch.id)
    alerts_report = await inventory_service.expiry_alerts(db_session, branch_id=branch.id)
    counted = await stock_rules.count_expiring_soon(db_session, branch.id)

    login = await client.post(
        "/api/v1/auth/login",
        json={"username": seeded_user["username"], "password": seeded_user["password"]},
    )
    assert login.status_code == 200, login.text
    counter = await client.get(EXPIRING_90, params={"branch_id": str(branch.id)})
    assert counter.status_code == 200, counter.text
    counter_count = int(counter.json()["data"]["count"])

    assert overview["expiring_soon"] == expected
    assert _card(dashboard["cards"], "expiring_soon") == expected
    assert counted == expected
    assert counter_count == expected
    # The report splits the same window into 30 / 60 / 90 buckets, and the three
    # sellable buckets add up to the same number the other three surfaces give.
    buckets = alerts_report["buckets"]  # type: ignore[index]
    assert (
        buckets["within_30"]["count"]  # type: ignore[index]
        + buckets["within_60"]["count"]  # type: ignore[index]
        + buckets["within_90"]["count"]  # type: ignore[index]
    ) == expected
    assert buckets["within_30"]["count"] == 2  # type: ignore[index]
    assert buckets["within_60"]["count"] == 2  # type: ignore[index]
    assert buckets["within_90"]["count"] == 1  # type: ignore[index]


async def test_expiry_screen_bucket_is_the_shared_bucket(
    db_session: AsyncSession, branch: Branch
) -> None:
    await _seed(db_session, branch)
    today = pharmacy_today()

    everything = await mobile_read.expiry(
        db_session, branch.id, bucket=None, days=None, limit=100, skip=0
    )
    assert len(everything["items"]) == 6  # expired + 0 + 30 + 31 + 60 + 90
    for item in everything["items"]:
        days_left = (dt.date.fromisoformat(item["expiry_date"]) - today).days
        assert item["bucket"] == stock_rules.expiry_bucket(days_left), item

    for bucket, expected in (("expired", 1), ("critical", 2), ("warning", 3)):
        page = await mobile_read.expiry(
            db_session, branch.id, bucket=bucket, days=None, limit=100, skip=0
        )
        assert len(page["items"]) == expected, bucket
        assert all(i["bucket"] == bucket for i in page["items"]), bucket

    # The SQL predicate the filter uses selects exactly the rows whose bucket the
    # Python half reports — no boundary day is in two buckets or in none.
    for bucket in stock_rules.EXPIRY_BUCKETS:
        sql = (
            "SELECT COUNT(*) FROM medication_batches mb "  # noqa: S608 (module constant)
            "WHERE mb.branch_id = :b AND mb.status = 'active' AND mb.quantity > 0 "
            "AND NOT mb.is_deleted AND mb.expiry_date <= :horizon "
            f"AND ({stock_rules.expiry_bucket_sql(bucket, column='mb.expiry_date')})"
        )
        in_sql = int(
            (
                await db_session.execute(
                    text(sql),
                    {
                        "b": branch.id,
                        "today": today,
                        "horizon": stock_rules.expiring_horizon(today),
                    },
                )
            ).scalar_one()
        )
        in_python = sum(1 for i in everything["items"] if i["bucket"] == bucket)
        assert in_sql == in_python, bucket


def test_bucket_boundaries_are_closed_and_disjoint() -> None:
    """The constants themselves: every day from a week ago to 120 out lands in
    exactly one bucket or in none, and the boundaries are the documented ones."""
    assert stock_rules.expiry_bucket(-1) == "expired"
    assert stock_rules.expiry_bucket(0) == "critical"
    assert stock_rules.expiry_bucket(30) == "critical"
    assert stock_rules.expiry_bucket(31) == "warning"
    assert stock_rules.expiry_bucket(90) == "warning"
    assert stock_rules.expiry_bucket(91) is None

    covered: dict[str, list[int]] = {"expired": [], "critical": [], "warning": []}
    for days_left in range(-7, 121):
        bucket = stock_rules.expiry_bucket(days_left)
        if bucket is not None:
            covered[bucket].append(days_left)
    assert covered["expired"] == list(range(-7, 0))
    assert covered["critical"] == list(range(0, 31))
    assert covered["warning"] == list(range(31, 91))

    # And the window helper describes exactly those days.
    for bucket, days in covered.items():
        low, high = stock_rules.expiry_window_days(bucket)
        expected = [d for d in range(-7, 121) if (low is None or d >= low) and d <= high]
        assert expected == days, bucket


def test_python_and_sql_halves_of_the_low_rule_agree() -> None:
    """The threshold helpers are one rule in two languages; this is the seam."""
    cases = [
        # (quantity, reorder_point, min_stock_level, expected_low)
        ("5", "5", None, True),
        ("6", "5", None, False),
        ("9", None, "10", True),
        ("10", None, "10", True),  # at the threshold is low, not below it
        ("11", None, "10", False),
        ("0", "5", None, False),  # out of stock, not low
        ("5", "0", "0", False),  # no policy
        ("5", None, None, False),
        ("4", "0", "4", True),  # zero reorder point falls through to the minimum
        ("5", "0", "4", False),
    ]
    for quantity, reorder, minimum, expected in cases:
        assert (
            stock_rules.is_low_stock(
                Decimal(quantity),
                Decimal(reorder) if reorder is not None else None,
                Decimal(minimum) if minimum is not None else None,
            )
            is expected
        ), (quantity, reorder, minimum)
