"""The stock rules, defined once: low stock, out of stock, sellable stock and the
expiry windows.

Every stock number this product shows comes from one of four questions, and
each of them is answered here and nowhere else.

1. **Is this row below its reorder point?** The threshold is the reorder point
   when one is set, else the minimum level, else zero — and zero means "no
   policy for this item", not "reorder everything". One expression answers it,
   and an item with nothing left is out of stock rather than low, so the two
   totals never count the same row.

2. **Does the row count toward a low-stock or out-of-stock total?** A row the
   branch switched tracking off for (``branch_inventory.is_tracked``, F4) still
   belongs in the stock list a manager reads, and still reads as low beside its
   own reorder point — but it must not open an alert or feed the shortage list,
   because the alert board has no other way to silence an item (migration
   ``20261031000100``). So "tracked only" is part of the ALERT rule and not of
   the LISTING rule. Both predicates are named here, so no surface has to
   remember which one it is; the caller passes ``tracked_only``.

3. **How soon does this batch expire?** ``critical`` up to 30 days out,
   ``warning`` up to 90 days out, ``expired`` before today. The reporting
   screen splits the warning window at 60 days for display; that is a bucket
   over the same two constants, not a third rule.

4. **Can this batch be sold at all?** Active, not deleted, not past its expiry
   date, and something left after the units held for inspection. This is the
   question the till asks before it dispenses and the question the purchasing
   engine asks before it counts stock as stock: a lot that expired last week is
   still on the shelf and is still inside ``branch_inventory.cached_quantity``
   until somebody runs the expiry sweep, and the sweep is a BUTTON rather than
   a cadence. An engine that buys against the raw cache buys stock it cannot
   sell.

Why this module exists. The answers used to be written out at each call site,
and the copies had already drifted:

- the threshold expression in four modules — ``inventory_service``,
  ``alerts_service``, ``shortage_service``, ``mobile_read``;
- the 90-day horizon as a bare literal in three queries of the mobile read
  model, a fourth copy as ``counters.EXPIRING_WINDOW_DAYS``, and a fifth as
  ``inventory_service.NEAR_EXPIRY_WARNING_DAYS`` beside the
  ``EXPIRY_WARNING_DAYS`` it duplicated;
- the expiry bucket as a SQL ``CASE`` in the mobile read model and a Python
  branch in ``inventory_service``;
- "out of stock" as ``= 0`` in the web report and the alert evaluator and as
  ``<= 0`` in the mobile read model.

A rule written twice is a rule that can disagree with itself, and when it does,
nothing fails: the phone quietly counts a different number of low items than the
screen the pharmacist is standing at, and the low-stock card disagrees with the
list it opens. ``tests/test_stock_rules_agree.py`` is the test that fails when
they do.

Why SQL fragments and not one function per number. The rule has to run inside
the caller's query — as a ``WHERE`` for a list, a ``FILTER`` for a count, an
``ORDER BY`` key for "low stock first" — or the query stops using its index. So
the fragments are the definition, and the ``count_*`` helpers are the one
implementation for the surfaces that only need a number.

Aliases. The fragments name the table alias ``bi`` (``branch_inventory``) by
default because that is the alias every caller already uses; a caller with a
different alias passes it and nothing else about the rule changes.
"""

from __future__ import annotations

import datetime as dt
import re
import uuid
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# --------------------------------------------------------------------------
# 1. Low stock — the threshold, and the two comparisons built on it
# --------------------------------------------------------------------------

#: reorder point if set, else the minimum level, else 0 ("no policy").
LOW_STOCK_THRESHOLD_SQL = "COALESCE(NULLIF(bi.reorder_point, 0), NULLIF(bi.min_stock_level, 0), 0)"

#: The three predicates for the default alias ``bi``, as module CONSTANTS.
#:
#: A caller that embeds one of these in its own query is interpolating SQL text, and
#: what it interpolates has to read as a constant rather than as a value: the A03 gate
#: (``tests/test_hardening_m8.py::test_no_sql_is_built_by_interpolating_runtime_values``)
#: cannot tell a fragment that arrives as a function call from one that arrives as
#: input, and it is right to refuse the call form — a query built by calling something
#: is a query whose shape depends on a runtime answer. The functions below return these
#: same strings, so the rule still has exactly one definition.
TRACKED_SQL = "bi.is_tracked"
IS_OUT_OF_STOCK_SQL = "bi.cached_quantity <= 0"
IS_LOW_STOCK_SQL = (
    f"{LOW_STOCK_THRESHOLD_SQL} > 0 AND bi.cached_quantity > 0 "
    f"AND bi.cached_quantity <= {LOW_STOCK_THRESHOLD_SQL}"
)

#: A table alias reaches SQL as an identifier, and an identifier cannot be a bound
#: parameter, so it is checked where it is interpolated instead of trusted from the
#: caller: a plain (optionally schema-free, dotted) lowercase identifier or nothing.
_IDENTIFIER = re.compile(r"[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)?\Z")


def _checked(identifier: str) -> str:
    """Refuse anything that is not a plain SQL identifier — loudly, not by escaping."""
    if not _IDENTIFIER.match(identifier):
        raise ValueError(f"refusing a SQL identifier that is not plain: {identifier!r}")
    return identifier


def low_stock_threshold_sql(alias: str = "bi") -> str:
    """The threshold expression for ``alias`` (default ``bi``)."""
    if alias == "bi":
        return LOW_STOCK_THRESHOLD_SQL
    return LOW_STOCK_THRESHOLD_SQL.replace("bi.", f"{_checked(alias)}.")


def is_low_stock_sql(*, quantity: str | None = None, alias: str = "bi") -> str:
    """``<quantity> is low: above zero and at or below a real threshold``.

    Three conditions, and the two boundaries are both load-bearing:

    * the threshold must be greater than zero — zero is "no policy", and an item
      with no policy is not low, it is unmanaged;
    * the quantity must be greater than zero — an item with nothing left is OUT,
      not low. The two states are disjoint so a card, a badge and a list row can
      never count the same item in both, which is what the old web count (which
      excluded zero) and the old mobile count (which did not) disagreed about.
    """
    if quantity is None and alias == "bi":
        return IS_LOW_STOCK_SQL
    qty = quantity or f"{_checked(alias)}.cached_quantity"
    threshold = low_stock_threshold_sql(alias)
    return f"{threshold} > 0 AND {qty} > 0 AND {qty} <= {threshold}"


def is_out_of_stock_sql(*, quantity: str | None = None, alias: str = "bi") -> str:
    """Nothing left to sell.

    ``<= 0`` rather than ``= 0``: the cache is recomputed from the batch rows
    after every movement (``inventory_service.recompute_cached_quantity``), so a
    negative cache is a bug and not a fourth state — and a row that said -4
    would still be out of stock.
    """
    if quantity is None and alias == "bi":
        return IS_OUT_OF_STOCK_SQL
    qty = quantity or f"{_checked(alias)}.cached_quantity"
    return f"{qty} <= 0"


def tracked_sql(alias: str = "bi") -> str:
    """The F4 switch: the branch has stock tracking ON for this item."""
    if alias == "bi":
        return TRACKED_SQL
    return f"{_checked(alias)}.is_tracked"


def low_stock_threshold(reorder_point: Decimal | None, min_stock_level: Decimal | None) -> Decimal:
    """The Python half of :data:`LOW_STOCK_THRESHOLD_SQL`, for a row already in hand."""
    for value in (reorder_point, min_stock_level):
        if value is not None and Decimal(value) != 0:
            return Decimal(value)
    return Decimal(0)


def is_low_stock(
    quantity: Decimal | None,
    reorder_point: Decimal | None,
    min_stock_level: Decimal | None,
) -> bool:
    """The Python half of :func:`is_low_stock_sql`, for a row already in hand."""
    if quantity is None:
        return False
    qty = Decimal(quantity)
    threshold = low_stock_threshold(reorder_point, min_stock_level)
    return qty > 0 and threshold > 0 and qty <= threshold


# --------------------------------------------------------------------------
# 2. Expiry — the windows, the bucket, and the predicates built on them
# --------------------------------------------------------------------------

#: A batch expiring inside this many days is CRITICAL (CLAUDE.md ALERT_RULES).
EXPIRY_CRITICAL_DAYS = 30
#: The reporting screen's mid split inside the warning window. Display only.
EXPIRY_MID_DAYS = 60
#: The reporting horizon: a batch expiring inside this many days is a WARNING.
EXPIRY_WARNING_DAYS = 90

EXPIRY_BUCKETS = ("expired", "critical", "warning")


def expiry_bucket(days_left: int) -> str | None:
    """The bucket a batch with ``days_left`` days to expiry belongs to.

    ``None`` means "not near expiry" — outside every window. A batch expiring
    today has ``days_left == 0`` and is ``critical``; the ``expired`` bucket
    starts the day after, so no batch is in two buckets.
    """
    if days_left < 0:
        return "expired"
    if days_left <= EXPIRY_CRITICAL_DAYS:
        return "critical"
    if days_left <= EXPIRY_WARNING_DAYS:
        return "warning"
    return None


def expiry_window_days(bucket: str) -> tuple[int | None, int]:
    """``(min_days, max_days)`` a bucket covers, inclusive, in days from today.

    ``min_days`` is ``None`` for the expired bucket, which has no lower edge.
    The windows are derived from the bucket function's own constants, so a
    filter and a displayed bucket cannot disagree.
    """
    if bucket == "expired":
        return None, -1
    if bucket == "critical":
        return 0, EXPIRY_CRITICAL_DAYS
    if bucket == "warning":
        return EXPIRY_CRITICAL_DAYS + 1, EXPIRY_WARNING_DAYS
    raise ValueError(f"unknown expiry bucket: {bucket!r}")


def expiry_bucket_sql(bucket: str, *, column: str = "expiry_date", today: str = ":today") -> str:
    """A SQL predicate selecting exactly the rows :func:`expiry_bucket` buckets.

    Written as ``days_left BETWEEN low AND high`` — the same integers
    :func:`expiry_bucket` is handed — rather than as date arithmetic, so the
    predicate reads as the rule and the bound ``:today`` is unambiguously a date.
    """
    low, high = expiry_window_days(bucket)
    days_left = f"({_checked(column)} - CAST({today} AS date))"
    if low is None:
        return f"{days_left} < 0"
    return f"{days_left} BETWEEN {low} AND {high}"


#: The availability rule, for the default alias ``mb``: a batch row the till can
#: dispense from.
#:
#: THE definition of "sellable" at the batch level. An expired lot is not sellable
#: however much of it is on the shelf, and held units are inside ``quantity`` but
#: are not for sale until a pharmacist releases them (20261217001000), which is
#: why the comparison is on the difference and never on the raw quantity.
#:
#: The ORM reader ``inventory_service.sellable_stock_subquery`` says the same
#: thing in column expressions, because a ``select()`` cannot embed SQL text; the
#: raw-SQL readers (``inventory_service.stock_truth_for``, the purchasing engine)
#: read THIS constant, so the rule has one written form per query builder and no
#: third copy anywhere.
SELLABLE_BATCH_SQL = (
    "mb.status = 'active' AND NOT mb.is_deleted AND mb.expiry_date >= :today "
    "AND mb.quantity > mb.held_quantity"
)

#: The expiring window as a PREDICATE, for the default alias ``mb`` - the same
#: constants :func:`expiry_bucket` buckets by, so a filter and a displayed bucket
#: cannot disagree.
EXPIRING_SOON_SQL = (
    "mb.status = 'active' AND mb.quantity > 0 AND NOT mb.is_deleted "
    "AND mb.expiry_date >= :today AND mb.expiry_date <= :horizon"
)


def expiring_soon_sql(
    *,
    alias: str = "mb",
    today: str = ":today",
    horizon: str = ":horizon",
) -> str:
    """Sellable stock that expires inside the reporting horizon.

    Active batches holding quantity, from today through
    ``today + EXPIRY_WARNING_DAYS`` — the same window ``expiry_alerts`` reports
    and the same window the dashboard badge counts.
    """
    if alias == "mb" and today == ":today" and horizon == ":horizon":
        return EXPIRING_SOON_SQL
    alias = _checked(alias)
    return (
        f"{alias}.status = 'active' AND {alias}.quantity > 0 AND NOT {alias}.is_deleted "
        f"AND {alias}.expiry_date >= {today} AND {alias}.expiry_date <= {horizon}"
    )


def expiring_horizon(today: dt.date) -> dt.date:
    """The last date :func:`expiring_soon_sql` counts, for the ``:horizon`` bind."""
    return today + dt.timedelta(days=EXPIRY_WARNING_DAYS)


# --------------------------------------------------------------------------
# 3. The counts — one implementation for every surface that needs a number
# --------------------------------------------------------------------------


async def count_low_stock(
    session: AsyncSession, branch_id: uuid.UUID, *, tracked_only: bool = False
) -> int:
    """How many items are at or below their reorder point.

    ``tracked_only`` is the ALERT rule (what the alert board and the shortage
    list see); the default is the LISTING rule (what the stock list and its
    report count). Deleted medications are not stock and are excluded either
    way — the cache row outlives the catalogue row it describes.
    """
    where = [
        "bi.branch_id = :b",
        "NOT bi.is_deleted",
        "NOT m.is_deleted",
        is_low_stock_sql(),
    ]
    if tracked_only:
        where.append(tracked_sql())
    sql = (
        f"SELECT COUNT(*) FROM branch_inventory bi "  # noqa: S608 (module constants)
        "JOIN medications m ON m.id = bi.medication_id "
        f"WHERE {' AND '.join(where)}"
    )
    return int((await session.execute(text(sql), {"b": branch_id})).scalar_one())


async def count_out_of_stock(
    session: AsyncSession, branch_id: uuid.UUID, *, tracked_only: bool = False
) -> int:
    """How many items have nothing left to sell (see :func:`count_low_stock`)."""
    where = [
        "bi.branch_id = :b",
        "NOT bi.is_deleted",
        "NOT m.is_deleted",
        is_out_of_stock_sql(),
    ]
    if tracked_only:
        where.append(tracked_sql())
    sql = (
        f"SELECT COUNT(*) FROM branch_inventory bi "  # noqa: S608 (module constants)
        "JOIN medications m ON m.id = bi.medication_id "
        f"WHERE {' AND '.join(where)}"
    )
    return int((await session.execute(text(sql), {"b": branch_id})).scalar_one())


async def count_expiring_soon(
    session: AsyncSession, branch_id: uuid.UUID, *, today: dt.date | None = None
) -> int:
    """How many sellable batches expire inside the reporting horizon."""
    day = today or _pharmacy_today()
    sql = (
        f"SELECT COUNT(*) FROM medication_batches mb "  # noqa: S608 (module constant)
        f"WHERE mb.branch_id = :b AND {expiring_soon_sql()}"
    )
    return int(
        (
            await session.execute(
                text(sql), {"b": branch_id, "today": day, "horizon": expiring_horizon(day)}
            )
        ).scalar_one()
    )


def _pharmacy_today() -> dt.date:
    """Imported here, not at module scope, so this module stays import-free of
    the app settings while still using the pharmacy's own business date."""
    from pharmaos_api.timeutil import pharmacy_today

    return pharmacy_today()


__all__: list[str] = [
    "EXPIRING_SOON_SQL",
    "IS_LOW_STOCK_SQL",
    "IS_OUT_OF_STOCK_SQL",
    "SELLABLE_BATCH_SQL",
    "TRACKED_SQL",
    "EXPIRY_BUCKETS",
    "EXPIRY_CRITICAL_DAYS",
    "EXPIRY_MID_DAYS",
    "EXPIRY_WARNING_DAYS",
    "LOW_STOCK_THRESHOLD_SQL",
    "count_expiring_soon",
    "count_low_stock",
    "count_out_of_stock",
    "expiring_horizon",
    "expiring_soon_sql",
    "expiry_bucket",
    "expiry_bucket_sql",
    "expiry_window_days",
    "is_low_stock",
    "is_low_stock_sql",
    "is_out_of_stock_sql",
    "low_stock_threshold",
    "low_stock_threshold_sql",
    "tracked_sql",
]
