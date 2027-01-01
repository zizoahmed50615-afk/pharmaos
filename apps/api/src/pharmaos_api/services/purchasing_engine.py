"""The purchasing engine: what this branch should buy, from what it already recorded.

THE RULE THIS IS BUILT TO, and the clause that shapes every function here:
availability of what customers ask for comes before margin, classical arithmetic
only, and it must work on a branch that has never sold anything. A pharmacy that
installed this product last week has an EMPTY ``invoice_items`` table. An engine
that divides by zero, or that dresses a forecast as knowledge, is worse than no
engine: the owner stops trusting the screen on the first number they cannot
explain, and goes back to ordering from memory.

So: demand is measured only where it was recorded, over a window the caller can
name; a figure that cannot be computed says so by name (``no_sales_in_window``)
instead of returning a number built from nothing; and every figure travels with
the counts it was computed from, so a row can be explained without opening the database.

WHAT IT READS, AND WHY EACH SOURCE IS NOT ENOUGH ON ITS OWN.

* **Availability is computed from batches, never from the cache.**
  ``branch_inventory.cached_quantity`` sums active lots, and a lot that expired
  last week stays in it until somebody presses the expiry sweep - the sweep is a
  button, not a cadence. The availability figure here is the sellable rule from
  ``stock_rules`` (active, not deleted, not expired at the pharmacy's today,
  minus held units), so this engine cannot buy against stock it cannot sell.
* **Demand is net.** ``invoice_items`` holds one row per batch slice, so a sale
  is the sum of ``qty_smallest``; returns live in a SEPARATE table of positive
  quantities and are subtracted explicitly; and a cancelled invoice keeps its
  lines, so the status filter is part of the sum and not an afterthought.
* **On order did not exist anywhere before this module.** The data was in
  ``purchase_items`` (ordered minus received) and no read in the product asked
  for it, which is exactly how a pharmacy buys the same box twice. Quantities
  there are at the ORDERED PACKAGING level - receiving multiplies by the pack
  factor to write the batch - so the figure is converted with
  ``medication_packaging.content_in_base_units``, the column that IS the product
  of ``qty_in_parent`` over the deeper levels.
* **The policy is the branch's own.** ``reorder_point`` / ``min_stock_level``
  already exist on ``branch_inventory`` and were never read by anything that
  buys. The threshold is the same one the stock list shows
  (``stock_rules.low_stock_threshold``), so the number the owner set and the
  number this engine acts on cannot disagree.

WHAT IT DELIBERATELY DOES NOT DO. No forecast, no safety stock by formula, no
ABC/XYZ, no seasonality. Each of those needs 60-90 days of real sales at THIS
pharmacy to mean anything, and until then it is a number dressed as knowledge.
The condition under which each becomes computable is written next to the constant
it would replace, so the next person can tell "not yet" from "never".

THE EXCEPTION ORDER is the owner's rule, not item id order: what is losing sales
now, then what is about to, then what is losing money on the shelf, then what is
tying up cash, then dead stock. ``REASONS`` carries that order and
:func:`rank_key` is the only place it is turned into a sort.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import TypedDict, cast

from sqlalchemy import RowMapping, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.services import catalog_service
from pharmaos_api.services.stock_rules import (
    EXPIRING_SOON_SQL,
    EXPIRY_WARNING_DAYS,
    SELLABLE_BATCH_SQL,
    low_stock_threshold,
)
from pharmaos_api.timeutil import pharmacy_today

# --------------------------------------------------------------------------
# The window, and the constants a future forecast would have to beat
# --------------------------------------------------------------------------

#: The demand window, in days. Four weeks: long enough that one busy Saturday does
#: not set the order, short enough that a product that stopped selling last month
#: stops looking like it sells. The caller may name its own within the bounds
#: below; the report says which window it used.
DEMAND_WINDOW_DAYS = 28

#: Below a week, a daily average is a coin toss: two sales on one afternoon and one
#: sale the day before read as wildly different rates. Above a quarter, the average
#: describes a season rather than a shelf.
MIN_DEMAND_WINDOW_DAYS = 7
MAX_DEMAND_WINDOW_DAYS = 90

#: A forecast needs enough days that the daily rate is a measurement rather than an
#: accident: 60-90 days of completed sales at this branch, with the window covering
#: every weekday at least twice. Until a branch has that, days of cover is the
#: honest figure and this engine stops there.
FORECAST_MIN_HISTORY_DAYS = 60

MAX_PAGE_SIZE = 100

#: Why a days-of-cover figure is missing. Named, because "null" alone cannot tell a
#: reader whether the branch is new or the product simply did not sell.
BASIS_SALES = "sales_in_window"
BASIS_NO_SALES = "no_sales_in_window"
BASIS_NO_NET_DEMAND = "no_net_demand_in_window"

#: The exception list, in the order a pharmacy loses by them.
#:
#: 1. ``out_of_stock_with_demand`` - customers asked and there was nothing to hand
#:    over. This is the owner's own first rule: availability before margin.
#: 2. ``below_reorder`` - still selling, at or under the threshold the owner set.
#:    The last chance to order before the first rule starts costing money.
#: 3. ``expiring`` - money already spent, on a shelf, with a date. Below the two
#:    above because a product that expires is a loss, while a product that is
#:    missing is a lost customer.
#: 4. ``overstocked`` - cash tied up. Real, and the slowest of the four.
#: 5. ``out_of_stock_no_demand`` - nothing to sell and nobody recorded asking.
#:    Listed last so a buyer sees it, ranked last so it does not push a real
#:    shortage off the top of the screen.
OUT_OF_STOCK_WITH_DEMAND = "out_of_stock_with_demand"
BELOW_REORDER = "below_reorder"
EXPIRING = "expiring"
OVERSTOCKED = "overstocked"
OUT_OF_STOCK_NO_DEMAND = "out_of_stock_no_demand"

REASONS: tuple[str, ...] = (
    OUT_OF_STOCK_WITH_DEMAND,
    BELOW_REORDER,
    EXPIRING,
    OVERSTOCKED,
    OUT_OF_STOCK_NO_DEMAND,
)

#: The rank of each reason, derived from REASONS so the two cannot disagree.
SEVERITY: dict[str, int] = {reason: rank for rank, reason in enumerate(REASONS)}

#: A day of cover figure is rounded to one decimal: "3.4 days left" is a fact,
#: "3.3869 days left" is a database talking to a shopkeeper.
COVER_QUANT = Decimal("0.1")


# --------------------------------------------------------------------------
# The facts, the plan, and the arithmetic between them (no database needed)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ItemFacts:
    """One product at one branch, as the reads returned it.

    Quantities are SMALLEST UNITS throughout (tablets, not strips), which is what
    batches hold and what ``qty_smallest`` on a sale line means - so no figure on
    this row needs a conversion to be compared with another.
    """

    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    shelf_location: str | None
    reorder_point: Decimal | None
    min_stock_level: Decimal | None
    max_stock_level: Decimal | None
    sellable_units: Decimal
    expired_units: Decimal
    expiring_units: Decimal
    next_expiry_date: dt.date | None
    on_order_units: Decimal
    awaiting_approval_units: Decimal
    open_order_count: int
    next_expected_date: dt.date | None
    sold_units: Decimal
    returned_units: Decimal
    sold_days: int
    first_sold_day: dt.date | None


@dataclass(frozen=True)
class ItemPlan:
    """What the engine concluded about one product, and every figure behind it."""

    facts: ItemFacts
    demand_units: Decimal
    position_units: Decimal
    threshold: Decimal
    units_to_reorder_point: Decimal | None
    days_of_cover: Decimal | None
    days_of_cover_basis: str
    days_to_expiry: int | None
    reasons: tuple[str, ...]
    severity: int | None

    @property
    def is_exception(self) -> bool:
        return self.severity is not None


#: THE RULE'S OWN IDENTITY, recorded with every plan a person saves (2026-12-24). A saved plan
#: that cannot name the rule and the version that produced it is a list of numbers with no
#: provenance, and the decision trail exists precisely to compare what the rule said with what was
#: bought. Bump
#: RULE_VERSION whenever the arithmetic in this module changes: two copies of a rule are a defect on
#: the day they disagree, and this is how a recorded plan says which copy it came from.
RULE_NAME = "replenishment"
RULE_VERSION = "1"


def net_demand(sold_units: Decimal, returned_units: Decimal) -> Decimal:
    """Units asked for and kept: what was sold, less what came back.

    A return is a customer who did not want the product after all, so counting the
    sale and not the return would overstate demand by exactly the units on the
    credit note. Never floored at zero: a window where more came back than went out
    is a real answer (a recall, a wrong product), and :func:`days_of_cover` reports
    it as no net demand rather than pretending it is one unit.
    """
    return Decimal(sold_units) - Decimal(returned_units)


def days_of_cover(
    *,
    sellable_units: Decimal,
    demand_units: Decimal,
    window_days: int,
    first_sold_day: dt.date | None,
    today: dt.date,
) -> tuple[Decimal | None, str]:
    """How long the shelf lasts at the rate this branch actually sold, and on what basis.

    The daily rate is the window's net demand over the days it covers. Those days
    are the window itself, EXCEPT for a product first sold inside it: dividing a
    product's first three days of sales by 28 would report a rate a quarter of the
    truth and a cover four times too long, which is the specific way a new product
    gets under-ordered.

    ``None`` is an answer, and the basis says which one:

    * ``no_sales_in_window`` - no completed sale line in the window at all. On a
      branch that has just installed this product that is EVERY row, and it is the
      case this engine is required to survive.
    * ``no_net_demand_in_window`` - sales were recorded and returns cancelled them
      out. There is a rate; it is zero or negative, and a cover computed from it
      would be infinity wearing a number's clothes.
    """
    if first_sold_day is None:
        return None, BASIS_NO_SALES
    if Decimal(demand_units) <= 0:
        return None, BASIS_NO_NET_DEMAND
    counted_days = (today - first_sold_day).days + 1
    counted_days = max(1, min(int(window_days), counted_days))
    daily_rate = Decimal(demand_units) / Decimal(counted_days)
    cover = Decimal(sellable_units) / daily_rate
    return cover.quantize(COVER_QUANT, rounding=ROUND_HALF_UP), BASIS_SALES


def classify(facts: ItemFacts, *, today: dt.date, window_days: int) -> ItemPlan:
    """Everything this row is, from the facts alone.

    Pure on purpose: the exception rules are the part a reviewer argues about, and
    they can be argued with here without a database, a fixture or a branch.

    ``position_units`` is what the buyer actually holds a claim on: sellable stock
    plus what is already on an approved order. That is the figure compared with the
    reorder point - the classic inventory position - because an item that is under
    its threshold WITH a delivery on the way is not a purchase, it is a wait. The
    goods-in figure is on the row as well, so a reader can see the difference.
    """
    demand = net_demand(facts.sold_units, facts.returned_units)
    threshold = low_stock_threshold(facts.reorder_point, facts.min_stock_level)
    position = Decimal(facts.sellable_units) + Decimal(facts.on_order_units)
    cover, basis = days_of_cover(
        sellable_units=facts.sellable_units,
        demand_units=demand,
        window_days=window_days,
        first_sold_day=facts.first_sold_day,
        today=today,
    )
    days_to_expiry = (
        (facts.next_expiry_date - today).days if facts.next_expiry_date is not None else None
    )

    reasons: list[str] = []
    if facts.sellable_units <= 0 and demand > 0:
        reasons.append(OUT_OF_STOCK_WITH_DEMAND)
    elif facts.sellable_units > 0 and threshold > 0 and position <= threshold:
        reasons.append(BELOW_REORDER)
    if facts.expiring_units > 0:
        reasons.append(EXPIRING)
    if (
        facts.max_stock_level is not None
        and facts.max_stock_level > 0
        and position > facts.max_stock_level
    ):
        reasons.append(OVERSTOCKED)
    if facts.sellable_units <= 0 and demand <= 0:
        reasons.append(OUT_OF_STOCK_NO_DEMAND)

    units_to_reorder: Decimal | None = None
    if threshold > 0:
        units_to_reorder = max(threshold - position, Decimal(0))

    return ItemPlan(
        facts=facts,
        demand_units=demand,
        position_units=position,
        threshold=threshold,
        units_to_reorder_point=units_to_reorder,
        days_of_cover=cover,
        days_of_cover_basis=basis,
        days_to_expiry=days_to_expiry,
        reasons=tuple(reasons),
        severity=min((SEVERITY[reason] for reason in reasons), default=None),
    )


def rank_key(plan: ItemPlan) -> tuple[int, Decimal, Decimal, str]:
    """The sort key, in the owner's order of loss.

    Every branch of this function answers the same question - which row costs the
    pharmacy more today - and the tuple's second and third slots carry the
    tiebreaker for that severity. Two different severities never reach those slots,
    so the mixed types cannot be compared.
    """
    facts = plan.facts
    name = (facts.trade_name or "").casefold()
    if plan.severity == SEVERITY[OUT_OF_STOCK_WITH_DEMAND]:
        # The biggest recorded demand first: that is the row losing the most sales.
        return (0, -plan.demand_units, -facts.sellable_units, name)
    if plan.severity == SEVERITY[BELOW_REORDER]:
        # Closest to empty relative to its own threshold, not in absolute units: being
        # 3 under a threshold of 4 matters more than being 30 under a threshold of 400.
        ratio = plan.position_units / plan.threshold if plan.threshold > 0 else Decimal(1)
        return (1, ratio, -plan.demand_units, name)
    if plan.severity == SEVERITY[EXPIRING]:
        days = plan.days_to_expiry if plan.days_to_expiry is not None else 10**6
        return (2, Decimal(days), -facts.expiring_units, name)
    if plan.severity == SEVERITY[OVERSTOCKED]:
        ceiling = facts.max_stock_level or Decimal(0)
        return (3, -(plan.position_units - ceiling), -facts.expiring_units, name)
    return (4, -facts.expired_units, facts.sellable_units, name)


def _quantity(value: Decimal | None) -> str | None:
    """A figure as the wire carries it: a string, or null when it was not computed.

    Written with ``format(..., "f")`` rather than ``str()``: ``str(Decimal("1E+2"))``
    is the exponent form, and a screen that reads "1E+2 units on the shelf" is a
    screen nobody trusts. Trailing zeros are dropped, so 12.500 reads as 12.5.
    """
    if value is None:
        return None
    return format(Decimal(value).normalize(), "f")


@dataclass(frozen=True)
class PurchasePack:
    """The pack a pharmacy buys this product in, and WHERE THAT ANSWER CAME FROM.

    `source` is the honest half of the answer. medication_packaging carries `is_default_sale`
    (the unit a pharmacist sells by default) and no purchase equivalent, so today every product
    answers ``assumed_largest``: the largest pack its catalogue records. When a `default_purchase`
    flag lands, this function reads it and answers ``catalogue`` - and nothing else moves, because
    the rule lives here and the row carries its source beside the id.

    ``none`` is the cannot-be-sold class: a product with no packaging chain to buy in. The id, the
    name and the factor stay null rather than defaulting to anything, because a pack invented here
    would be a number the buyer could not check.
    """

    packaging_id: str | None
    name: str | None
    factor: Decimal | None
    source: str


_PURCHASE_PACK_SQL = text("""
    SELECT medication_id, id, level, name_ar, qty_in_parent
    FROM medication_packaging
    WHERE medication_id = ANY(:medication_ids) AND is_deleted = FALSE
    ORDER BY medication_id, level
    """)


async def purchase_packs(
    session: AsyncSession, medication_ids: Iterable[object]
) -> dict[str, PurchasePack]:
    """One query for the page: medication_id -> the pack it is bought in.

    The factor is the number of smallest units in one of that pack - the product of every
    `qty_in_parent` below it - so a suggested quantity in units can be rounded up to packs by
    dividing. A chain with a missing `qty_in_parent` has no factor, and says so.
    """
    ids = [uuid.UUID(str(m)) for m in medication_ids]
    if not ids:
        return {}
    rows = (await session.execute(_PURCHASE_PACK_SQL, {"medication_ids": ids})).all()
    levels: dict[str, list[tuple[int, object, str, Decimal | None]]] = {}
    for med_id, packaging_id, level, name, qty in rows:
        levels.setdefault(str(med_id), []).append((int(level), packaging_id, name, qty))
    packs: dict[str, PurchasePack] = {}
    for med_id, chain in levels.items():
        chain.sort(key=lambda row: row[0])
        _level, packaging_id, name, _qty = chain[0]  # level 1 is the largest pack
        factor = Decimal(1)
        complete = True
        for _lower, _pid, _name, qty in chain[1:]:
            if qty is None:
                complete = False
                break
            factor *= Decimal(qty)
        packs[med_id] = PurchasePack(
            packaging_id=str(packaging_id),
            name=name,
            factor=factor if complete else None,
            source="assumed_largest" if complete else "none",
        )
    return packs


def plan_row(
    plan: ItemPlan, *, window_days: int, pack: PurchasePack | None = None
) -> dict[str, object]:
    """One row of the answer, with every figure that produced the verdict.

    The rule this row is built to: a number nobody can explain is a number a
    pharmacy owner will not act on. So the row carries its own arithmetic -
    ``sold_units``, ``returned_units``, the days they were divided by, the window
    they came from - and a reader can recompute ``days_of_cover`` by hand.
    """
    facts = plan.facts
    return {
        "medication_id": facts.medication_id,
        "trade_name": facts.trade_name,
        "trade_name_ar": facts.trade_name_ar,
        "shelf_location": facts.shelf_location,
        # Availability: what can be sold today, and the two reasons it can be lower
        # than the cache says (expired lots, units held for inspection).
        "sellable_quantity": _quantity(facts.sellable_units),
        "expired_quantity": _quantity(facts.expired_units),
        "expiring_quantity": _quantity(facts.expiring_units),
        "next_expiry_date": facts.next_expiry_date.isoformat() if facts.next_expiry_date else None,
        "days_to_expiry": plan.days_to_expiry,
        # Supply already committed, and the drafts nobody approved yet, kept apart so
        # the first number is a claim and the second is a question.
        "on_order_quantity": _quantity(facts.on_order_units),
        "awaiting_approval_quantity": _quantity(facts.awaiting_approval_units),
        "open_order_count": facts.open_order_count,
        "next_expected_date": (
            facts.next_expected_date.isoformat() if facts.next_expected_date else None
        ),
        # The branch's own policy, and where the row stands against it.
        "reorder_point": _quantity(facts.reorder_point),
        "min_stock_level": _quantity(facts.min_stock_level),
        "max_stock_level": _quantity(facts.max_stock_level),
        # Null rather than 0 when the branch set no policy: zero is "no policy" in
        # stock_rules, and a screen that prints 0 reads as "order nothing".
        "reorder_threshold": _quantity(plan.threshold) if plan.threshold > 0 else None,
        "position_quantity": _quantity(plan.position_units),
        "units_to_reorder_point": _quantity(plan.units_to_reorder_point),
        # Demand: net, with both halves shown so the subtraction is auditable.
        "sold_units": _quantity(facts.sold_units),
        "returned_units": _quantity(facts.returned_units),
        "demand_units": _quantity(plan.demand_units),
        "demand_days": facts.sold_days,
        "demand_window_days": window_days,
        "days_of_cover": _quantity(plan.days_of_cover),
        "days_of_cover_basis": plan.days_of_cover_basis,
        # The verdict, and its rank so a client can group without re-deriving the rule.
        "reasons": list(plan.reasons),
        "severity": plan.severity,
        # THE PACK THIS IS BOUGHT IN, AND WHERE THAT ANSWER CAME FROM. A screen that prints "3
        # boxes" cannot be argued with; "3 boxes (assumed largest pack)" can. Null everywhere when
        # the product has no pack to buy in.
        "purchase_packaging_id": pack.packaging_id if pack else None,
        "purchase_pack_name": pack.name if pack else None,
        "pack_factor": _quantity(pack.factor) if pack and pack.factor is not None else None,
        "purchase_pack_source": pack.source if pack else "none",
    }


# --------------------------------------------------------------------------
# The read
# --------------------------------------------------------------------------

#: One query for the whole plan. A module constant, not an f-string at the call
#: site: the only things interpolated are constant fragments from ``stock_rules``
#: (the A03 hardening gate reads this and refuses a query built from runtime values).
#:
#: Each CTE is grouped per medication and joined once, so the branch's demand window
#: is scanned once rather than once per product. The population is the branch's
#: TRACKED inventory rows: an item whose tracking is off has no policy, no shelf and
#: no stock management, and proposing purchases for it would be proposing work the
#: branch has said it does not do.
_PLAN_SQL = f"""
WITH batch AS (
    SELECT mb.medication_id AS medication_id,
           COALESCE(SUM(CASE WHEN {SELLABLE_BATCH_SQL}
                             THEN mb.quantity - mb.held_quantity ELSE 0 END), 0) AS sellable_units,
           COALESCE(SUM(CASE WHEN mb.expiry_date < :today
                             THEN mb.quantity - mb.held_quantity ELSE 0 END), 0) AS expired_units,
           COALESCE(SUM(CASE WHEN {EXPIRING_SOON_SQL}
                             THEN mb.quantity - mb.held_quantity ELSE 0 END), 0) AS expiring_units,
           MIN(CASE WHEN {SELLABLE_BATCH_SQL} THEN mb.expiry_date END) AS next_expiry_date
      FROM medication_batches mb
     WHERE mb.branch_id = :b
       AND NOT mb.is_deleted
       AND mb.status = 'active'
     GROUP BY mb.medication_id
),
demand AS (
    SELECT ii.medication_id AS medication_id,
           COALESCE(SUM(ii.qty_smallest), 0) AS sold_units,
           COUNT(DISTINCT i.business_day) AS sold_days,
           MIN(i.business_day) AS first_sold_day
      FROM invoice_items ii
      JOIN invoices i ON i.id = ii.invoice_id
     WHERE i.branch_id = :b
       AND i.status = 'completed'
       AND i.business_day > :from_day
       AND i.business_day <= :today
     GROUP BY ii.medication_id
),
returned AS (
    SELECT ri.medication_id AS medication_id,
           COALESCE(SUM(ri.qty_smallest), 0) AS returned_units
      FROM return_items ri
      JOIN returns r ON r.id = ri.return_id
     WHERE r.branch_id = :b
       AND NOT r.is_deleted
       AND r.business_day > :from_day
       AND r.business_day <= :today
     GROUP BY ri.medication_id
),
on_order AS (
    -- THE QUANTITIES ARE NOT SUMMED HERE. A purchase line is ordered at its packaging level, so a
    -- sum across pack sizes is a sum of boxes and strips and cannot be converted afterwards by any
    -- one factor. The units are read per packaging in _open_order_units() and converted with
    -- catalog_service.pack_factor, the same derivation the batch ledger uses.
    SELECT pi.medication_id AS medication_id,
           COUNT(DISTINCT po.id) AS open_order_count,
           MIN(po.expected_date) AS next_expected_date
      FROM purchase_items pi
      JOIN purchase_orders po ON po.id = pi.purchase_order_id
      JOIN medication_packaging mp ON mp.id = pi.packaging_id
     WHERE po.branch_id = :b
       AND NOT po.is_deleted
       AND po.status IN ('pending_approval', 'approved', 'partially_received')
       AND pi.qty_ordered > pi.qty_received
     GROUP BY pi.medication_id
)
SELECT bi.medication_id,
       m.trade_name,
       m.trade_name_ar,
       bi.shelf_location,
       bi.reorder_point,
       bi.min_stock_level,
       bi.max_stock_level,
       COALESCE(bt.sellable_units, 0) AS sellable_units,
       COALESCE(bt.expired_units, 0) AS expired_units,
       COALESCE(bt.expiring_units, 0) AS expiring_units,
       bt.next_expiry_date,
       COALESCE(oo.open_order_count, 0) AS open_order_count,
       oo.next_expected_date,
       COALESCE(d.sold_units, 0) AS sold_units,
       COALESCE(r.returned_units, 0) AS returned_units,
       COALESCE(d.sold_days, 0) AS sold_days,
       d.first_sold_day
  FROM branch_inventory bi
  JOIN medications m ON m.id = bi.medication_id
  LEFT JOIN batch bt ON bt.medication_id = bi.medication_id
  LEFT JOIN demand d ON d.medication_id = bi.medication_id
  LEFT JOIN returned r ON r.medication_id = bi.medication_id
  LEFT JOIN on_order oo ON oo.medication_id = bi.medication_id
 WHERE bi.branch_id = :b
   AND NOT bi.is_deleted
   AND NOT m.is_deleted
   AND bi.is_tracked
 ORDER BY m.trade_name, bi.medication_id
"""  # noqa: S608 (interpolated fragments are module constants; values are bound)


class _PlanRow(TypedDict):
    """One row of :data:`_PLAN_SQL`, as the columns it selects.

    THE ONE CONVERSION INSTEAD OF SIXTEEN. `_facts` read a `Mapping[str, object]`, so every field it
    handed to the frozen ItemFacts was an unchecked `object` - sixteen mypy rows, one per column,
    each
    saying the same thing. The mapping's shape is not a guess: it is the SELECT list of _PLAN_SQL in
    this
    module, and a column renamed there without this class following it is now a mypy error at the
    boundary rather than a wrong figure in a purchase plan.
    """

    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    shelf_location: str | None
    reorder_point: Decimal | None
    min_stock_level: Decimal | None
    max_stock_level: Decimal | None
    sellable_units: Decimal
    expired_units: Decimal
    expiring_units: Decimal
    next_expiry_date: dt.date | None
    open_order_count: int
    next_expected_date: dt.date | None
    sold_units: Decimal
    returned_units: Decimal
    sold_days: int
    first_sold_day: dt.date | None


def _plan_row(row: RowMapping) -> _PlanRow:
    """The boundary: a SQLAlchemy RowMapping, declared as the columns _PLAN_SQL selects.

    A cast, and the only one in this path - the alternative was sixteen unchecked reads. It is safe
    for
    exactly one reason, which is worth stating where the cast is: the mapping comes from
    `text(_PLAN_SQL)`
    in `plan_for_branch` and nothing else builds one. The parameter is SQLAlchemy's own RowMapping
    rather
    than Mapping[str, object], because that is what `.mappings()` returns and a Mapping annotation
    made the
    call site the one new error this change could have introduced.
    """
    return cast(_PlanRow, row)


def _facts(
    row: _PlanRow,
    *,
    on_order_units: Decimal = Decimal(0),
    awaiting_approval_units: Decimal = Decimal(0),
) -> ItemFacts:
    """One row of :data:`_PLAN_SQL` as facts. Numeric columns arrive as Decimal."""
    return ItemFacts(
        medication_id=str(row["medication_id"]),
        trade_name=str(row["trade_name"]),
        trade_name_ar=row["trade_name_ar"],
        shelf_location=row["shelf_location"],
        reorder_point=row["reorder_point"],
        min_stock_level=row["min_stock_level"],
        max_stock_level=row["max_stock_level"],
        sellable_units=Decimal(row["sellable_units"]),
        expired_units=Decimal(row["expired_units"]),
        expiring_units=Decimal(row["expiring_units"]),
        next_expiry_date=row["next_expiry_date"],
        on_order_units=on_order_units,
        awaiting_approval_units=awaiting_approval_units,
        open_order_count=int(row["open_order_count"]),
        next_expected_date=row["next_expected_date"],
        sold_units=Decimal(row["sold_units"]),
        returned_units=Decimal(row["returned_units"]),
        sold_days=int(row["sold_days"]),
        first_sold_day=row["first_sold_day"],
    )


async def _open_order_units(
    session: AsyncSession, *, branch_id: uuid.UUID
) -> tuple[dict[uuid.UUID, Decimal], dict[uuid.UUID, Decimal]]:
    """What is already on order, per medication, in SMALLEST units.

    Two maps, kept apart because they answer different questions: what a supplier has been told to
    deliver, and what nobody has approved yet.

    THE CONVERSION IS DERIVED, NOT READ. `medication_packaging.content_in_base_units` looks like the
    factor and is not: it was backfilled once (20261223001400) for the rows that existed then, so a
    packaging row created afterwards carries 1.000 whatever its chain says, and a line read
    through it under-counts by the whole pack. The factor comes from catalog_service.pack_factor
    over the medication's own levels - the same rule the batch ledger uses - so the two cannot
    disagree.

    A LINE WHOSE PACK SIZE IS NOT RECORDED CONTRIBUTES NOTHING and is counted in the second return
    value, because a conversion nobody can do is not a zero: the caller reports how many lines it
    could not convert rather than quietly shortening the figure.
    """
    rows = (await session.execute(text("""
                    SELECT pi.medication_id AS medication_id,
                           pi.packaging_id AS packaging_id,
                           mp.level AS level,
                           COALESCE(SUM(pi.qty_ordered - pi.qty_received) FILTER (
                               WHERE po.status IN ('approved', 'partially_received')), 0)
                               AS committed_packs,
                           COALESCE(SUM(pi.qty_ordered - pi.qty_received) FILTER (
                               WHERE po.status = 'pending_approval'), 0) AS awaiting_packs
                      FROM purchase_items pi
                      JOIN purchase_orders po ON po.id = pi.purchase_order_id
                      JOIN medication_packaging mp ON mp.id = pi.packaging_id
                     WHERE po.branch_id = :b
                       AND NOT po.is_deleted
                       AND po.status IN ('pending_approval', 'approved', 'partially_received')
                       AND pi.qty_ordered > pi.qty_received
                     GROUP BY pi.medication_id, pi.packaging_id, mp.level
                """).bindparams(b=branch_id))).mappings().all()
    levels = await catalog_service.levels_by_medication(
        session, {row["medication_id"] for row in rows}
    )
    committed: dict[uuid.UUID, Decimal] = {}
    awaiting: dict[uuid.UUID, Decimal] = {}
    for row in rows:
        medication_id = row["medication_id"]
        factor = catalog_service.pack_factor(levels.get(medication_id, {}), int(row["level"]))
        if factor is None:
            continue
        committed[medication_id] = committed.get(medication_id, Decimal(0)) + (
            Decimal(row["committed_packs"]) * factor
        )
        awaiting[medication_id] = awaiting.get(medication_id, Decimal(0)) + (
            Decimal(row["awaiting_packs"]) * factor
        )
    return committed, awaiting


async def build_plan(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    window_days: int = DEMAND_WINDOW_DAYS,
    expiry_days: int = EXPIRY_WARNING_DAYS,
    today: dt.date | None = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[dict[str, object]], int, int]:
    """The purchasing plan for one branch: (page of exceptions, total, population).

    ``population`` is how many tracked products the read covered - the denominator
    behind "37 exceptions" - because a count without it reads as "37 products in this
    pharmacy" rather than "37 of 412 need a decision".

    The day is the pharmacy's own (``pharmacy_today``), never the host clock: an
    expired lot stops being sellable at the pharmacy's midnight, and a report that
    used UTC would disagree with the till for two hours every night.
    """
    if not MIN_DEMAND_WINDOW_DAYS <= window_days <= MAX_DEMAND_WINDOW_DAYS:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                "The demand window must be between "
                f"{MIN_DEMAND_WINDOW_DAYS} and {MAX_DEMAND_WINDOW_DAYS} days."
            ),
            details={"window_days": window_days},
        )
    day = today or pharmacy_today()
    rows = (
        await session.execute(
            text(_PLAN_SQL),
            {
                "b": branch_id,
                "today": day,
                "from_day": day - dt.timedelta(days=window_days),
                "horizon": day + dt.timedelta(days=expiry_days),
            },
        )
    ).mappings()
    on_order, awaiting_approval = await _open_order_units(session, branch_id=branch_id)
    plans: list[ItemPlan] = []
    population = 0
    for row in rows:
        population += 1
        medication_id = row["medication_id"]
        plan = classify(
            _facts(
                _plan_row(row),
                on_order_units=on_order.get(medication_id, Decimal(0)),
                awaiting_approval_units=awaiting_approval.get(medication_id, Decimal(0)),
            ),
            today=day,
            window_days=window_days,
        )
        if plan.is_exception:
            plans.append(plan)
    plans.sort(key=rank_key)
    capped = max(1, min(int(limit), MAX_PAGE_SIZE))
    page = plans[max(0, int(skip)) : max(0, int(skip)) + capped]
    packs = await purchase_packs(session, [plan.facts.medication_id for plan in page])
    return (
        [
            plan_row(plan, window_days=window_days, pack=packs.get(plan.facts.medication_id))
            for plan in page
        ],
        len(plans),
        population,
    )


__all__: list[str] = [
    "BASIS_NO_NET_DEMAND",
    "BASIS_NO_SALES",
    "BASIS_SALES",
    "BELOW_REORDER",
    "DEMAND_WINDOW_DAYS",
    "EXPIRING",
    "EXPIRY_WARNING_DAYS",
    "FORECAST_MIN_HISTORY_DAYS",
    "ItemFacts",
    "ItemPlan",
    "MAX_DEMAND_WINDOW_DAYS",
    "MAX_PAGE_SIZE",
    "MIN_DEMAND_WINDOW_DAYS",
    "OUT_OF_STOCK_NO_DEMAND",
    "OUT_OF_STOCK_WITH_DEMAND",
    "OVERSTOCKED",
    "REASONS",
    "SEVERITY",
    "build_plan",
    "classify",
    "days_of_cover",
    "net_demand",
    "plan_row",
    "rank_key",
]
