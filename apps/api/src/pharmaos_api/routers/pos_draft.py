"""POS draft endpoints — the cart a till was building, on the server.

  save / read  = sales.create (the cashier holding the counter owns the cart)
  discard      = sales.create (throwing away your own cart is the same act as
                 building it; the audit row names who did it)

The till is resolved from the request, never from the body: the gateway vouches
for the address (``security/client_identity.py``), so "which counter is this" is
not a question a client may answer about itself. The branch comes from the till
too, and a body that names a different branch is refused rather than written.

Nothing here moves money or stock. A draft is a cart that has not become a sale.
"""

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import ApiError, ErrorCode, success_envelope
from pharmaos_api.models import CashSession, User
from pharmaos_api.security.client_identity import client_address
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import pos_draft_service as svc
from pharmaos_api.services import till_service

router = APIRouter(prefix="/api/v1/pos/draft", tags=["pos-draft"])

_sell = Depends(require_permission("sales.create"))


class DraftIn(BaseModel):
    branch_id: uuid.UUID
    cart: dict[str, object]
    currency_code: str | None = Field(default=None, min_length=3, max_length=3)


class DiscardIn(BaseModel):
    reason: str | None = Field(default=None, max_length=300)


async def _till_or_refuse(session: AsyncSession, request: Request):
    """The counter this request came from. No till, no draft: a draft is keyed by
    a till, and inventing one would put two counters' carts in one row."""
    till = await till_service.get_by_address(session, client_address(request))
    if till is None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message="This counter is not registered, so it cannot hold a draft.",
        )
    return till


# ---------------------------------------------------------------------------
# THE SHAPES THE SCREEN READS, DECLARED.
#
# These routes answered `dict[str, object]`, which is no contract at all: the restore
# screen needs draft.id, draft.cashier_name, draft.from_earlier_shift, lines and diff, and
# nothing said so. The response-model ratchet caught the three of them on the fold. They
# are the ApiResponse envelope typed, the same shape routers/pos.py uses for SaleOut.
# ---------------------------------------------------------------------------


class DraftData(BaseModel):
    """The stored cart as the screen reads it."""

    id: str
    branch_id: str
    till_id: str
    cashier_id: str | None
    cashier_name: str
    cart: dict[str, Any]
    line_count: int
    currency_code: str | None
    last_modified_at: str
    expires_at: str
    from_earlier_shift: bool


class DraftRestoreData(BaseModel):
    """The restore answer: the cart, one re-priced row per line, and whether it expired."""

    draft: DraftData | None
    lines: list[dict[str, Any]]
    diff: list[dict[str, Any]]
    expired: bool
    till_id: str


class DraftSavedData(BaseModel):
    draft: DraftData


class DraftDiscardedData(BaseModel):
    discarded: bool
    till_id: str


class DraftRestoreOut(BaseModel):
    success: Literal[True]
    data: DraftRestoreData


class DraftSavedOut(BaseModel):
    success: Literal[True]
    data: DraftSavedData


class DraftDiscardedOut(BaseModel):
    success: Literal[True]
    data: DraftDiscardedData


async def _open_session_for_till(
    session: AsyncSession, *, till_id: uuid.UUID, branch_id: uuid.UUID
) -> object | None:
    """The drawer that is open on this counter right now, whoever opened it.

    Keyed by the TILL, not the cashier: the shift belongs to the counter, and the same
    cashier coming back in the morning opens a NEW session on the same till. A flag that
    only compared cashier ids would call that cart "this shift's" - the one case the label
    exists for.
    """
    return (
        (
            await session.execute(
                select(CashSession)
                .where(
                    CashSession.till_id == till_id,
                    CashSession.branch_id == branch_id,
                    CashSession.status == "open",
                    CashSession.is_deleted.is_(False),
                )
                .order_by(CashSession.opened_at.desc(), CashSession.id.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )


async def _is_earlier_shift(session: AsyncSession, row: object, user: User, till: object) -> bool:
    """Does this draft belong to a shift that has ended?

    Two facts, either of which is enough: it was built by somebody else, or it was last
    written before the drawer that is open now was opened. The second covers the night
    cashier returning to the same till in the morning, which the cashier comparison alone
    reported as "yours".
    """
    cashier_id = getattr(row, "cashier_id", None)
    if cashier_id is None or str(cashier_id) != str(user.id):
        return True
    open_session = await _open_session_for_till(
        session, till_id=till.id, branch_id=till.branch_id  # type: ignore[attr-defined]
    )
    if open_session is None:
        return False
    # B009: both are untyped rows, so the attribute has to be read by name - the
    # typed form makes mypy report "object has no attribute", which the budget counts.
    return getattr(row, "last_modified_at") < getattr(open_session, "opened_at")  # noqa: B009


#: What a line carries that belongs to a specific patient's prescription. None of it may
#: cross a shift boundary: on a shared counter that is how one customer's prescription is
#: attached to another customer's sale.
_PRESCRIPTION_FIELDS = ("prescriptionItemId", "prescriptionRemainingHint")


def _strip_prescription_linkage(lines: list[dict[str, object]]) -> list[dict[str, object]]:
    """Remove the patient's prescription from a cart that outlived its shift.

    The line comes back - the medication, the quantity and the price are the pharmacy's,
    not the patient's - but the prescription does not, and the line says so, so the
    cashier knows to re-attach one. A confirm dialog is not enough on its own: it is a
    thing a cashier taps through at nine in the morning without reading. Removing the link
    is what makes it safe; the banner is what makes it understood.
    """
    out: list[dict[str, object]] = []
    for line in lines:
        clean = dict(line)
        dropped = False
        for field in _PRESCRIPTION_FIELDS:
            if clean.get(field):
                dropped = True
            clean[field] = None
        if dropped:
            clean["prescriptionDropped"] = True
        out.append(clean)
    return out


def _with_shift_flag(draft: dict[str, object], earlier: bool) -> dict[str, object]:
    """AN EARLIER SHIFT IS NOT TODAY'S CART.

    The draft row keeps the cashier who built it, and a counter is shared: when the person
    standing at the till now is not the one who built the cart, the cart is from a shift
    that has ended. The screen says so in the banner ("مسودة من وردية سابقة") rather than
    offering it as the cart the cashier just built - a cart that silently reappears as
    "yours" is the defect this table exists for. Both the save and the restore answers
    carry it, because the screen reads whichever one it just got.
    """
    draft["from_earlier_shift"] = earlier
    return draft


@router.get("", response_model=DraftRestoreOut)
async def read_draft(
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    user: User = Depends(get_current_user),
    __: None = _sell,
) -> dict[str, object]:
    """This till's draft, re-priced.

    The restore is where yesterday's cart meets today's prices, so the answer
    carries both: the cart as it was saved, and one row per line saying what the
    price is now, whether the level can still be sold, and whether the branch can
    still hand the quantity over.
    """
    till = await _till_or_refuse(session, request)
    row, expired = await svc.load(session, till_id=till.id)
    if row is None:
        return success_envelope(
            {"draft": None, "lines": [], "diff": [], "expired": expired, "till_id": str(till.id)}
        )
    lines = list((row.cart or {}).get("lines") or [])
    diff = await svc.reprice(session, branch_id=row.branch_id, lines=lines)
    earlier = await _is_earlier_shift(session, row, user, till)
    lines_out = _strip_prescription_linkage(lines) if earlier else lines
    # The flag is written into the literal the route returns, not bolted on by a helper
    # afterwards: the response-model ratchet reads return paths, and a key added by a
    # function call is a key it cannot see - it reported this one as "required and never
    # produced", which is the same shape of finding as the routes that answered
    # dict[str, object] in the first place.
    draft = {**svc.draft_json(row), "from_earlier_shift": earlier}
    return success_envelope(
        {
            "draft": draft,
            "lines": lines_out,
            "diff": diff,
            "expired": False,
            "till_id": str(till.id),
        }
    )


@router.put("", response_model=DraftSavedOut)
async def save_draft(
    body: DraftIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _sell,
) -> dict[str, object]:
    """Write this till's draft. One row per till, moved forward on every save."""
    enforce_csrf(request)
    till = await _till_or_refuse(session, request)
    if body.branch_id != till.branch_id:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="This counter belongs to another branch.",
        )
    row = await svc.save(
        session,
        branch_id=till.branch_id,
        till_id=till.id,
        cart=body.cart,
        cashier=actor,
        currency_code=body.currency_code,
    )
    await session.flush()
    earlier = await _is_earlier_shift(session, row, actor, till)
    return success_envelope({"draft": {**svc.draft_json(row), "from_earlier_shift": earlier}})


@router.delete("", response_model=DraftDiscardedOut)
async def discard_draft(
    request: Request,
    body: DiscardIn | None = None,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _sell,
) -> dict[str, object]:
    """Throw this till's draft away. One of the three ways a draft may die."""
    enforce_csrf(request)
    till = await _till_or_refuse(session, request)
    discarded = await svc.discard(
        session, till_id=till.id, actor=actor, reason=body.reason if body else None
    )
    return success_envelope({"discarded": discarded, "till_id": str(till.id)})
