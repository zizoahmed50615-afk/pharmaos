"""Shortage list endpoints (النواقص).

Permissions: view/list/export/substitutes = inventory.view; all mutations
(create/patch/ask-again/bulk/sync) = inventory.edit (sync writes data — the
owner explicitly moved it OUT of GET); create-po = purchases.create (it
creates a real PO). Mutations enforce CSRF; every mutation is audited.
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import (
    get_current_user,
    require_any_permission,
    require_permission,
    user_has_permission,
)
from pharmaos_api.errors import success_envelope
from pharmaos_api.models import User
from pharmaos_api.responses import CsvResponse
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import shortage_service as svc

router = APIRouter(prefix="/api/v1/shortages", tags=["shortages"])

_view = Depends(require_permission("inventory.view"))
_edit = Depends(require_permission("inventory.edit"))
_po = Depends(require_permission("purchases.create"))
# POS "customer asked": a cashier (sales.create) may record a market request —
# staff with inventory.edit may create anything.
_create = Depends(require_any_permission("inventory.edit", "sales.create"))
# Adding the requested name to the CATALOGUE is a catalogue write, not a shortage write: it needs
# inventory.add, which a cashier does not hold. The screen hides the action for them and says why
# rather than offering a button that answers 403.
_catalog_add = Depends(require_permission("inventory.add"))


class CreateShortageIn(BaseModel):
    branch_id: uuid.UUID
    kind: str = Field(pattern="^(pharmacy|market)$")
    source: str = Field(pattern="^(manual|customer_request)$")
    medication_id: uuid.UUID | None = None
    # A LINK THAT DISAGREES WITH WHAT THE CUSTOMER SAID IS A HUMAN DECISION, NOT A REFUSAL. When the
    # chosen item's names do not match name_text, the route answers 422 with the score and the
    # names;
    # the pharmacist can then say so, and the override is recorded with the actor and the score.
    override_name_mismatch: bool = False
    name_text: str | None = Field(default=None, max_length=255)
    qty_needed: str = Field(default="1", pattern=r"^\d+(\.\d{1,3})?$")
    customer_name: str | None = Field(default=None, max_length=255)
    customer_phone: str | None = Field(default=None, max_length=30)
    notes: str | None = Field(default=None, max_length=300)


class PatchShortageIn(BaseModel):
    status: str | None = Field(
        default=None, pattern="^(open|ordered|received|unavailable|cancelled)$"
    )
    # A shortage written from a free-text name has no catalogue item, and until this field existed
    # there was no way to give it one: the row could never be counted, ordered or matched to
    # substitutes. Linking is one-way on purpose - a row that is already linked keeps its item, so a
    # second PATCH cannot silently re-point a shortage at a different medicine.
    medication_id: uuid.UUID | None = None
    supplier_id: uuid.UUID | None = None
    qty_needed: str | None = Field(default=None, pattern=r"^\d+(\.\d{1,3})?$")
    customer_name: str | None = Field(default=None, max_length=255)
    customer_phone: str | None = Field(default=None, max_length=30)
    notes: str | None = Field(default=None, max_length=300)
    # THE OVERRIDE BELONGS HERE, NOT ONLY ON CREATE. A PATCH cannot change name_text, but it is the
    # only route that can set medication_id on a row that already exists - so the link that
    # disagrees
    # with the customer's words happens HERE, not at creation, and this is where the pharmacist
    # reads
    # the score and says "link it anyway". Without this field the handler read an attribute that did
    # not exist, and every PATCH - status change, link, cancel - answered 500.
    override_name_mismatch: bool = False


class BulkIn(BaseModel):
    ids: list[uuid.UUID]
    action: str = Field(pattern="^(mark_ordered|mark_unavailable|cancel|mark_received)$")
    supplier_id: uuid.UUID | None = None


class CreatePoIn(BaseModel):
    branch_id: uuid.UUID
    ids: list[uuid.UUID]
    supplier_id: uuid.UUID
    notes: str | None = Field(default=None, max_length=300)


class ShortageRowData(BaseModel):
    """One shortage: something the branch needed and did not have.

    `customer_name` and `customer_phone` are null for a caller the route redacts PII for, and
    `medication_id` is null when the row was written from a free-text name the catalogue does not
    have - which is the normal case for "the customer asked for something we do not stock".
    Every timestamp is null until that thing happened.
    """

    id: str
    branch_id: str
    kind: str
    source: str
    medication_id: str | None
    # The catalogue item's name, so a row typed from a customer's words can say which product it was
    # linked to. `name_text` is what was said; this is what it became.
    medication_name: str | None = None
    name_text: str
    qty_needed: str
    status: str
    supplier_id: str | None
    purchase_order_id: str | None
    customer_name: str | None
    customer_phone: str | None
    ask_count: int
    # WHO TOOK THE CALL, AND WHEN. A shortage nobody can attribute is one two staff cannot
    # reconcile: the row is a record of a request a person made to a person.
    created_at: str | None = None
    #: WHO TOOK THE CALL. The handler has always produced it; the model dropped it, so the row
    #: said who created it only by name, and a name is not a user id.
    created_by: str | None = None
    created_by_name: str | None = None
    last_asked_at: str | None
    ordered_at: str | None
    received_at: str | None
    last_checked_at: str | None
    suppress_auto_resync: bool
    notes: str | None


class ShortageListData(BaseModel):
    items: list[ShortageRowData]
    total: int


class ShortageBulkData(BaseModel):
    updated: int


class ShortagePoData(BaseModel):
    """The purchase order a set of shortages became: its id, its number and how many lines."""

    po_id: str
    po_number: str
    items: int


class ShortageSyncData(BaseModel):
    rows_affected: int


class ShortageSubstituteData(BaseModel):
    """A candidate in stock for a shortage, with the match and the warning key the screen
    translates. `reason_key` says why it is offered, not that it is equivalent - nothing here
    is auto-inserted into a sale."""

    medication_id: str
    name: str
    scientific_name: str | None
    on_hand: str
    strength: str | None
    dosage_form: str | None
    match: str
    reason_key: str


class ShortageSubstitutesData(BaseModel):
    warning_key: str
    items: list[ShortageSubstituteData]


class ShortageListOut(BaseModel):
    success: Literal[True]
    data: ShortageListData


class ShortageRowOut(BaseModel):
    success: Literal[True]
    data: ShortageRowData


class ShortageBulkOut(BaseModel):
    success: Literal[True]
    data: ShortageBulkData


class ShortagePoOut(BaseModel):
    success: Literal[True]
    data: ShortagePoData


class ShortageSyncOut(BaseModel):
    success: Literal[True]
    data: ShortageSyncData


class ShortageCreateItemData(BaseModel):
    row: ShortageRowData
    created: bool
    linked_existing: bool
    medication_id: str
    medication_name: str
    # Set when this request was folded into a shortage the branch already had for the same medicine:
    # the id of the row that was absorbed. The returned `row` is the survivor.
    merged_shortage_id: str | None = None


class ShortageCreateItemOut(BaseModel):
    success: Literal[True]
    data: ShortageCreateItemData


class ShortageSubstitutesOut(BaseModel):
    success: Literal[True]
    data: ShortageSubstitutesData


@router.get("", response_model=ShortageListOut)
async def list_shortages(
    branch_id: uuid.UUID = Query(),
    kind: str | None = Query(default=None),
    status: str | None = Query(default=None),
    search: str | None = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> dict[str, object]:
    # PII redaction (review #5): customer name/phone are for inventory.edit
    # staff — a cashier records requests from the POS but never browses the
    # collected phone numbers.
    redact = not await user_has_permission(session, actor, "inventory.edit")
    rows, total = await svc.list_shortages(
        session,
        branch_id=branch_id,
        kind=kind,
        status=status,
        search=search,
        skip=skip,
        limit=limit,
        redact_pii=redact,
    )
    return success_envelope({"items": rows, "total": total})


@router.post("", response_model=ShortageRowOut)
async def create_shortage(
    body: CreateShortageIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _create,
) -> dict[str, object]:
    enforce_csrf(request)
    from decimal import Decimal

    return success_envelope(
        await svc.create_shortage(
            session,
            actor=actor,
            branch_id=body.branch_id,
            kind=body.kind,
            source=body.source,
            medication_id=body.medication_id,
            name_text=body.name_text,
            qty_needed=Decimal(body.qty_needed),
            customer_name=body.customer_name,
            customer_phone=body.customer_phone,
            notes=body.notes,
        )
    )


@router.patch("/{shortage_id}", response_model=ShortageRowOut)
async def patch_shortage(
    shortage_id: uuid.UUID,
    body: PatchShortageIn,
    request: Request,
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    enforce_csrf(request)
    from decimal import Decimal

    # ABSENT IS NOT NULL. `medication_id: UUID | None = None` cannot tell "the caller did not send
    # this
    # field" from "the caller sent null", so a PATCH that omits it would read as an unlink and a
    # PATCH
    # that means to unlink would read as an omission. Same defect the tax profile and the settings
    # PUT
    # were fixed for; the route now reads the field set before the service sees anything.
    sent = body.model_dump(exclude_unset=True)
    return success_envelope(
        await svc.patch_shortage(
            session,
            actor=actor,
            branch_id=branch_id,
            shortage_id=shortage_id,
            status=body.status,
            medication_id=body.medication_id,
            medication_sent="medication_id" in sent,
            override_name_mismatch=body.override_name_mismatch,
            supplier_id=body.supplier_id,
            qty_needed=Decimal(body.qty_needed) if body.qty_needed else None,
            customer_name=body.customer_name,
            customer_phone=body.customer_phone,
            notes=body.notes,
        )
    )


@router.post("/{shortage_id}/create-item", response_model=ShortageCreateItemOut)
async def create_item(
    shortage_id: uuid.UUID,
    request: Request,
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _catalog_add,
) -> dict[str, object]:
    """The name the customer said goes into the catalogue and the row is linked to it, in one act.

    The alternative - send the pharmacist to the inventory screen and ask them to come back - is the
    shortages screen saying the row is somebody else's job. It is not: the row is the only place
    that
    holds the customer's own words.
    """
    enforce_csrf(request)
    return success_envelope(
        await svc.create_catalogue_item_for_shortage(
            session, actor=actor, branch_id=branch_id, shortage_id=shortage_id
        )
    )


@router.post("/{shortage_id}/ask-again", response_model=ShortageRowOut)
async def ask_again(
    shortage_id: uuid.UUID,
    request: Request,
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    enforce_csrf(request)
    return success_envelope(
        await svc.ask_again(session, actor=actor, branch_id=branch_id, shortage_id=shortage_id)
    )


@router.post("/bulk", response_model=ShortageBulkOut)
async def bulk(
    body: BulkIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    """Bulk status transitions (mark_ordered needs a supplier in the payload)."""
    enforce_csrf(request)
    return success_envelope(
        await svc.bulk_transition(
            session, actor=actor, ids=body.ids, action=body.action, supplier_id=body.supplier_id
        )
    )


@router.post("/create-po", response_model=ShortagePoOut)
async def create_po(
    body: CreatePoIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _po,
) -> dict[str, object]:
    enforce_csrf(request)
    return success_envelope(
        await svc.create_purchase_order_from_shortages(
            session,
            actor=actor,
            branch_id=body.branch_id,
            shortage_ids=body.ids,
            supplier_id=body.supplier_id,
            notes=body.notes,
        )
    )


@router.post("/sync", response_model=ShortageSyncOut)
async def sync_auto(
    request: Request,
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    """Idempotent auto-feed of pharmacy shortages from the current low/out
    state. inventory.edit on purpose — this WRITES data (owner point 2)."""
    enforce_csrf(request)
    return success_envelope(await svc.sync_auto(session, branch_id=branch_id))


@router.get("/{shortage_id}/substitutes", response_model=ShortageSubstitutesOut)
async def substitutes(
    shortage_id: uuid.UUID,
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """Same active ingredient, in stock — with the pharmacist warning; never
    auto-inserted into a sale."""
    return success_envelope(
        await svc.substitutes(session, branch_id=branch_id, shortage_id=shortage_id)
    )


@router.get("/export.csv", response_class=CsvResponse, response_model=None)
async def export_csv(
    branch_id: uuid.UUID = Query(),
    kind: str | None = Query(default=None),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> Response:
    redact = not await user_has_permission(session, actor, "inventory.edit")
    filename, content = await svc.export_csv(
        session, branch_id=branch_id, kind=kind, redact_pii=redact
    )
    return CsvResponse(
        content=content,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
