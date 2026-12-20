"""Dashboard counter endpoints (plan item 18) — the server half of the badges.

The badge shows one integer or nothing at all; that rule lives in
``apps/web/src/lib/home-counters.ts`` and this module is the list it points at.
Each route therefore answers with exactly one count and never a list: one
counter is one request against one branch-scoped predicate.

``branch_id`` is required, like every other inventory and sales read in this API.
A count that silently spanned branches would be the two-branch bug with a number
attached — the dashboard would show another branch's expiries and look perfectly
normal while doing it.

Permissions mirror the permission each badge is drawn for (``sales.view``,
``inventory.view``). Both are granted to every role in the matrix today, so in
practice the gate is authentication; it is spelled out anyway, so narrowing the
matrix later cannot silently open a counter that was meant to close with it.

There is deliberately **no** route for "out for delivery": the schema has no
delivery model, so any number would be invented. A counter whose read fails is
hidden by the badge, which is the honest state until deliveries exist as data.
"""

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import success_envelope
from pharmaos_api.models import MedicationBatch, ParkedSale, ShortageItem, User
from pharmaos_api.timeutil import pharmacy_today

router = APIRouter(prefix="/api/v1", tags=["counters"])

_sales_view = Depends(require_permission("sales.view"))
_inventory_view = Depends(require_permission("inventory.view"))

#: The far edge of the "expiring soon" badge. It matches the 90-day warning
#: window the expiry-alerts endpoint already reports, so the badge and the screen
#: it sits on cannot disagree about what "soon" means.
EXPIRING_WINDOW_DAYS = 90


async def _count(session: AsyncSession, stmt: Select[tuple[int]]) -> int:
    """Run a ``count(*)`` statement and hand back a plain int.

    ``count(*)`` comes back as int on this driver, but the badge has no place for
    a Decimal or None, so the conversion is done once here rather than at four
    call sites.
    """
    value = (await session.execute(stmt)).scalar_one()
    return int(value)


class PendingSalesCounterData(BaseModel):
    """Parked sales waiting for a counter to pick them up. A count, not a list: the screen
    shows a badge and fetches the rows when somebody opens it."""

    count: int


class PendingSalesCounterOut(BaseModel):
    success: Literal[True]
    data: PendingSalesCounterData


@router.get("/sales/counters/pending", response_model=PendingSalesCounterOut)
async def pending_sales_counter(
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session),
    _actor: User = Depends(get_current_user),
    __: None = _sales_view,
) -> dict[str, object]:
    """Held carts at this branch — the sales a cashier has parked and not finished.

    ``resumed`` carts are not counted: a resumed cart is on a till being worked,
    and counting it would leave the badge showing a number no one can clear by
    finishing the sale.
    """
    total = await _count(
        session,
        select(func.count())
        .select_from(ParkedSale)
        .where(
            ParkedSale.branch_id == branch_id,
            ParkedSale.status == "parked",
            ParkedSale.is_deleted.is_(False),
        ),
    )
    return success_envelope({"count": total})


class CounterData(BaseModel):
    """One number, and the reason it is a document rather than a bare integer: every counter
    answers the same envelope, so a client reads `count` from one shape for all of them."""

    count: int


class CounterOut(BaseModel):
    success: Literal[True]
    data: CounterData


@router.get("/inventory/counters/low-stock", response_model=CounterOut)
async def low_stock_counter(
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session),
    _actor: User = Depends(get_current_user),
    __: None = _inventory_view,
) -> dict[str, object]:
    """Open shortage rows at this branch — what the shortages screen lists.

    Only ``open`` counts. ``ordered`` has supply on the way and ``received``,
    ``unavailable`` and ``cancelled`` are closed, so the badge answers one
    question: how many stockouts is nobody supplying yet.
    """
    total = await _count(
        session,
        select(func.count())
        .select_from(ShortageItem)
        .where(
            ShortageItem.branch_id == branch_id,
            ShortageItem.status == "open",
            ShortageItem.is_deleted.is_(False),
        ),
    )
    return success_envelope({"count": total})


@router.get("/inventory/counters/expired", response_model=CounterOut)
async def expired_batches_counter(
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session),
    _actor: User = Depends(get_current_user),
    __: None = _inventory_view,
) -> dict[str, object]:
    """Batches past their expiry date that still hold stock.

    THE FACT IS "STOCK I HOLD THAT IS PAST ITS DATE", and neither status answers it (decision,
    19 Dec). ``status='active' AND expiry < today`` is structurally 0 the moment the expiry sweep
    runs, so the tile went blind exactly when the system did its job. ``status='expired'`` alone
    counts rows the sweep already wrote off - units that are not on the shelf - which is a false
    alert on the owner's home screen, and a false alert teaches him to ignore the true one. So the
    predicate is the stock itself: past its date, and still on hand. It is true before the sweep,
    after it, and after a write-off; a row with nothing on hand is not stock.

    The date is the pharmacy's own business date, not the process clock's UTC date: a batch that
    expires today is still sellable until the pharmacy's midnight, and an expired-by-UTC count
    would quarantine stock a day early.
    """
    today = pharmacy_today()
    total = await _count(
        session,
        select(func.count())
        .select_from(MedicationBatch)
        .where(
            MedicationBatch.branch_id == branch_id,
            MedicationBatch.quantity > 0,
            MedicationBatch.expiry_date < today,
            MedicationBatch.is_deleted.is_(False),
        ),
    )
    return success_envelope({"count": total})


@router.get("/inventory/counters/expiring-90", response_model=CounterOut)
async def expiring_soon_counter(
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session),
    _actor: User = Depends(get_current_user),
    __: None = _inventory_view,
) -> dict[str, object]:
    """Active batches holding stock that expire within the 90-day window.

    Today's date is included: a batch expiring today is in the window, and the
    ``expired`` counter starts the day after, so no batch is counted twice.
    """
    today = pharmacy_today()
    horizon = today + dt.timedelta(days=EXPIRING_WINDOW_DAYS)
    total = await _count(
        session,
        select(func.count())
        .select_from(MedicationBatch)
        .where(
            MedicationBatch.branch_id == branch_id,
            MedicationBatch.status == "active",
            MedicationBatch.quantity > 0,
            MedicationBatch.expiry_date >= today,
            MedicationBatch.expiry_date <= horizon,
            MedicationBatch.is_deleted.is_(False),
        ),
    )
    return success_envelope({"count": total})
