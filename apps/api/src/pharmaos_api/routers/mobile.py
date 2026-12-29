"""Mobile read surface (R1) — plan Rev 5.9 §6.2. ELEVEN read-only routes.

Every route declares `mobile_access` (Bearer only, no cookie) and the domain
permission of the data it returns. No route here writes anything.
"""

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import (
    get_current_user,
    require_mobile_access,
    require_permission,
)
from pharmaos_api.errors import ApiError, ErrorCode, success_envelope
from pharmaos_api.models import User
from pharmaos_api.services import mobile_limits, mobile_read


class MobileRouter(APIRouter):
    """Every route registered here declares `mobile_access` (plan §5.1).

    The declaration lives on the ROUTE, not in a dependency: the app-level
    branch guard resolves identity before route dependencies run, so a
    dependency-based declaration would be shadowed by it.
    """

    def add_api_route(self, *args: Any, **kwargs: Any) -> None:
        # §5.7: 60 requests/min per session on every read route, barcode included.
        # Applied here rather than per route so a new route cannot be added
        # without it.
        deps = list(kwargs.get("dependencies") or [])
        deps.append(Depends(_rate_limit))
        kwargs["dependencies"] = deps
        super().add_api_route(*args, **kwargs)
        # The route object is the only place the parser can read this before the
        # app-level guard resolves identity.
        self.routes[-1].auth_mode = "mobile_access"  # type: ignore[attr-defined]


def _rate_limit(request: Request) -> None:
    """Per-session window. The Bearer token is hashed, never kept as a key."""
    token = request.headers.get("authorization", "")
    mobile_limits.enforce("read_session", mobile_limits.bucket("session", token))


class MobileCardData(BaseModel):
    """One dashboard card: a value, and the `unit` that says what it counts or what currency it
    is in. `value` is an int for a count and a str for the inventory valuation.

    THE UNION IS A COMPROMISE, and its cost is worth writing down rather than filing as a TODO.
    A string carrying a formatted valuation is a display decision made inside the API: the honest
    end state is a number in `value` and `unit` saying what it means, with the formatting done by
    the client. That is a service shape change and a client change, and it is the right shape for
    a product with two surfaces reading it. Until then the client reads `unit` to know how to
    render the value, which it has to do whatever the type says."""

    key: str
    title_key: str
    value: int | str
    unit: str


class MobileDashboardData(BaseModel):
    cards: list[MobileCardData]
    generated_at: str


class MobileOverviewData(BaseModel):
    alerts_open: int
    expiring_soon: int
    low_stock: int
    shortages_open: int


class MobileAlertData(BaseModel):
    """One alert. `params_redacted` is the alert's parameters with money keys dropped for a
    caller who may not see them - redacted rather than absent, so the shape is the same."""

    id: str
    rule_key: str
    severity: str
    entity_type: str | None
    first_seen: str | None
    last_seen: str | None
    message_key: str
    status: str
    params_redacted: dict[str, object]


class MobileAlertsData(BaseModel):
    items: list[MobileAlertData]
    has_more: bool


class MobileAlertsSummaryData(BaseModel):
    by_severity: dict[str, int]
    by_status: dict[str, int]


class MobileExpiryItemData(BaseModel):
    batch_id: str
    medication_name: str
    expiry_date: str
    days_left: int
    quantity: str
    bucket: str


class MobileExpiryData(BaseModel):
    items: list[MobileExpiryItemData]
    has_more: bool


class MobileInventoryItemData(BaseModel):
    """One stocked product on the phone.

    `valuation` is null for a caller who may not see money, and always present - it used to be
    added only for such a caller, which made the key appear for some readers and not others.
    """

    medication_id: str
    name: str
    on_hand: str
    reorder_point: str | None
    is_low_stock: bool
    status: str
    valuation: str | None


class MobileInventoryData(BaseModel):
    items: list[MobileInventoryItemData]
    has_more: bool


class MobileShortageItemData(BaseModel):
    shortage_id: str
    medication_name: str
    severity: str
    created_at: str | None
    substitutes_count: int


class MobileShortagesData(BaseModel):
    items: list[MobileShortageItemData]
    has_more: bool


class MobileSubstituteItemData(BaseModel):
    medication_id: str
    name: str
    stock: str
    price: str | None


class MobileSubstitutesData(BaseModel):
    """The substitutes for one shortage, unpaged.

    There is no `has_more` here and there was never one to send: the route takes no
    limit or skip, and the service answers the whole list. The model declared a paging
    field the handler does not produce, so the route 500'd for every caller.
    """

    items: list[MobileSubstituteItemData]


class MobileNotificationData(BaseModel):
    id: str
    title_key: str
    body_key: str
    priority: str
    created_at: str | None
    read_at: str | None
    params_redacted: dict[str, object]


class MobileNotificationsData(BaseModel):
    items: list[MobileNotificationData]
    has_more: bool


class MobileUnreadCountData(BaseModel):
    count: int


class MobilePackagingData(BaseModel):
    """One pack level. `selling_price` is null for a caller who may not see prices and is
    always present, so the phone renders a dash instead of branching on the key."""

    level: int
    name_ar: str | None
    selling_price: str | None


class MobileIdentityData(BaseModel):
    medication_id: str
    trade_name: str
    trade_name_ar: str | None


class MobileNamesData(BaseModel):
    trade_name: str
    trade_name_ar: str | None


class MobileBarcodeLookupData(BaseModel):
    """What a scanned barcode resolved to, with the stock facts a pharmacist asks next.

    `nearest_expiry` is null when nothing of this product is in stock, and `is_low_stock` is
    false rather than null in that case - "no stock" already answers it.
    """

    identity: MobileIdentityData
    names: MobileNamesData
    packaging: list[MobilePackagingData]
    selling_price: str | None
    requires_prescription: bool
    controlled_substance: bool
    shelf_location: str | None
    sellable_stock: str
    nearest_expiry: str | None
    expiring_batches_count: int
    is_low_stock: bool
    expired_line: bool


class MobileDashboardOut(BaseModel):
    success: Literal[True]
    data: MobileDashboardData


class MobileOverviewOut(BaseModel):
    success: Literal[True]
    data: MobileOverviewData


class MobileAlertsOut(BaseModel):
    success: Literal[True]
    data: MobileAlertsData


class MobileAlertsSummaryOut(BaseModel):
    success: Literal[True]
    data: MobileAlertsSummaryData


class MobileExpiryOut(BaseModel):
    success: Literal[True]
    data: MobileExpiryData


class MobileInventoryOut(BaseModel):
    success: Literal[True]
    data: MobileInventoryData


class MobileShortagesOut(BaseModel):
    success: Literal[True]
    data: MobileShortagesData


class MobileSubstitutesOut(BaseModel):
    success: Literal[True]
    data: MobileSubstitutesData


class MobileNotificationsOut(BaseModel):
    success: Literal[True]
    data: MobileNotificationsData


class MobileUnreadCountOut(BaseModel):
    success: Literal[True]
    data: MobileUnreadCountData


class MobileBarcodeLookupOut(BaseModel):
    success: Literal[True]
    data: MobileBarcodeLookupData


router = MobileRouter(prefix="/api/v1/mobile", tags=["mobile"])

_ACCESS = Depends(require_mobile_access())


def no_store(response: Response) -> None:
    """Set `Cache-Control: no-store` without owning the response body.

    A handler that returns a Response bypasses response-model serialization, so a model on
    such a route documents a shape nothing enforces. Injecting the response and setting the
    header on it keeps the header and lets the model do its job.
    """
    response.headers["Cache-Control"] = "no-store"


async def _branch(session: AsyncSession, user: User, branch_id: uuid.UUID | None) -> uuid.UUID:
    return await mobile_read.resolve_branch(session, user, branch_id)


@router.get(
    "/dashboard", dependencies=[_ACCESS, Depends(no_store)], response_model=MobileDashboardOut
)
async def dashboard(
    request: Request,
    branch_id: uuid.UUID | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    b = await _branch(session, user, branch_id)
    return success_envelope(await mobile_read.dashboard(session, user, b))


@router.get(
    "/overview", dependencies=[_ACCESS, Depends(no_store)], response_model=MobileOverviewOut
)
async def overview(
    request: Request,
    branch_id: uuid.UUID | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    b = await _branch(session, user, branch_id)
    return success_envelope(await mobile_read.overview(session, b))


@router.get(
    "/alerts",
    dependencies=[_ACCESS, Depends(require_permission("alerts.view")), Depends(no_store)],
    response_model=MobileAlertsOut,
)
async def alerts(
    request: Request,
    branch_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    limit: int | None = Query(default=None),
    skip: int | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    lim, sk = mobile_read.paging(limit, skip)
    b = await _branch(session, user, branch_id)
    return success_envelope(
        await mobile_read.alerts(
            session, user, b, status=status, severity=severity, limit=lim, skip=sk
        )
    )


@router.get(
    "/alerts/summary",
    dependencies=[_ACCESS, Depends(require_permission("alerts.view")), Depends(no_store)],
    response_model=MobileAlertsSummaryOut,
)
async def alerts_summary(
    request: Request,
    branch_id: uuid.UUID | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    b = await _branch(session, user, branch_id)
    return success_envelope(await mobile_read.alerts_summary(session, b))


@router.get(
    "/expiry",
    dependencies=[_ACCESS, Depends(require_permission("inventory.view")), Depends(no_store)],
    response_model=MobileExpiryOut,
)
async def expiry(
    request: Request,
    branch_id: uuid.UUID | None = Query(default=None),
    bucket: str | None = Query(default=None),
    days: int | None = Query(default=None),
    limit: int | None = Query(default=None),
    skip: int | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    lim, sk = mobile_read.paging(limit, skip, skip_max=mobile_read.SKIP_MAX_EXPIRY)
    b = await _branch(session, user, branch_id)
    return success_envelope(
        await mobile_read.expiry(session, b, bucket=bucket, days=days, limit=lim, skip=sk)
    )


@router.get(
    "/inventory",
    dependencies=[_ACCESS, Depends(require_permission("inventory.view")), Depends(no_store)],
    response_model=MobileInventoryOut,
)
async def inventory(
    request: Request,
    branch_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int | None = Query(default=None),
    skip: int | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    lim, sk = mobile_read.paging(limit, skip)
    b = await _branch(session, user, branch_id)
    return success_envelope(
        await mobile_read.inventory(session, user, b, status=status, q=q, limit=lim, skip=sk)
    )


@router.get(
    "/shortages",
    dependencies=[_ACCESS, Depends(require_permission("inventory.view")), Depends(no_store)],
    response_model=MobileShortagesOut,
)
async def shortages(
    request: Request,
    branch_id: uuid.UUID | None = Query(default=None),
    severity: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int | None = Query(default=None),
    skip: int | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    lim, sk = mobile_read.paging(limit, skip)
    b = await _branch(session, user, branch_id)
    return success_envelope(
        await mobile_read.shortages(session, b, severity=severity, q=q, limit=lim, skip=sk)
    )


@router.get(
    "/shortages/{shortage_id}/substitutes",
    dependencies=[_ACCESS, Depends(require_permission("inventory.view")), Depends(no_store)],
    response_model=MobileSubstitutesOut,
)
async def substitutes(
    request: Request,
    shortage_id: uuid.UUID,
    branch_id: uuid.UUID | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    b = await _branch(session, user, branch_id)
    return success_envelope(await mobile_read.substitutes(session, b, shortage_id))


@router.get(
    "/notifications",
    dependencies=[_ACCESS, Depends(require_permission("notifications.view")), Depends(no_store)],
    response_model=MobileNotificationsOut,
)
async def notifications(
    request: Request,
    branch_id: uuid.UUID | None = Query(default=None),
    limit: int | None = Query(default=None),
    skip: int | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    lim, sk = mobile_read.paging(limit, skip)
    b = await _branch(session, user, branch_id)
    return success_envelope(await mobile_read.notifications(session, user, b, limit=lim, skip=sk))


@router.get(
    "/notifications/unread-count",
    dependencies=[_ACCESS, Depends(require_permission("notifications.view")), Depends(no_store)],
    response_model=MobileUnreadCountOut,
)
async def unread_count(
    request: Request,
    branch_id: uuid.UUID | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    b = await _branch(session, user, branch_id)
    return success_envelope(await mobile_read.unread_count(session, user, b))


@router.post(
    "/barcode/lookup",
    dependencies=[_ACCESS, Depends(require_permission("inventory.view")), Depends(no_store)],
    response_model=MobileBarcodeLookupOut,
)
async def barcode_lookup(
    request: Request,
    payload: dict[str, Any] = Body(...),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    extra = set(payload) - {"barcode", "branch_id"}
    if extra:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422)
    code = payload.get("barcode")
    if not isinstance(code, str) or not code.strip() or len(code) > 128:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422)
    raw_branch = payload.get("branch_id")
    branch_id = None
    if raw_branch is not None:
        try:
            branch_id = uuid.UUID(str(raw_branch))
        except ValueError:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422) from None
    b = await _branch(session, user, branch_id)
    return success_envelope(await mobile_read.barcode_lookup(session, user, b, code.strip()))
