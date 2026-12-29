"""Goods-receipt price check.

The pharmacy's workbook carries no cost data, so a unit cost exists in this
product only because somebody entered it at goods receipt. This module turns that
entry into a record: what the batch cost, what its pack sells for, the margin
those two imply, and how the selling price compares with the approved public
price on file. It also keeps the public price printed on the supplier's invoice
when the operator entered it, which makes the receipt a second, independent
witness of that price.

Two rules it does not break:

* It never changes a price. A gap is recorded and returned; the operator decides.
* It never guesses. No approved price is 'no_public_price', not zero; no invoice
  price is 'none', not the file price echoed back. A forced field gets filled
  with a guess, and a guess then becomes evidence.

Corroboration on this side is one test: exact to the piastre. There is no move
guard here, and that is a decision rather than an omission. The catalogue needs
one because its only witness is its own history, so agreeing with the previous
price proves the history and not the current value. A receipt is a current,
independent, human observation from a distributor invoice: it does not echo the
previous price, so the hole the guard closes on the catalogue does not exist
here, and a guard would only refuse to confirm the stable prices that make up
most of the catalogue. The previous approved price and the ratio are still
stored, as context for a human, but nothing gates on them.
"""

import datetime as dt
import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    CatalogPriceVersion,
    Medication,
    MedicationBatch,
    MedicationPackaging,
    ReceiptPriceCheck,
    Supplier,
    User,
)
from pharmaos_api import money
from pharmaos_api.services import catalog_price_service

# One piastre. The same allowance the catalogue uses: two decimal prices that
# differ by a piastre are the same price, anything more is a real difference.
GAP_TOLERANCE = Decimal("0.01")
_MONEY = Decimal("0.01")
_COST = Decimal("0.0001")
_PCT = Decimal("0.001")
_ZERO = Decimal("0")


def _q(value: Decimal, quant: Decimal) -> Decimal:
    """Quantize by the money rule: half-up, never the interpreter default.

    docs/money-rounding.md is explicit - "no code path may rely on the interpreter
    default" - because Python's `quantize` without `rounding=` takes the context
    setting, ROUND_HALF_EVEN, and 5.025 then becomes 5.02 where the till prints 5.03.

    `money.to_piastre` is that rule for the two-decimal case, so the money quantum goes
    through it rather than repeating the argument. The cost (four decimals) and ratio
    (three) scales are not prices and keep their own quantum, with the same rule named
    explicitly: a cost rounded half-even is a cost that disagrees with the price derived
    from it by one unit in the last place.
    """
    amount = Decimal(value)
    if quant == _MONEY:
        return money.to_piastre(amount)
    return amount.quantize(quant, rounding=ROUND_HALF_UP)


def assess_prices(
    *,
    unit_cost: Decimal,
    pack_factor: Decimal,
    selling_price: Decimal,
    public_price_on_file: Decimal | None,
    previous_public_price: Decimal | None = None,
    public_price_observed: Decimal | None = None,
) -> dict[str, Any]:
    """The arithmetic and the two verdicts, with no database and no side effects.

    Cost is stored per smallest unit; one sale unit holds `pack_factor` of them,
    so the margin compares like with like. `verdict` is the selling price against
    the approved price on file; `corroboration` is the invoice price against the
    same approved price. They are deliberately separate: a pharmacy may be selling
    at the approved price while holding an invoice that says something else.
    """
    cost_per_sale_unit = _q(Decimal(unit_cost) * Decimal(pack_factor), _COST)
    selling = Decimal(selling_price)

    margin_percent: Decimal | None = None
    if selling > _ZERO:
        margin_percent = _q((selling - cost_per_sale_unit) / selling * Decimal(100), _PCT)

    # What the selling price is measured against. The catalogue's approved price
    # when we hold one; otherwise the price printed on the invoice, which is the
    # same approved price read by the operator. A receipt on an item the catalogue
    # has never priced must still be able to warn, or the check is useless for
    # exactly the items that need it most.
    gap_egp: Decimal | None = None
    verdict: str
    verdict_basis: str
    if public_price_on_file is not None:
        basis_price: Decimal | None = Decimal(public_price_on_file)
        verdict_basis = "file"
    elif public_price_observed is not None:
        basis_price = Decimal(public_price_observed)
        verdict_basis = "observed"
    else:
        basis_price = None
        verdict_basis = "none"

    if basis_price is None:
        verdict = "no_public_price"
    else:
        gap_egp = _q(selling - basis_price, _MONEY)
        if abs(gap_egp) <= GAP_TOLERANCE:
            verdict = "match"
        elif gap_egp > _ZERO:
            # Above the approved price: a legal exposure in Egypt, not a
            # commercial preference. A distinct value, never a mild warning.
            verdict = "above_approved"
        else:
            verdict = "below_approved"

    exact_match: bool | None = None
    move_ratio: Decimal | None = None
    corroboration = "none"
    if public_price_observed is not None:
        observed = Decimal(public_price_observed)
        if public_price_on_file is None:
            # Nothing documented to agree with: the invoice reading is the first
            # observation, which is weaker evidence than a confirmation and is
            # recorded as such.
            corroboration = "first_observation"
        else:
            on_file = Decimal(public_price_on_file)
            exact_match = abs(_q(observed - on_file, _MONEY)) <= GAP_TOLERANCE
            corroboration = "confirms" if exact_match else "contradicts"
            if previous_public_price is not None and Decimal(previous_public_price) > _ZERO:
                move_ratio = _q(on_file / Decimal(previous_public_price), Decimal("0.000001"))

    corroborated = bool(exact_match)

    return {
        "cost_per_sale_unit": cost_per_sale_unit,
        "margin_percent": margin_percent,
        "gap_egp": gap_egp,
        "verdict": verdict,
        "verdict_basis": verdict_basis,
        "corroboration": corroboration,
        "exact_match": exact_match,
        "move_ratio": move_ratio,
        "corroborated": corroborated,
    }


async def _open_version(
    session: AsyncSession, *, packaging_id: uuid.UUID, branch_id: uuid.UUID
) -> CatalogPriceVersion | None:
    return await catalog_price_service.current_price(
        session, packaging_id=packaging_id, branch_id=branch_id
    )


async def _previous_public_price(
    session: AsyncSession, *, version: CatalogPriceVersion
) -> Decimal | None:
    """The value the current public price REPLACED, not a repeated copy of it.

    A price version is a snapshot of every commercial column, so changing only the
    selling price writes a new version that repeats the same public price. Counting
    that repeat as "the previous price" would read as a move of 1.00 and kill
    corroboration for the pack forever, which is not what the guard means. The
    previous price is therefore the nearest earlier version carrying a DIFFERENT
    public price.
    """
    return (
        await session.execute(
            select(CatalogPriceVersion.public_price)
            .where(
                CatalogPriceVersion.packaging_id == version.packaging_id,
                CatalogPriceVersion.branch_id == version.branch_id,
                CatalogPriceVersion.version_no < version.version_no,
                CatalogPriceVersion.public_price.is_not(None),
                CatalogPriceVersion.public_price != version.public_price,
            )
            .order_by(CatalogPriceVersion.version_no.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def assess_receipt(
    session: AsyncSession,
    *,
    actor: User,
    batch: MedicationBatch,
    packaging_id: uuid.UUID,
    pack_factor: Decimal,
    selling_price: Decimal,
    public_price_observed: Decimal | None = None,
    purchase_order_id: uuid.UUID | None = None,
) -> ReceiptPriceCheck:
    """Record what this receipt saw. Writes one row in the CALLER's transaction."""
    version = await _open_version(session, packaging_id=packaging_id, branch_id=batch.branch_id)
    on_file = version.public_price if version is not None else None
    previous = (
        await _previous_public_price(session, version=version)
        if version is not None and on_file is not None
        else None
    )

    result = assess_prices(
        unit_cost=batch.purchase_price,
        pack_factor=pack_factor,
        selling_price=selling_price,
        public_price_on_file=on_file,
        previous_public_price=previous,
        public_price_observed=public_price_observed,
    )

    row = ReceiptPriceCheck(
        branch_id=batch.branch_id,
        medication_id=batch.medication_id,
        packaging_id=packaging_id,
        batch_id=batch.id,
        supplier_id=batch.supplier_id,
        purchase_order_id=purchase_order_id,
        unit_cost=batch.purchase_price,
        pack_factor=pack_factor,
        cost_per_sale_unit=result["cost_per_sale_unit"],
        selling_price=selling_price,
        margin_percent=result["margin_percent"],
        public_price_on_file=on_file,
        public_price_version_id=version.id if version is not None else None,
        previous_public_price=previous,
        move_ratio=result["move_ratio"],
        public_price_observed=public_price_observed,
        gap_egp=result["gap_egp"],
        exact_match=result["exact_match"],
        corroborated=result["corroborated"],
        verdict=result["verdict"],
        verdict_basis=result["verdict_basis"],
        corroboration=result["corroboration"],
        created_by=actor.id,
        updated_by=actor.id,
    )
    session.add(row)
    await session.flush()
    return row


def to_dict(row: ReceiptPriceCheck) -> dict[str, object]:
    """The shape the API and the screen read. Numbers stay strings (money rule)."""
    return {
        "id": str(row.id),
        "batch_id": str(row.batch_id),
        "packaging_id": str(row.packaging_id),
        "medication_id": str(row.medication_id),
        "unit_cost": str(row.unit_cost),
        "pack_factor": str(row.pack_factor),
        "cost_per_sale_unit": str(row.cost_per_sale_unit),
        "selling_price": str(row.selling_price),
        "margin_percent": None if row.margin_percent is None else float(row.margin_percent),
        "public_price_on_file": (
            None if row.public_price_on_file is None else str(row.public_price_on_file)
        ),
        "public_price_observed": (
            None if row.public_price_observed is None else str(row.public_price_observed)
        ),
        "gap_egp": None if row.gap_egp is None else str(row.gap_egp),
        "verdict": row.verdict,
        "verdict_basis": row.verdict_basis,
        "corroboration": row.corroboration,
        "exact_match": row.exact_match,
        "move_ratio": None if row.move_ratio is None else float(row.move_ratio),
        "corroborated": row.corroborated,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


async def describe(session: AsyncSession, check: ReceiptPriceCheck) -> dict[str, object]:
    """One check with the names attached, in the same shape list_checks returns.

    list_checks joins the names in for a whole page; this is the single-row version for
    the receive route, which used to call to_dict() bare. That sent a price_check with
    five keys fewer than the response model declares - trade_name, trade_name_ar,
    batch_number, pack_name_ar, supplier_name - so the route 500'd for every caller that
    received a batch whose price check was raised. Two shapes for one object is the bug;
    the names are always present here, null only when the join genuinely has no row.
    """
    item = to_dict(check)
    row = (
        await session.execute(
            select(
                Medication.trade_name,
                Medication.trade_name_ar,
                MedicationBatch.batch_number,
                MedicationPackaging.name_ar,
                Supplier.name,
            )
            .select_from(ReceiptPriceCheck)
            .join(Medication, Medication.id == ReceiptPriceCheck.medication_id)
            .join(MedicationBatch, MedicationBatch.id == ReceiptPriceCheck.batch_id)
            .join(MedicationPackaging, MedicationPackaging.id == ReceiptPriceCheck.packaging_id)
            .outerjoin(Supplier, Supplier.id == ReceiptPriceCheck.supplier_id)
            .where(ReceiptPriceCheck.id == check.id)
        )
    ).first()
    if row is not None:
        item.update(
            {
                "trade_name": row[0],
                "trade_name_ar": row[1],
                "batch_number": row[2],
                "pack_name_ar": row[3],
                "supplier_name": row[4],
            }
        )
    return item


async def for_batch(session: AsyncSession, batch_id: uuid.UUID) -> ReceiptPriceCheck | None:
    return (
        await session.execute(
            select(ReceiptPriceCheck).where(
                ReceiptPriceCheck.batch_id == batch_id,
                ReceiptPriceCheck.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()


async def list_checks(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    verdict: str | None = None,
    corroboration: str | None = None,
    medication_id: uuid.UUID | None = None,
    since: dt.date | None = None,
    limit: int = 100,
) -> list[dict[str, object]]:
    """The review list: gaps and corroborations, newest first, with names attached."""
    conditions = [
        ReceiptPriceCheck.branch_id == branch_id,
        ReceiptPriceCheck.is_deleted.is_(False),
    ]
    if verdict is not None:
        conditions.append(ReceiptPriceCheck.verdict == verdict)
    if corroboration is not None:
        conditions.append(ReceiptPriceCheck.corroboration == corroboration)
    if medication_id is not None:
        conditions.append(ReceiptPriceCheck.medication_id == medication_id)
    if since is not None:
        conditions.append(func.date(ReceiptPriceCheck.created_at) >= since)

    rows = (
        await session.execute(
            select(
                ReceiptPriceCheck,
                Medication.trade_name,
                Medication.trade_name_ar,
                MedicationBatch.batch_number,
                MedicationPackaging.name_ar,
                Supplier.name,
            )
            .join(Medication, Medication.id == ReceiptPriceCheck.medication_id)
            .join(MedicationBatch, MedicationBatch.id == ReceiptPriceCheck.batch_id)
            .join(MedicationPackaging, MedicationPackaging.id == ReceiptPriceCheck.packaging_id)
            .outerjoin(Supplier, Supplier.id == ReceiptPriceCheck.supplier_id)
            .where(*conditions)
            .order_by(ReceiptPriceCheck.created_at.desc(), ReceiptPriceCheck.id)
            .limit(min(max(limit, 1), 200))
        )
    ).all()

    out: list[dict[str, object]] = []
    for row, trade_name, trade_name_ar, batch_number, pack_name, supplier_name in rows:
        item = to_dict(row)
        item.update(
            {
                "trade_name": trade_name,
                "trade_name_ar": trade_name_ar,
                "batch_number": batch_number,
                "pack_name_ar": pack_name,
                "supplier_name": supplier_name,
            }
        )
        out.append(item)
    return out
