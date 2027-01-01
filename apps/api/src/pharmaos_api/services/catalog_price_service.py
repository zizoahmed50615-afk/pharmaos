"""Commercial data — append-only price versions per pack, and per branch.

The rule this module exists to keep: a branch selling price is never overwritten
silently. A price change is a new row carrying the previous price, the source, the
effective date and who (or what) approved it; the previous row is closed, never
edited. The database enforces the append-only half
(catalog_price_version_immutable) and the mirror half
(catalog_price_mirror_guard): a price-managed pack's
medication_packaging.selling_price can only hold the price of its open version, so
a stray UPDATE fails instead of quietly repricing a branch.

The catalog-wide version (branch_id IS NULL) is the one the POS reads through the
mirror. A branch version overrides it for that branch only and never touches the mirror.
"""

import datetime as dt
import uuid
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import ColumnElement, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    CatalogPriceVersion,
    MedicationPackaging,
    PriceBelowCostAcknowledgement,
    User,
)
from pharmaos_api.services import audit_service, catalog_provenance_service
from pharmaos_api.services.financial_redaction import can_see_financial
from pharmaos_api.timeutil import pharmacy_today

PRICE_SOURCES = frozenset({"manual", "import", "provider", "public_list", "pipeline", "rollback"})
_QUANT = Decimal("0.01")
_MAX_PRICE = Decimal("100000000")


def _money(value: Decimal | None, *, field: str, required: bool = False) -> Decimal | None:
    if value is None:
        if required:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message=f"{field} is required.")
        return None
    amount = Decimal(value)
    if amount < 0:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message=f"{field} cannot be negative.")
    if amount > _MAX_PRICE:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message=f"{field} is out of range.")
    if amount != amount.quantize(_QUANT, rounding=ROUND_HALF_UP):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=f"{field} must have at most two decimal places.",
        )
    return amount.quantize(_QUANT, rounding=ROUND_HALF_UP)


async def _move_derived_allocations(
    session: AsyncSession, *, packaging_id: uuid.UUID, pack_price: Decimal
) -> int:
    """Move every derived level's allocation with a repriced pack, in this order.

    WHY THIS LIVES HERE AND NOT IN THE PRICE TRIGGER, which is where it started: a
    trigger on `catalog_price_versions` sees the incoming price while the pack row still
    carries the old one, so for a moment the derived level is priced from a number the
    pack does not have, and the guard refuses a pack whose units would cost more than it
    (correctly). The ORM also holds those rows, so a row written by a trigger gets
    written again by the service's flush and the two orders disagree. One owner for the
    ordering, and it is the function that records the price.

    The level is written before its allocation record because the allocation guard
    compares the two: writing the record first would be refused as a disagreement.
    """
    from pharmaos_api.services import catalog_service, packaging_levels

    # THE FACTOR IS DERIVED, NOT READ. This used to read the packaging row's content_in_base_units,
    # the column backfilled once (20261223001400) that silently carried 1.000 on every row created
    # after it - so a repriced pack's derived level was priced as if one box were one tablet. The
    # derivation is the one the engine and the batch ledger use: pack_factor over the medication's
    # own levels. A chain with an unrecorded size yields None, which is "not stated" and prices
    # nothing - the same outcome as before, and not a zero that looks like a figure.
    anchor = (
        await session.execute(
            text("SELECT medication_id, level FROM medication_packaging WHERE id = :p").bindparams(
                p=packaging_id
            )
        )
    ).first()
    if anchor is None:
        return 0
    medication_id, level = anchor
    levels = await catalog_service.levels_by_medication(session, [medication_id])
    content = catalog_service.pack_factor(levels.get(medication_id, {}), int(level))
    if content is None:
        return 0
    allocation = packaging_levels.allocation_for_content(pack_price, Decimal(str(content)))
    if allocation is None:
        # A pack of one, or a content nobody stated: there is nothing below it to price.
        return 0
    level_ids = list(
        (
            await session.execute(
                text(
                    "SELECT id FROM medication_packaging WHERE derived_from_packaging_id = :p"
                    " AND NOT is_deleted AND price_kind = 'derived_allocation'"
                ).bindparams(p=packaging_id)
            )
        ).scalars()
    )
    for level_id in level_ids:
        await session.execute(
            text(
                "UPDATE medication_packaging SET selling_price = :price,"
                " price_updated_at = NOW() WHERE id = :level"
            ).bindparams(price=allocation.unit_price, level=level_id)
        )
        await session.flush()
        await session.execute(
            text(
                "UPDATE medication_unit_allocations SET pack_price = :pack_price,"
                " pack_content_base_units = :content, allocation_price = :unit_price,"
                " allocated_total = :total, unallocated_remainder = :remainder,"
                " computed_at = NOW() WHERE packaging_id = :level AND NOT is_deleted"
            ).bindparams(
                pack_price=allocation.pack_price,
                content=allocation.pack_content,
                unit_price=allocation.unit_price,
                total=allocation.allocated_total,
                remainder=allocation.unallocated_remainder,
                level=level_id,
            )
        )
        await session.flush()
    return len(level_ids)


#: Cost states a price can be in. Three, not two: "we never recorded a cost" is a different
#: fact from "the price is above cost", and a screen that shows the same thing for both tells
#: someone the price is fine when nobody has checked it.
COST_ABOVE = "above"
COST_BELOW = "below"
COST_UNKNOWN = "unknown"


@dataclass(frozen=True)
class CostCheck:
    """What a selling price is relative to the recorded cost of the pack."""

    state: str
    selling_price: Decimal
    cost: Decimal | None

    @property
    def difference(self) -> Decimal | None:
        if self.cost is None:
            return None
        # THE ROUNDING MODE IS NAMED, because the interpreter default is a rule nobody wrote down:
        # ROUND_HALF_EVEN is what Python does today and what a future Decimal context can change.
        return (self.selling_price - self.cost).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


async def check_price_against_cost(
    session: AsyncSession,
    *,
    packaging_id: uuid.UUID,
    selling_price: Decimal,
    purchase_price: Decimal | None = None,
    branch_id: uuid.UUID | None = None,
) -> CostCheck:
    """Compare a selling price to the cost recorded for that pack.

    The cost is the one supplied with this price when the caller has it (an import, a supplier
    update), otherwise the most recent cost recorded for the pack in the same scope. The
    fallback is the part that matters: a manager changing only the selling price still gets
    measured against what the pack actually costs, not against nothing.
    """
    cost = _money(purchase_price, field="purchase_price")
    if cost is None:
        stmt = (
            select(CatalogPriceVersion.purchase_price)
            .where(
                CatalogPriceVersion.packaging_id == packaging_id,
                CatalogPriceVersion.purchase_price.is_not(None),
            )
            .order_by(CatalogPriceVersion.version_no.desc())
            .limit(1)
        )
        if branch_id is not None:
            stmt = stmt.where(
                (CatalogPriceVersion.branch_id == branch_id)
                | (CatalogPriceVersion.branch_id.is_(None))
            )
        else:
            stmt = stmt.where(CatalogPriceVersion.branch_id.is_(None))
        known = (await session.execute(stmt)).scalar_one_or_none()
        cost = (
            Decimal(known).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if known is not None
            else None
        )
    if cost is None:
        return CostCheck(state=COST_UNKNOWN, selling_price=selling_price, cost=None)
    return CostCheck(
        state=COST_BELOW if selling_price < cost else COST_ABOVE,
        selling_price=selling_price,
        cost=cost,
    )


async def record_price(
    session: AsyncSession,
    *,
    actor: User | None,
    packaging_id: uuid.UUID,
    selling_price: Decimal,
    price_source: str = "manual",
    effective_date: dt.date | None = None,
    purchase_price: Decimal | None = None,
    public_price: Decimal | None = None,
    supplier_id: uuid.UUID | None = None,
    branch_id: uuid.UUID | None = None,
    last_verified_at: dt.datetime | None = None,
    note: str | None = None,
    approved_kind: str = "user",
    batch_id: uuid.UUID | None = None,
    value_state: str | None = None,
    source_url: str | None = None,
    acknowledge_below_cost: bool = False,
    commit: bool = True,
) -> CatalogPriceVersion:
    """Record one commercial version for a pack (optionally for one branch)."""
    if price_source not in PRICE_SOURCES:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown price source.")
    amount = _money(selling_price, field="selling_price", required=True)
    if amount is None:  # required=True already raised; this keeps the type honest
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="selling_price is required.")

    # THE BELOW-COST RULE LIVES AT BOTH ENDS. The till refuses (or records) a sale under cost;
    # this refuses (or records) the price that makes every sale a loss, which is the same loss
    # with nobody to catch it. The cost figure is named only to a caller allowed to see money:
    # the refusal stands for everyone else, it just cannot tell them what cost is.
    check = await check_price_against_cost(
        session,
        packaging_id=packaging_id,
        selling_price=amount,
        purchase_price=purchase_price,
        branch_id=branch_id,
    )
    show_cost = await can_see_financial(session, actor)
    if check.state == COST_BELOW and not acknowledge_below_cost:
        if show_cost:
            message = (
                f"Selling price {amount} is below the recorded cost {check.cost} "
                f"(loss of {abs(check.difference) if check.difference is not None else 0} "
                "per unit). Confirm the price to record it anyway."
            )
            details: dict[str, object] = {
                "selling_price": str(amount),
                "cost": str(check.cost),
                "difference": str(check.difference),
            }
        else:
            message = (
                "This selling price is below the recorded cost for this pack. "
                "Confirm the price to record it anyway."
            )
            details = {"selling_price": str(amount)}
        raise ApiError(ErrorCode.PRICE_BELOW_COST, 422, message=message, details=details)

    # PRICES ARE AS OF NOW, AND A FUTURE DATE IS NOT A SCHEDULE (28 Dec 2026). The column carries a
    # date, record_price accepts any date, and the version a future date creates becomes the CURRENT
    # price the moment it is written: current_price reads the row whose superseded_at is NULL and
    # never looks at the date, and this write supersedes today's open row. So a date typed as a plan
    # silently changes the price today. Checked before the row is built so the refusal costs nothing
    # and the operator reads it instead of finding the price changed.
    effective = effective_date or pharmacy_today()
    if effective > pharmacy_today():
        raise ApiError(
            ErrorCode.PRICE_EFFECTIVE_IN_FUTURE,
            422,
            details={
                "effective_date": effective.isoformat(),
                "today": pharmacy_today().isoformat(),
            },
        )

    version = CatalogPriceVersion(
        packaging_id=packaging_id,
        branch_id=branch_id,
        version_no=0,  # the trigger assigns the next number for this pack and scope
        selling_price=amount,
        purchase_price=_money(purchase_price, field="purchase_price"),
        public_price=_money(public_price, field="public_price"),
        supplier_id=supplier_id,
        price_source=price_source,
        effective_date=effective,
        last_verified_at=last_verified_at,
        note=note,
        approved_by=actor.id if actor is not None else None,
        approved_kind=approved_kind,
        batch_id=batch_id,
        created_by=actor.id if actor is not None else None,
        updated_by=actor.id if actor is not None else None,
    )
    session.add(version)
    await session.flush()
    if branch_id is None:
        # The catalog-wide price is the one the till reads through the mirror, so it is
        # the one the derived allocations follow.
        await _move_derived_allocations(session, packaging_id=packaging_id, pack_price=amount)

    state = value_state or ("verified" if source_url else "own")
    await catalog_provenance_service.record_field(
        session,
        entity_kind="price",
        entity_id=version.id,
        field="selling_price",
        value_state=state,
        source_kind=price_source if price_source in {"manual", "import", "provider"} else "manual",
        actor=actor,
        source_url=source_url,
        match_level=None,
        batch_id=batch_id,
    )
    await audit_service.record(
        session,
        AuditAction.CATALOG_PRICE_RECORDED,
        actor=actor,
        entity_type="medication_packaging",
        entity_id=packaging_id,
        metadata={
            # Always stated, so an unknown cost is a recorded fact rather than a silence that
            # reads the same as a checked price.
            "cost_state": check.state,
            "price_version_id": str(version.id),
            "version_no": version.version_no,
            "previous_selling_price": (
                str(version.previous_selling_price)
                if version.previous_selling_price is not None
                else None
            ),
            "selling_price": str(version.selling_price),
            "branch_id": str(branch_id) if branch_id is not None else None,
            "price_source": price_source,
            "effective_date": version.effective_date.isoformat(),
            "approved_kind": approved_kind,
            "batch_id": str(batch_id) if batch_id is not None else None,
        },
    )
    if check.state == COST_BELOW:
        # A price set at a loss is its own record, with the figures frozen: the sale-side table
        # says a cashier took a loss, this one says who made the loss possible. Both are read
        # through the below_cost_ledger view, which is the one thing a report should query.
        medication_id = (
            await session.execute(
                select(MedicationPackaging.medication_id).where(
                    MedicationPackaging.id == packaging_id
                )
            )
        ).scalar_one_or_none()
        session.add(
            PriceBelowCostAcknowledgement(
                branch_id=branch_id,
                packaging_id=packaging_id,
                medication_id=medication_id,
                price_version_id=version.id,
                selling_price=amount,
                cost=check.cost,
                difference=check.difference,
                price_source=price_source,
                # Two words a person can filter on, not the internal vocabulary: a bulk
                # catalogue path is an import, anything else is somebody's decision.
                approved_kind=("import" if approved_kind in ("import", "pipeline") else "user"),
                acknowledged_by=actor.id if actor is not None else None,
                created_by=actor.id if actor is not None else None,
                updated_by=actor.id if actor is not None else None,
            )
        )
        await audit_service.record(
            session,
            AuditAction.CATALOG_PRICE_BELOW_COST,
            actor=actor,
            branch_id=branch_id,
            entity_type="medication_packaging",
            entity_id=packaging_id,
            metadata={
                "price_version_id": str(version.id),
                "selling_price": str(amount),
                "cost": str(check.cost),
                "difference": str(check.difference),
                "price_source": price_source,
            },
        )
        await session.flush()
    # Transient: the state this price was set in, for the caller to show.
    version.cost_state = check.state
    if commit:
        await session.flush()
        await session.refresh(version)
    return version


async def list_price_below_cost(
    session: AsyncSession,
    *,
    approved_kind: str | None = None,
    branch_id: uuid.UUID | None = None,
    skip: int = 0,
    limit: int = 50,
) -> dict[str, object]:
    """The prices that were SET at a loss, newest first, with the count of all of them.

    This is the listing an import needs: "what did this import accept at a loss" is a number
    a person reads, with the rows behind it, not a log to grep. `total` is counted with the
    same predicate as the rows, so the number and the page cannot disagree.

    A filter that matches nothing answers total 0 and an empty page — that is an answer, not a
    failure, and the caller can tell the two apart because the request succeeded.
    """
    # ANNOTATED AS WHAT IT HOLDS. Inferred from the first element, this list was a list of
    # BinaryExpression and the two comparisons appended below are ColumnElement - mypy reported both
    # appends. At runtime the list is passed to where(*conditions), which takes ColumnElement, so
    # the annotation says what the SQL layer already expects.
    conditions: list[ColumnElement[bool]] = [PriceBelowCostAcknowledgement.is_deleted.is_(False)]
    if approved_kind is not None:
        conditions.append(PriceBelowCostAcknowledgement.approved_kind == approved_kind)
    if branch_id is not None:
        conditions.append(PriceBelowCostAcknowledgement.branch_id == branch_id)
    total = (
        await session.execute(
            select(func.count(PriceBelowCostAcknowledgement.id)).where(*conditions)
        )
    ).scalar_one()
    capped = min(max(limit, 1), 200)
    rows = (
        (
            await session.execute(
                select(PriceBelowCostAcknowledgement)
                .where(*conditions)
                .order_by(PriceBelowCostAcknowledgement.acknowledged_at.desc())
                .offset(max(skip, 0))
                .limit(capped)
            )
        )
        .scalars()
        .all()
    )
    return {
        "total": int(total),
        "rows": [
            {
                "id": str(r.id),
                "packaging_id": str(r.packaging_id),
                "medication_id": str(r.medication_id) if r.medication_id else None,
                "branch_id": str(r.branch_id) if r.branch_id else None,
                "selling_price": str(r.selling_price),
                "cost": str(r.cost),
                "difference": str(r.difference),
                "price_source": r.price_source,
                "approved_kind": r.approved_kind,
                "acknowledged_by": str(r.acknowledged_by) if r.acknowledged_by else None,
                "acknowledged_at": r.acknowledged_at.isoformat(),
            }
            for r in rows
        ],
    }


async def current_price(
    session: AsyncSession, *, packaging_id: uuid.UUID, branch_id: uuid.UUID | None = None
) -> CatalogPriceVersion | None:
    """The open version for the branch if it has one, else the catalog version."""
    if branch_id is not None:
        row = (
            await session.execute(
                select(CatalogPriceVersion).where(
                    CatalogPriceVersion.packaging_id == packaging_id,
                    CatalogPriceVersion.branch_id == branch_id,
                    CatalogPriceVersion.superseded_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if row is not None:
            return row
    return (
        await session.execute(
            select(CatalogPriceVersion).where(
                CatalogPriceVersion.packaging_id == packaging_id,
                CatalogPriceVersion.branch_id.is_(None),
                CatalogPriceVersion.superseded_at.is_(None),
            )
        )
    ).scalar_one_or_none()


async def price_history(
    session: AsyncSession, *, packaging_id: uuid.UUID, branch_id: uuid.UUID | None = None
) -> list[CatalogPriceVersion]:
    stmt = select(CatalogPriceVersion).where(CatalogPriceVersion.packaging_id == packaging_id)
    if branch_id is None:
        stmt = stmt.where(CatalogPriceVersion.branch_id.is_(None))
    else:
        stmt = stmt.where(CatalogPriceVersion.branch_id == branch_id)
    return list(
        (await session.execute(stmt.order_by(CatalogPriceVersion.version_no.desc()).limit(200)))
        .scalars()
        .all()
    )


async def pack_is_price_managed(session: AsyncSession, packaging_id: uuid.UUID) -> bool:
    """True once a pack has at least one commercial version (the guard's rule)."""
    return bool(
        (
            await session.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM catalog_price_versions "
                    "WHERE packaging_id = :p)"
                ).bindparams(p=packaging_id)
            )
        ).scalar_one()
    )
