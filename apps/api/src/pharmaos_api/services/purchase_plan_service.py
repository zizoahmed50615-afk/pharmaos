"""The buying plan: recommendations, decisions about them, and the comparison that judges them.

WHY THIS MODULE EXISTS. Everything else in purchasing records what was done. This records what
was SUGGESTED, by which rule, on which figures - and then what a person decided and what actually
happened. Without it an owner is asked to spend money on a number nobody can check, and the rule
can never be shown to be right or wrong about anything.

THREE THINGS THIS MODULE IS CAREFUL ABOUT, each one a way the record could lie:

1. THE UNITS. A recommendation is written at the level the pharmacy orders at (packaging_id), and
   `units_per_pack` is frozen on the line when it is written. The comparison converts what was
   bought and what was sold into those same units through that frozen factor, never through the
   catalogue's factor today: a pack size edited in the catalogue would otherwise rewrite the
   history of a comparison that was already made.

2. THE UNKNOWN. A branch with no sales history has no average demand and no days of cover, and
   both are stored as NULL. The comparison follows the same rule: if a purchased packaging level
   has no recorded pack size, the bought figure is None - "unknown" - rather than a number built
   from a factor of one, because that number would look like knowledge.

3. THE WINDOW. Each line carries its own `review_horizon_days`, so the comparison window is
   [as_of, as_of + horizon] per line, and purchases are counted by the order's own business day,
   sales by the invoice's, returns by the credit note's - the pharmacy's days, not the host's.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    Invoice,
    InvoiceItem,
    Medication,
    MedicationPackaging,
    PurchaseItem,
    PurchaseOrder,
    PurchasePlanDecision,
    PurchasePlanLine,
    Return,
    ReturnItem,
    Supplier,
    User,
)
from pharmaos_api.services import audit_service, catalog_service
from pharmaos_api.timeutil import pharmacy_today

#: The reasons the rule emits today. Deliberately not a CHECK in the database: the engine may
#: learn a new one, and a constraint would turn that into a migration. The screen translates what
#: it knows and shows an unknown code as itself beside a generic sentence.
PLAN_REASONS = frozenset({"below_reorder", "expiring", "out_of_stock_with_demand", "overstock"})

_QTY = Decimal("0.001")
_MONEY = Decimal("0.01")
_COST = Decimal("0.0001")


@dataclass(frozen=True)
class RecommendationIn:
    """One line the engine wants recorded, at the packaging level it recommends ordering at.

    Quantities here are in SMALLEST units except `suggested_qty`, which is in units of
    `packaging_id` - the same split purchase_items uses.
    """

    medication_id: uuid.UUID
    packaging_id: uuid.UUID
    on_hand_qty: Decimal
    on_order_qty: Decimal
    sold_qty_window: Decimal
    demand_window_days: int
    suggested_qty: Decimal
    reason_code: str
    supplier_id: uuid.UUID | None = None
    avg_daily_demand: Decimal | None = None
    days_of_cover: Decimal | None = None
    target_days_cover: int | None = None
    reorder_point: Decimal | None = None
    min_stock_level: Decimal | None = None
    lead_time_days: int | None = None
    unit_cost: Decimal | None = None
    review_horizon_days: int = 30
    inputs: dict[str, Any] = field(default_factory=dict)


def _qty(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return str(Decimal(value).quantize(_QTY, rounding=ROUND_HALF_UP))


def _money(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return str(Decimal(value).quantize(_MONEY, rounding=ROUND_HALF_UP))


def _factor(levels: dict[int, Decimal | None], level: int) -> Decimal | None:
    """The factor for one packaging level, from the ONE rule that defines it.

    This used to restate catalog_service.smallest_unit_factor here. It now calls it, because two
    copies of one rule are a defect on the day they disagree, and the day they disagree every
    quantity on the plan screen is wrong in a way that still looks plausible.
    """
    return catalog_service.pack_factor(levels, level)


async def _levels_by_medication(
    session: AsyncSession, medication_ids: Iterable[uuid.UUID]
) -> tuple[dict[uuid.UUID, dict[int, Decimal | None]], dict[uuid.UUID, MedicationPackaging]]:
    ids = set(medication_ids)
    if not ids:
        return {}, {}
    rows = (
        (
            await session.execute(
                select(MedicationPackaging).where(
                    MedicationPackaging.medication_id.in_(ids),
                    MedicationPackaging.is_deleted.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    levels: dict[uuid.UUID, dict[int, Decimal | None]] = {}
    by_id: dict[uuid.UUID, MedicationPackaging] = {}
    for row in rows:
        levels.setdefault(row.medication_id, {})[row.level] = row.qty_in_parent
        by_id[row.id] = row
    return levels, by_id


async def record_run(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    rule_name: str,
    rule_version: str,
    recommendations: Sequence[RecommendationIn],
    run_id: uuid.UUID | None = None,
    as_of: dt.date | None = None,
) -> dict[str, Any]:
    """Write one run of the rule: every line it produced, frozen, with its figures.

    The run id groups the lines a single computation produced, so the screen can show "the plan"
    rather than a growing pile, and so a comparison is made against the run that was acted on.
    """
    if not recommendations:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="A plan run with no lines records nothing; nothing was written.",
        )
    run = run_id or uuid.uuid4()
    day = as_of or pharmacy_today()
    levels, packaging_by_id = await _levels_by_medication(
        session, [r.medication_id for r in recommendations]
    )

    written = 0
    for rec in recommendations:
        pkg = packaging_by_id.get(rec.packaging_id)
        if pkg is None:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message=(
                    "A recommended packaging level does not belong to the medication on the same "
                    "line, or does not exist."
                ),
            )
        if pkg.medication_id != rec.medication_id:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message="A recommended packaging level belongs to a different medication.",
            )
        factor = _factor(levels.get(rec.medication_id, {}), pkg.level)
        if factor is None or factor <= 0:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message=(
                    "This medication's pack sizes are not recorded, so a recommendation at that "
                    "level cannot be compared with what is sold by the smallest unit."
                ),
            )
        session.add(
            PurchasePlanLine(
                branch_id=branch_id,
                medication_id=rec.medication_id,
                packaging_id=rec.packaging_id,
                supplier_id=rec.supplier_id,
                run_id=run,
                as_of=day,
                rule_name=rule_name,
                rule_version=rule_version,
                on_hand_qty=rec.on_hand_qty,
                on_order_qty=rec.on_order_qty,
                sold_qty_window=rec.sold_qty_window,
                demand_window_days=rec.demand_window_days,
                avg_daily_demand=rec.avg_daily_demand,
                days_of_cover=rec.days_of_cover,
                target_days_cover=rec.target_days_cover,
                reorder_point=rec.reorder_point,
                min_stock_level=rec.min_stock_level,
                lead_time_days=rec.lead_time_days,
                units_per_pack=factor,
                suggested_qty=rec.suggested_qty,
                unit_cost=rec.unit_cost,
                reason_code=rec.reason_code,
                inputs=rec.inputs or {},
                review_horizon_days=rec.review_horizon_days,
                created_by=actor.id,
            )
        )
        written += 1

    await audit_service.record(
        session,
        AuditAction.PURCHASE_PLAN_RECORDED,
        actor=actor,
        branch_id=branch_id,
        entity_type="purchase_plan_run",
        entity_id=run,
        metadata={
            "rule_name": rule_name,
            "rule_version": rule_version,
            "lines": written,
            "as_of": day.isoformat(),
        },
    )
    await session.flush()
    return {
        "run_id": str(run),
        "as_of": day.isoformat(),
        "rule_name": rule_name,
        "rule_version": rule_version,
        "lines": written,
    }


async def _latest_run(session: AsyncSession, branch_id: uuid.UUID) -> dict[str, Any] | None:
    row = (
        await session.execute(
            select(
                PurchasePlanLine.run_id,
                PurchasePlanLine.as_of,
                PurchasePlanLine.rule_name,
                PurchasePlanLine.rule_version,
            )
            .where(
                PurchasePlanLine.branch_id == branch_id,
                PurchasePlanLine.is_deleted.is_(False),
            )
            .order_by(
                PurchasePlanLine.as_of.desc(),
                PurchasePlanLine.created_at.desc(),
                PurchasePlanLine.id.desc(),
            )
            .limit(1)
        )
    ).first()
    if row is None:
        return None
    return {
        "run_id": str(row[0]),
        "as_of": row[1].isoformat(),
        "rule_name": row[2],
        "rule_version": row[3],
    }


async def _lines_of_run(
    session: AsyncSession, branch_id: uuid.UUID, run_id: uuid.UUID
) -> list[PurchasePlanLine]:
    return list(
        (
            await session.execute(
                select(PurchasePlanLine)
                .where(
                    PurchasePlanLine.branch_id == branch_id,
                    PurchasePlanLine.run_id == run_id,
                    PurchasePlanLine.is_deleted.is_(False),
                )
                .order_by(PurchasePlanLine.created_at, PurchasePlanLine.id)
            )
        )
        .scalars()
        .all()
    )


async def _decisions(
    session: AsyncSession, line_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, PurchasePlanDecision]:
    if not line_ids:
        return {}
    rows = (
        (
            await session.execute(
                select(PurchasePlanDecision).where(
                    PurchasePlanDecision.line_id.in_(list(line_ids)),
                    PurchasePlanDecision.is_deleted.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    return {row.line_id: row for row in rows}


async def _usernames(session: AsyncSession, user_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
    ids = set(user_ids)
    if not ids:
        return {}
    rows = (await session.execute(select(User).where(User.id.in_(ids)))).scalars().all()
    return {row.id: (row.full_name or row.username) for row in rows}


async def outcomes(
    session: AsyncSession, *, branch_id: uuid.UUID, lines: Sequence[PurchasePlanLine]
) -> dict[uuid.UUID, dict[str, Any]]:
    """Recommended, bought and sold for each line, in the line's own packaging units.

    This is not a forecast-accuracy metric. It is the plain record that lets a person - or the
    next version of the rule - compare what was suggested with what the pharmacy did and with what
    the shelf actually gave up, for the window the line itself named.
    """
    if not lines:
        return {}
    levels, packaging_by_id = await _levels_by_medication(
        session, [line.medication_id for line in lines]
    )
    medication_ids = {line.medication_id for line in lines}
    windows = {(line.as_of, line.review_horizon_days) for line in lines}
    today = pharmacy_today()

    bought: dict[tuple[dt.date, int], dict[uuid.UUID, dict[uuid.UUID, Decimal]]] = {}
    sold: dict[tuple[dt.date, int], dict[uuid.UUID, Decimal]] = {}
    for start, horizon in windows:
        end = start + dt.timedelta(days=horizon)
        bought[(start, horizon)] = {
            med: {pkg: qty}
            for med, pkg, qty in (
                await session.execute(
                    select(
                        PurchaseItem.medication_id,
                        PurchaseItem.packaging_id,
                        func.sum(PurchaseItem.qty_received),
                    )
                    .join(PurchaseOrder, PurchaseOrder.id == PurchaseItem.purchase_order_id)
                    .where(
                        PurchaseItem.branch_id == branch_id,
                        PurchaseItem.medication_id.in_(medication_ids),
                        PurchaseItem.is_deleted.is_(False),
                        PurchaseOrder.is_deleted.is_(False),
                        PurchaseOrder.status != "cancelled",
                        PurchaseOrder.order_date >= start,
                        PurchaseOrder.order_date <= end,
                    )
                    .group_by(PurchaseItem.medication_id, PurchaseItem.packaging_id)
                )
            ).all()
        }
        # THE BOUNDARY, ANNOTATED: dict(...) over a SQLAlchemy result is inferred from the result's
        # element type, and mypy cannot see through .all() - it read the pair as tuple[Never,
        # Never]. The query selects (medication_id, sum(qty_smallest)), which is what this
        # dict holds.
        sold_in: dict[uuid.UUID, Decimal] = {
            row[0]: row[1]
            for row in (
                await session.execute(
                    select(InvoiceItem.medication_id, func.sum(InvoiceItem.qty_smallest))
                    .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
                    .where(
                        Invoice.branch_id == branch_id,
                        InvoiceItem.medication_id.in_(medication_ids),
                        InvoiceItem.is_deleted.is_(False),
                        Invoice.is_deleted.is_(False),
                        Invoice.status != "cancelled",
                        Invoice.business_day >= start,
                        Invoice.business_day <= end,
                    )
                    .group_by(InvoiceItem.medication_id)
                )
            ).all()
        }
        # THE BOUNDARY, ANNOTATED: dict(...) over a SQLAlchemy result is inferred from the result's
        # element type, and mypy cannot see through .all() - it read the pair as tuple[Never,
        # Never]. The query selects (medication_id, sum(qty_smallest)), which is what this
        # dict holds.
        returned_in: dict[uuid.UUID, Decimal] = {
            row[0]: row[1]
            for row in (
                await session.execute(
                    select(ReturnItem.medication_id, func.sum(ReturnItem.qty_smallest))
                    .join(Return, Return.id == ReturnItem.return_id)
                    .where(
                        Return.branch_id == branch_id,
                        ReturnItem.medication_id.in_(medication_ids),
                        ReturnItem.is_deleted.is_(False),
                        Return.is_deleted.is_(False),
                        Return.business_day >= start,
                        Return.business_day <= end,
                    )
                    .group_by(ReturnItem.medication_id)
                )
            ).all()
        }
        sold[(start, horizon)] = {
            med: Decimal(sold_in.get(med) or 0) - Decimal(returned_in.get(med) or 0)
            for med in medication_ids
        }

    result: dict[uuid.UUID, dict[str, Any]] = {}
    for line in lines:
        window = (line.as_of, line.review_horizon_days)
        end = line.as_of + dt.timedelta(days=line.review_horizon_days)
        factor = Decimal(line.units_per_pack)

        # What was bought, in smallest units. A packaging level whose pack size is not recorded
        # makes the figure unknown rather than counted as one unit - see the module docstring. A
        # RUNNING TOTAL AND A FLAG, NOT ONE OPTIONAL ACCUMULATOR. The accumulator was `Decimal |
        # None` and the two unknown paths broke out before `+=`, so the addition was never reachable
        # with None at runtime - but mypy cannot see that through a break, and reported the `+=` as
        # an operator on None. The total is a Decimal that always adds, and "unknown" is its own
        # flag; the None the caller reads is decided once, after the loop.
        bought_running = Decimal(0)
        bought_unknown = False
        for pkg_id, qty in bought[window].get(line.medication_id, {}).items():
            pkg_row = packaging_by_id.get(pkg_id)
            level = pkg_row.level if pkg_row is not None else None
            if level is None:
                bought_unknown = True
                break
            pkg_factor = _factor(levels.get(line.medication_id, {}), level)
            if pkg_factor is None:
                bought_unknown = True
                break
            bought_running += Decimal(qty) * pkg_factor
        bought_smallest: Decimal | None = None if bought_unknown else bought_running

        sold_smallest = sold[window].get(line.medication_id, Decimal(0))
        result[line.id] = {
            "window_start": line.as_of.isoformat(),
            "window_end": end.isoformat(),
            "state": "open" if today <= end else "closed",
            "purchased_qty": (
                None
                if bought_smallest is None
                else _qty(bought_smallest / factor if factor else None)
            ),
            "sold_qty": _qty(sold_smallest / factor if factor else None),
        }
    return result


async def list_plan(
    session: AsyncSession, *, branch_id: uuid.UUID, can_see_financial: bool = False
) -> dict[str, Any]:
    """The newest run for a branch, each line explaining itself, with its decision and outcome."""
    run = await _latest_run(session, branch_id)
    if run is None:
        return {"run": None, "lines": [], "count": 0}
    lines = await _lines_of_run(session, branch_id, uuid.UUID(run["run_id"]))
    decisions = await _decisions(session, [line.id for line in lines])
    names = await _usernames(session, [d.decided_by for d in decisions.values()])
    med_ids = {line.medication_id for line in lines}
    medications = {
        row.id: row
        for row in (
            (await session.execute(select(Medication).where(Medication.id.in_(med_ids))))
            .scalars()
            .all()
        )
    }
    packaging = {
        row.id: row
        for row in (
            (
                await session.execute(
                    select(MedicationPackaging).where(
                        MedicationPackaging.id.in_([line.packaging_id for line in lines])
                    )
                )
            )
            .scalars()
            .all()
        )
    }
    suppliers = {
        row.id: row
        for row in (
            (
                await session.execute(
                    select(Supplier).where(
                        Supplier.id.in_(
                            [line.supplier_id for line in lines if line.supplier_id is not None]
                        )
                    )
                )
            )
            .scalars()
            .all()
        )
    }
    comparison = await outcomes(session, branch_id=branch_id, lines=lines)

    payload: list[dict[str, Any]] = []
    for line in lines:
        decision = decisions.get(line.id)
        med = medications.get(line.medication_id)
        pkg = packaging.get(line.packaging_id)
        supplier = suppliers.get(line.supplier_id) if line.supplier_id else None
        quantity = line.suggested_qty
        if decision is not None and decision.accepted_qty is not None:
            quantity = decision.accepted_qty
        value = (
            None
            if line.unit_cost is None
            else (Decimal(quantity) * Decimal(line.unit_cost)).quantize(
                _MONEY, rounding=ROUND_HALF_UP
            )
        )
        payload.append(
            {
                "id": str(line.id),
                "branch_id": str(line.branch_id),
                "medication_id": str(line.medication_id),
                "medication_name_ar": med.trade_name_ar if med else None,
                "medication_name": med.trade_name if med else None,
                "packaging_id": str(line.packaging_id),
                "packaging_name_ar": pkg.name_ar if pkg else None,
                "packaging_level": pkg.level if pkg else None,
                "supplier_id": str(line.supplier_id) if line.supplier_id else None,
                "supplier_name": supplier.name if supplier else None,
                "run_id": str(line.run_id),
                "as_of": line.as_of.isoformat(),
                "rule_name": line.rule_name,
                "rule_version": line.rule_version,
                "on_hand_qty": _qty(line.on_hand_qty),
                "on_order_qty": _qty(line.on_order_qty),
                "sold_qty_window": _qty(line.sold_qty_window),
                "demand_window_days": line.demand_window_days,
                "avg_daily_demand": (
                    None
                    if line.avg_daily_demand is None
                    else str(Decimal(line.avg_daily_demand).quantize(_COST, rounding=ROUND_HALF_UP))
                ),
                "days_of_cover": _qty(line.days_of_cover),
                "target_days_cover": line.target_days_cover,
                "reorder_point": _qty(line.reorder_point),
                "min_stock_level": _qty(line.min_stock_level),
                "lead_time_days": line.lead_time_days,
                "units_per_pack": _qty(line.units_per_pack),
                "suggested_qty": _qty(line.suggested_qty),
                "unit_cost": (
                    None
                    if line.unit_cost is None
                    else str(Decimal(line.unit_cost).quantize(_COST, rounding=ROUND_HALF_UP))
                ),
                "value": _money(value),
                "reason_code": line.reason_code,
                "review_horizon_days": line.review_horizon_days,
                "decision": (
                    None
                    if decision is None
                    else {
                        "action": decision.action,
                        "suggested_qty": _qty(decision.suggested_qty),
                        "accepted_qty": _qty(decision.accepted_qty),
                        "reason": decision.reason,
                        "decided_by_name": names.get(decision.decided_by),
                        "decided_at": decision.decided_at.isoformat(),
                    }
                ),
                "outcome": {
                    **comparison.get(line.id, {}),
                    "recommended_qty": _qty(quantity),
                },
            }
        )
    return {"run": run, "lines": payload, "count": len(payload)}


async def decide(
    session: AsyncSession,
    *,
    actor: User,
    line_id: uuid.UUID,
    action: str,
    accepted_qty: Decimal | None,
    reason: str | None,
) -> dict[str, Any]:
    """Record what a person decided about one line. One decision per line, ever.

    A second decision is refused rather than overwriting the first: the first one is what the
    pharmacy acted on, and a record that can be replaced afterwards is not evidence of anything.
    """
    line = (
        await session.execute(
            select(PurchasePlanLine).where(
                PurchasePlanLine.id == line_id,
                PurchasePlanLine.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if line is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="This recommendation does not exist.")
    existing = (
        await session.execute(
            select(PurchasePlanDecision.id).where(
                PurchasePlanDecision.line_id == line_id,
                PurchasePlanDecision.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ApiError(
            ErrorCode.PLAN_LINE_ALREADY_DECIDED,
            409,
            message="This recommendation has already been decided; a decision is not replaced.",
        )

    suggested = Decimal(line.suggested_qty)
    if action == "accept":
        accepted = suggested
    elif action == "change":
        if accepted_qty is None or Decimal(accepted_qty) <= 0:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message="A changed quantity must be a positive number of packs.",
            )
        accepted = Decimal(accepted_qty).quantize(_QTY, rounding=ROUND_HALF_UP)
        if accepted == suggested:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message=(
                    "That is the quantity the rule suggested, so this is an acceptance rather "
                    "than a change."
                ),
            )
    elif action == "reject":
        accepted = None
        if reason is None or not reason.strip():
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message=(
                    "A rejection needs a written reason: it is what the next person to read this "
                    "line will have instead of the conversation."
                ),
            )
    else:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown decision.")

    row = PurchasePlanDecision(
        branch_id=line.branch_id,
        line_id=line.id,
        action=action,
        suggested_qty=suggested,
        accepted_qty=accepted,
        reason=(reason.strip() if reason else None),
        decided_by=actor.id,
        created_by=actor.id,
    )
    session.add(row)
    await audit_service.record(
        session,
        AuditAction.PURCHASE_PLAN_DECIDED,
        actor=actor,
        branch_id=line.branch_id,
        entity_type="purchase_plan_line",
        entity_id=line.id,
        metadata={
            "action": action,
            "suggested_qty": str(suggested),
            "accepted_qty": None if accepted is None else str(accepted),
            "reason": (reason.strip() if reason else None),
            "rule_name": line.rule_name,
            "rule_version": line.rule_version,
        },
    )
    await session.flush()
    return {
        "line_id": str(line.id),
        "action": action,
        "suggested_qty": _qty(suggested),
        "accepted_qty": _qty(accepted),
        "reason": row.reason,
        "decided_by_name": actor.full_name or actor.username,
        "decided_at": row.decided_at.isoformat(),
    }
