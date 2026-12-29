"""Prescription + controlled-substance register endpoints (P2-M8).

Permission tiers (packages/shared/permissions.ts — added this milestone, no
prior CLAUDE.md matrix entry existed for this domain):
  prescriptions.view/create/edit          -> super_admin, branch_manager, pharmacist
  prescriptions.dispense                  -> cashier (and nobody else: the people above hold
                                             prescriptions.view, which the lookup accepts too)
  controlled_substances.view (read-only)  -> super_admin, branch_manager, pharmacist

`prescriptions.dispense` is the till's own grant and it is deliberately narrow: resolve a
prescription from its printed reference and attach it to a cart line, for one named medication.
It opens no listing, no search and no record body. A cashier's job at the counter is "this box goes
against this paper", not "show me this patient's prescriptions".
Mutations enforce CSRF. Items are immutable once created (see prescription_service).
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_any_permission, require_permission
from pharmaos_api.errors import success_envelope
from pharmaos_api.models import User
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import controlled_substance_service
from pharmaos_api.services import prescription_service as svc

router = APIRouter(prefix="/api/v1", tags=["prescriptions"])

_view = Depends(require_permission("prescriptions.view"))
_create = Depends(require_permission("prescriptions.create"))
_edit = Depends(require_permission("prescriptions.edit"))
# The till's grant: resolve a reference and attach the line. Either this or the full view, because
# a pharmacist resolving the paper in their hand needs no second permission for it.
_dispense_or_view = Depends(require_any_permission("prescriptions.view", "prescriptions.dispense"))
_controlled_view = Depends(require_permission("controlled_substances.view"))


class PrescriptionItemIn(BaseModel):
    medication_id: uuid.UUID
    packaging_id: uuid.UUID
    quantity: Decimal = Field(gt=0, le=Decimal("100000"))


class PrescriptionIn(BaseModel):
    branch_id: uuid.UUID
    customer_id: uuid.UUID | None = None
    doctor_name: str = Field(min_length=1, max_length=160)
    doctor_license_no: str | None = Field(default=None, max_length=50)
    prescription_date: dt.date
    notes: str | None = Field(default=None, max_length=2000)
    items: list[PrescriptionItemIn] = Field(min_length=1, max_length=50)


class PrescriptionPatchIn(BaseModel):
    doctor_name: str | None = Field(default=None, min_length=1, max_length=160)
    doctor_license_no: str | None = Field(default=None, max_length=50)
    notes: str | None = Field(default=None, max_length=2000)
    status: str | None = Field(
        default=None, pattern="^(pending|partially_fulfilled|fulfilled|expired|cancelled)$"
    )


class PrescriptionItemOut(BaseModel):
    """One prescribed line. Every quantity is a string in the smallest unit the item can be counted
    in, because a fraction of a tablet is a real quantity and a float would round it. `remaining` is
    the prescribed amount minus what was dispensed, computed by the service rather than by the
    screen, so the counter and the register cannot disagree about what is left."""

    id: str
    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    packaging_id: str
    packaging_name_ar: str
    prescribed_qty: str
    prescribed_qty_smallest: str
    dispensed_qty_smallest: str
    remaining_qty_smallest: str
    smallest_unit_name: str | None


class PrescriptionOut(BaseModel):
    """One prescription with its lines.

    `reference` is the number printed on the paper, unique inside the branch: the day's allocated
    number plus a random four-character check group (RX-YYYYMMDD-NNNN-XXXX), so the sequence cannot
    be walked from outside (plan 4.9).
    It is the identifier a person quotes, and the one a cashier types.

    `valid_until` is the last day this prescription may be dispensed, stamped when it was created.
    `status` is DERIVED from it: one of pending / partially_fulfilled / fulfilled / expired /
    cancelled, where 'expired' is computed against the pharmacy's business day rather than stored,
    because a prescription lapses by the calendar and nothing has to write it. Stored as a plain
    string because the column is unconstrained, and a list view must never fail because one row
    carries a value an older build wrote.

    `notes` is decrypted for the caller that is allowed to see this prescription, and null when none
    was recorded: the notes are the patient's, kept encrypted at rest, and an empty note is not the
    same as a note nobody wrote.
    """

    id: str
    reference: str
    branch_id: str
    customer_id: str | None
    doctor_name: str
    doctor_license_no: str | None
    prescription_date: str
    valid_until: str
    notes: str | None
    status: str
    created_at: str
    items: list[PrescriptionItemOut]


class PrescriptionOutEnvelope(BaseModel):
    success: Literal[True]
    data: PrescriptionOut


class PrescriptionListRow(BaseModel):
    """A row in the register: enough to identify the prescription and its state, without the lines.
    A list that carried every line would be the detail screen for fifty prescriptions at once.

    `status` here is the derived one, the same value the detail returns, so a row and the screen it
    opens cannot disagree about whether a prescription may still be dispensed against."""

    id: str
    reference: str
    customer_id: str | None
    customer_name: str | None
    doctor_name: str
    prescription_date: str
    valid_until: str
    status: str
    remaining_lines: int
    created_at: str


class PrescriptionListMeta(BaseModel):
    """`total` is the number of prescriptions matching the filters, not the page, so the pager knows
    how many pages exist without fetching them."""

    page: int
    total: int
    per_page: int


class PrescriptionListOut(BaseModel):
    success: Literal[True]
    data: list[PrescriptionListRow]
    meta: PrescriptionListMeta


@router.get("/prescriptions", response_model=PrescriptionListOut)
async def list_prescriptions(
    branch_id: uuid.UUID = Query(),
    customer_id: uuid.UUID | None = Query(default=None),
    search: str | None = Query(default=None, max_length=120),
    status: str | None = Query(default=None, max_length=20),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=svc.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """The register for one branch, and the register narrowed to a person or a doctor.

    `search` is the question a pharmacist has at the counter when the paper is not in their
    hand: "which prescriptions are for أحمد محمود", "whose number is 01000000001", "what did
    د. سمير write". It matches the patient's name, the patient's phone and the doctor's name in
    the Arabic folding the whole product shares (services/prescription_service._SEARCH_INDEX_SQL),
    and it NARROWS the branch the caller asked for rather than widening it: branch_access has
    already refused a branch the caller does not belong to, and every row still has to pass that
    same branch predicate.

    IT IS THE PHARMACIST'S LIST, NOT THE TILL'S. This route is gated on `prescriptions.view`, so
    a cashier's `prescriptions.dispense` still opens no listing and no search - the till keeps
    resolving one printed reference for one named medication, which is the grant it was given.
    """
    rows, total = await svc.list_prescriptions(
        session,
        branch_id=branch_id,
        customer_id=customer_id,
        search=search,
        status=status,
        skip=skip,
        limit=limit,
    )
    return success_envelope(
        rows, meta={"page": skip // limit + 1, "total": total, "per_page": limit}
    )


class PrescriptionLookupOut(BaseModel):
    """What the till gets back for a reference, and the whole of it.

    NOT THE PRESCRIPTION. The patient's name is there so the cashier can confirm that the paper in
    their hand is the right one; `remaining_lines` is the count the till already shows; and
    `item_id` with `remaining_qty_smallest` is the ONE line for the medication being sold.

    The medication is a REQUIRED parameter, which is what keeps this from being a browse: the
    caller cannot learn what else is on the paper, who wrote it, or what was noted on it. A
    cashier's job at the counter is "this box goes against this paper".
    """

    reference: str
    prescription_id: str
    customer_name: str | None
    remaining_lines: int
    item_id: str
    remaining_qty_smallest: str


class PrescriptionLookupEnvelope(BaseModel):
    success: Literal[True]
    data: PrescriptionLookupOut


@router.get("/prescriptions/lookup", response_model=PrescriptionLookupEnvelope)
async def lookup_prescription(
    branch_id: uuid.UUID = Query(),
    reference: str = Query(min_length=1, max_length=32),
    medication_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session),
    actor: User = Depends(get_current_user),
    _: None = _dispense_or_view,
) -> dict[str, object]:
    """Resolve a prescription from the reference printed on it, for the medication being sold.

    THE CASHIER'S ONLY WAY IN, and the reason the till can complete a prescription sale at all:
    `prescriptions.view` is a pharmacist's grant and a cashier never held it, so the picker's list
    call was refused and Pay stayed disabled on a line the cashier could not link.

    Declared BEFORE /prescriptions/{prescription_id}: a path parameter typed as a UUID would
    otherwise swallow "lookup" and answer 422 for a route that exists.
    """
    return success_envelope(
        await svc.resolve_for_till(
            session,
            branch_id=branch_id,
            reference=reference,
            medication_id=medication_id,
            actor=actor,
        )
    )


@router.post("/prescriptions", response_model=PrescriptionOutEnvelope)
async def create_prescription(
    body: PrescriptionIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _create,
) -> dict[str, object]:
    enforce_csrf(request)
    prescription = await svc.create_prescription(
        session,
        actor=actor,
        branch_id=body.branch_id,
        customer_id=body.customer_id,
        doctor_name=body.doctor_name,
        doctor_license_no=body.doctor_license_no,
        prescription_date=body.prescription_date,
        notes=body.notes,
        items=[
            svc.NewPrescriptionItem(x.medication_id, x.packaging_id, x.quantity) for x in body.items
        ],
    )
    return success_envelope(await svc.get_prescription_out(session, prescription.id))


@router.get("/prescriptions/{prescription_id}", response_model=PrescriptionOutEnvelope)
async def get_prescription(
    prescription_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    return success_envelope(await svc.get_prescription_out(session, prescription_id))


@router.patch("/prescriptions/{prescription_id}", response_model=PrescriptionOutEnvelope)
async def update_prescription(
    prescription_id: uuid.UUID,
    body: PrescriptionPatchIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    enforce_csrf(request)
    prescription = await svc.get_prescription(session, prescription_id)
    await svc.update_prescription(
        session, actor=actor, prescription=prescription, updates=body.model_dump(exclude_unset=True)
    )
    return success_envelope(await svc.get_prescription_out(session, prescription_id))


class ControlledSubstanceLogData(BaseModel):
    """One dispense of a controlled substance: the batch, the invoice, who dispensed it and when.

    `prescription_id` is null for a dispense that was not linked to a prescription, which is the
    fact an inspector asks about - the row is still a controlled dispense.
    """

    id: str
    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    batch_id: str
    batch_number: str
    invoice_id: str
    invoice_number: str
    prescription_id: str | None
    quantity_dispensed: str
    unit_name: str | None
    dispensed_by: str
    dispensed_by_name: str
    customer_name: str | None
    prescription_doctor_name: str | None
    prescription_date: str | None
    created_at: str


class ControlledSubstanceLogMetaData(BaseModel):
    page: int
    total: int
    per_page: int


class ControlledSubstanceLogOut(BaseModel):
    success: Literal[True]
    data: list[ControlledSubstanceLogData]
    meta: ControlledSubstanceLogMetaData


@router.get("/controlled-substances/log", response_model=ControlledSubstanceLogOut)
async def controlled_substance_log(
    branch_id: uuid.UUID = Query(),
    medication_id: uuid.UUID | None = Query(default=None),
    unlinked: bool = Query(default=False),
    date_from: dt.date | None = Query(default=None),
    date_to: dt.date | None = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=controlled_substance_service.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _controlled_view,
) -> dict[str, object]:
    """The append-only dispensing register (read-only — never manually created)."""
    rows, total = await controlled_substance_service.list_log(
        session,
        branch_id=branch_id,
        medication_id=medication_id,
        unlinked_only=unlinked,
        date_from=date_from,
        date_to=date_to,
        skip=skip,
        limit=limit,
    )
    return success_envelope(
        rows, meta={"page": skip // limit + 1, "total": total, "per_page": limit}
    )
