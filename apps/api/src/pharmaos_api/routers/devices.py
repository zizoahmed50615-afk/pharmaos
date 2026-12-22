"""Desktop device administration (plan §5.2): pairing, approval, listing, revoke.

Every route needs a desktop session, `settings.edit` and CSRF on mutations — a
device becomes trusted only through a human decision made here.
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import ApiError, ErrorCode, success_envelope
from pharmaos_api.models import User
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import mobile_pairing

router = APIRouter(prefix="/api/v1/devices", tags=["devices"])

_EDIT = Depends(require_permission("settings.edit"))


def no_store(response: Response) -> None:
    """Set `Cache-Control: no-store` without owning the response body.

    This used to be a wrapper that built a `JSONResponse` and returned it, which meant the
    handler returned a Response - and FastAPI does not run response-model serialization on a
    handler that returns one. The model documented the shape and nothing enforced it, on the
    pairing payloads of all places. Injecting the response and setting the header on it keeps
    the header and lets the model do its job.
    """
    response.headers["Cache-Control"] = "no-store"


class PairingStartedData(BaseModel):
    """The six digits a manager types, and the QR payload for the phone to scan.

    `qr` is the connection context the pairing helper builds (`pairing_qr_context` plus the
    code) and it is declared as an open mapping: it is a blob for a phone to parse, not a
    document this contract can describe field by field. `qr_ready` exists so the desktop can
    say why there is no QR instead of drawing a broken one.
    """

    pair_code: str
    expires_at: str
    qr: dict[str, object] | None
    qr_ready: bool


class PendingPairingData(BaseModel):
    """A phone waiting for approval. `verification_code` is what both screens show so a
    person can compare them; it is derived, not stored, and never the secret itself."""

    pairing_id: str
    key_thumbprint: str
    platform: str | None
    model: str | None
    created_at: str
    expires_at: str
    verification_code: str


class PendingPairingListData(BaseModel):
    items: list[PendingPairingData]


class PairingDecisionData(BaseModel):
    pairing_id: str
    state: str


class ReapprovalStartedData(BaseModel):
    """The code the manager reads out after a backup restore, and when it stops working."""

    device_id: str
    code: str
    expires_at: str


class DeviceData(BaseModel):
    """One paired phone. `state` is the vocabulary the pairing service owns
    (`pending`, `approved`, `revoked`, `pending_reapproval`), so it stays a string rather
    than a Literal that would go stale the day a state is added."""

    device_id: str
    label: str | None
    platform: str | None
    model: str | None
    key_thumbprint: str
    state: str
    approved_at: str | None
    approved_by: str | None
    last_seen_at: str | None
    revoked_at: str | None


class DeviceListData(BaseModel):
    items: list[DeviceData]


class DevicesRevokedData(BaseModel):
    """How many device sessions this call ended. Zero is a 404 on the single-device route
    and a real answer on revoke-all, where "nothing was paired" is the truth."""

    revoked: int


class PairingStartedOut(BaseModel):
    success: Literal[True]
    data: PairingStartedData


class PendingPairingListOut(BaseModel):
    success: Literal[True]
    data: PendingPairingListData


class PairingDecisionOut(BaseModel):
    success: Literal[True]
    data: PairingDecisionData


class ReapprovalStartedOut(BaseModel):
    success: Literal[True]
    data: ReapprovalStartedData


class DeviceListOut(BaseModel):
    success: Literal[True]
    data: DeviceListData


class DevicesRevokedOut(BaseModel):
    success: Literal[True]
    data: DevicesRevokedData


@router.post("/pairing/start", dependencies=[_EDIT], response_model=PairingStartedOut)
async def pairing_start(
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    enforce_csrf(request)
    return success_envelope(await mobile_pairing.start_pairing(session, user.id))


@router.get("/pairing/pending", dependencies=[_EDIT], response_model=PendingPairingListOut)
async def pairing_pending(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    return success_envelope({"items": await mobile_pairing.pending_requests(session)})


@router.post(
    "/pairing/{pairing_id}/approve", dependencies=[_EDIT], response_model=PairingDecisionOut
)
async def pairing_approve(
    pairing_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    enforce_csrf(request)
    return success_envelope(
        await mobile_pairing.decide(session, pairing_id=pairing_id, actor_id=user.id, approve=True)
    )


@router.post(
    "/pairing/{pairing_id}/reject", dependencies=[_EDIT], response_model=PairingDecisionOut
)
async def pairing_reject(
    pairing_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    enforce_csrf(request)
    return success_envelope(
        await mobile_pairing.decide(session, pairing_id=pairing_id, actor_id=user.id, approve=False)
    )


@router.post(
    "/{device_id}/reapprove/start", dependencies=[_EDIT], response_model=ReapprovalStartedOut
)
async def reapprove_start(
    device_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    """Mint the six digits the manager reads out after a backup restore (§5.4)."""
    enforce_csrf(request)
    return success_envelope(
        await mobile_pairing.start_reapproval(session, device_id=device_id, actor_id=user.id)
    )


@router.get("", dependencies=[_EDIT], response_model=DeviceListOut)
async def list_devices(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    return success_envelope({"items": await mobile_pairing.list_devices(session)})


@router.post("/{device_id}/revoke", dependencies=[_EDIT], response_model=DevicesRevokedOut)
async def revoke_device(
    device_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    enforce_csrf(request)
    count = await mobile_pairing.revoke_device(session, device_id=device_id, actor_id=user.id)
    if count == 0:
        raise ApiError(ErrorCode.NOT_FOUND, 404)
    return success_envelope({"revoked": count})


@router.post("/revoke-all", dependencies=[_EDIT], response_model=DevicesRevokedOut)
async def revoke_all(
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    enforce_csrf(request)
    count = await mobile_pairing.revoke_device(
        session, device_id=user.id, actor_id=user.id, all_devices=True
    )
    return success_envelope({"revoked": count})
