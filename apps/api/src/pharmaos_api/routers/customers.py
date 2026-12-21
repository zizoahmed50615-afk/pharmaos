"""Customer endpoints (P2-M5): CRUD with the customers.* permission tiers, the
loyalty ledger (view + manual adjust), and purchase history.

Permission tiers (CLAUDE.md matrix):
  view   = customers.view   (all roles)
  create = customers.create (super_admin, branch_manager, pharmacist, cashier)
  edit   = customers.edit   (super_admin, branch_manager, pharmacist) — also gates
           manual loyalty adjustments
  delete = customers.delete (super_admin)
Mutations enforce CSRF; lists are paginated (<=100). PII (national_id,
insurance_number) is decrypted only on the single-customer detail read.
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api import branch_access
from pharmaos_api.branch_access import request_scope
from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.egypt_ids import national_id_problem, normalise_phone, phone_problem
from pharmaos_api.errors import success_envelope
from pharmaos_api.models import Branch, User
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import customer_service as svc

router = APIRouter(prefix="/api/v1", tags=["customers"])

_view = Depends(require_permission("customers.view"))
_create = Depends(require_permission("customers.create"))
_edit = Depends(require_permission("customers.edit"))
_delete = Depends(require_permission("customers.delete"))
_admin = Depends(require_permission("settings.users"))


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    phone: str | None = Field(default=None, max_length=32)
    national_id: str | None = Field(default=None, max_length=32)
    insurance_number: str | None = Field(default=None, max_length=64)
    notes: str | None = Field(default=None, max_length=2000)

    # The two identifiers are checked where they are typed, not at the insurance
    # desk weeks later. Both stay optional: a child, a visitor or a walk-in has
    # no national ID and that is not an error. See pharmaos_api.egypt_ids for
    # what is checked and what is deliberately not.
    @field_validator("phone")
    @classmethod
    def _usable_phone(cls, value: str | None) -> str | None:
        problem = phone_problem(value)
        if problem is not None:
            raise ValueError(problem)
        return normalise_phone(value)

    @field_validator("national_id")
    @classmethod
    def _usable_national_id(cls, value: str | None) -> str | None:
        problem = national_id_problem(value)
        if problem is not None:
            raise ValueError(problem)
        return (value.strip() or None) if value else None


class CustomerUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    phone: str | None = Field(default=None, max_length=32)
    national_id: str | None = Field(default=None, max_length=32)
    insurance_number: str | None = Field(default=None, max_length=64)
    notes: str | None = Field(default=None, max_length=2000)
    is_active: bool | None = None

    # The two identifiers are checked where they are typed, not at the insurance
    # desk weeks later. Both stay optional: a child, a visitor or a walk-in has
    # no national ID and that is not an error. See pharmaos_api.egypt_ids for
    # what is checked and what is deliberately not.
    @field_validator("phone")
    @classmethod
    def _usable_phone(cls, value: str | None) -> str | None:
        problem = phone_problem(value)
        if problem is not None:
            raise ValueError(problem)
        return normalise_phone(value)

    @field_validator("national_id")
    @classmethod
    def _usable_national_id(cls, value: str | None) -> str | None:
        problem = national_id_problem(value)
        if problem is not None:
            raise ValueError(problem)
        return (value.strip() or None) if value else None


class LoyaltyAdjustIn(BaseModel):
    points_delta: int = Field(ge=-1_000_000, le=1_000_000)
    reason: str = Field(min_length=1, max_length=500)


class CustomerBranchesIn(BaseModel):
    branch_ids: list[uuid.UUID] = Field(max_length=100)


class CustomerSummaryData(BaseModel):
    """A customer as the list shows them: no PII, only presence flags.

    `has_national_id` and `has_insurance_number` are flags rather than values because the list
    is a lookup, not an authorized read - the numbers themselves are only decrypted on the
    detail route. `phone` is nullable: a walk-in customer can be recorded without one.
    """

    id: str
    # THE TWO FIELDS THE SERVICE HAS ALWAYS RETURNED AND THE SCHEMA DID NOT DECLARE.
    # FastAPI's response_model strips what it does not know, so both were computed on every
    # read and thrown away: a caller could not address the subject to erase it, and a screen
    # could not say that an erased person is gone rather than broken. A change that adds an
    # operation and not the way to see it leaves the feature unreachable.
    subject_id: str
    is_anonymised: bool
    # NULL AFTER ERASURE, and the read has to be able to say so. A person who asked to be
    # forgotten has no name on their subject any more, so a customer read that requires a
    # string here answers 500 to the one request the feature exists to make possible. The
    # same decision as the tax profile's einvoice_system: a legal absence must be renderable
    # rather than forced into a fake value.
    name: str | None
    phone: str | None
    loyalty_points: int
    is_active: bool
    has_national_id: bool
    has_insurance_number: bool


class CustomerDetailData(CustomerSummaryData):
    """The authorized read: the PII is decrypted here and nowhere else.

    `national_id` and `insurance_number` are nullable because decryption can fail on a row
    whose key was rotated away, and the service returns null rather than failing the whole
    response - one orphaned row must not hide the customer.
    """

    national_id: str | None
    insurance_number: str | None
    notes: str | None
    created_at: str


class CustomerPageMetaData(BaseModel):
    page: int
    total: int
    per_page: int


class CustomerBranchesData(BaseModel):
    branch_ids: list[str]


class CustomerDeletedData(BaseModel):
    deleted: bool


class LoyaltyTransactionData(BaseModel):
    """One points movement. `points_delta` is signed: a redemption is negative, and a client
    that rendered it unsigned would show a customer earning points for spending them."""

    id: str
    points_delta: int
    txn_type: str
    reference_type: str | None
    reference_id: str | None
    reason: str | None
    created_at: str


class CustomerLoyaltyData(BaseModel):
    balance: int
    transactions: list[LoyaltyTransactionData]


class CustomerHistoryRowData(BaseModel):
    invoice_id: str
    invoice_number: str
    created_at: str
    total: str
    currency_code: str
    status: str


class CustomerSummaryListOut(BaseModel):
    success: Literal[True]
    data: list[CustomerSummaryData]
    meta: CustomerPageMetaData


class CustomerDetailOut(BaseModel):
    success: Literal[True]
    data: CustomerDetailData


class CustomerBranchesOut(BaseModel):
    success: Literal[True]
    data: CustomerBranchesData


class CustomerDeletedOut(BaseModel):
    success: Literal[True]
    data: CustomerDeletedData


class CustomerLoyaltyOut(BaseModel):
    success: Literal[True]
    data: CustomerLoyaltyData
    meta: CustomerPageMetaData


class CustomerHistoryOut(BaseModel):
    success: Literal[True]
    data: list[CustomerHistoryRowData]


@router.get("/customers", response_model=CustomerSummaryListOut)
async def list_customers(
    search: str | None = Query(default=None, max_length=120),
    active_only: bool = Query(default=False),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=svc.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _view,
) -> dict[str, object]:
    rows, total = await svc.list_customers(
        session,
        search=search,
        active_only=active_only,
        skip=skip,
        limit=limit,
        allowed_branch_ids=scope,
    )
    return success_envelope(
        rows, meta={"page": skip // limit + 1, "total": total, "per_page": limit}
    )


@router.post("/customers", response_model=CustomerDetailOut)
async def create_customer(
    body: CustomerIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _create,
) -> dict[str, object]:
    enforce_csrf(request)
    if scope is None:
        branch_ids = set(
            (
                await session.execute(
                    select(Branch.id).where(
                        Branch.is_deleted.is_(False), Branch.is_active.is_(True)
                    )
                )
            ).scalars()
        )
    else:
        branch_ids = set(scope)
    if not branch_ids:
        # THE SAME REFUSAL AS THE GUARD'S. This path checks membership itself and answered
        # "No branch membership." under E-AUTH-002, so a user created before anyone assigned them a
        # branch read a permission verdict here too. One code, one shape of details, both paths.
        raise branch_access.no_branch_error(actor)
    customer = await svc.create_customer(
        session,
        actor=actor,
        name=body.name,
        phone=body.phone,
        national_id=body.national_id,
        insurance_number=body.insurance_number,
        notes=body.notes,
        branch_ids=branch_ids,
    )
    return success_envelope(svc.detail(customer))


@router.get("/customers/{customer_id}", response_model=CustomerDetailOut)
async def get_customer(
    customer_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """Single-customer authorized read — includes decrypted PII."""
    customer = await svc.get_customer(session, customer_id)
    return success_envelope(svc.detail(customer))


@router.get("/customers/{customer_id}/branches", response_model=CustomerBranchesOut)
async def get_customer_branches(
    customer_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _admin,
) -> dict[str, object]:
    customer = await svc.get_customer(session, customer_id)
    ids = await svc.get_customer_branch_ids(session, customer.id)
    return success_envelope({"branch_ids": [str(branch_id) for branch_id in ids]})


@router.put("/customers/{customer_id}/branches", response_model=CustomerBranchesOut)
async def set_customer_branches(
    customer_id: uuid.UUID,
    body: CustomerBranchesIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _admin,
) -> dict[str, object]:
    enforce_csrf(request)
    customer = await svc.get_customer(session, customer_id)
    ids = await svc.set_customer_branches(
        session, actor=actor, customer=customer, branch_ids=body.branch_ids
    )
    return success_envelope({"branch_ids": [str(branch_id) for branch_id in ids]})


@router.patch("/customers/{customer_id}", response_model=CustomerDetailOut)
async def update_customer(
    customer_id: uuid.UUID,
    body: CustomerUpdateIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    enforce_csrf(request)
    customer = await svc.get_customer(session, customer_id)
    customer = await svc.update_customer(
        session, actor=actor, customer=customer, updates=body.model_dump(exclude_unset=True)
    )
    return success_envelope(svc.detail(customer))


@router.delete("/customers/{customer_id}", response_model=CustomerDeletedOut)
async def delete_customer(
    customer_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _delete,
) -> dict[str, object]:
    enforce_csrf(request)
    customer = await svc.get_customer(session, customer_id)
    await svc.delete_customer(session, actor=actor, customer=customer)
    return success_envelope({"deleted": True})


@router.get("/customers/{customer_id}/loyalty", response_model=CustomerLoyaltyOut)
async def list_loyalty(
    customer_id: uuid.UUID,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=svc.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    customer = await svc.get_customer(session, customer_id)
    rows, total = await svc.list_loyalty(session, customer_id=customer.id, skip=skip, limit=limit)
    return success_envelope(
        {"balance": int(customer.loyalty_points), "transactions": rows},
        meta={"page": skip // limit + 1, "total": total, "per_page": limit},
    )


@router.post("/customers/{customer_id}/loyalty", response_model=CustomerDetailOut)
async def adjust_loyalty(
    customer_id: uuid.UUID,
    body: LoyaltyAdjustIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    """Manual loyalty adjustment (customers.edit). Cannot go below zero."""
    enforce_csrf(request)
    customer = await svc.get_customer(session, customer_id)
    customer = await svc.adjust_points(
        session, actor=actor, customer=customer, points_delta=body.points_delta, reason=body.reason
    )
    return success_envelope(svc.detail(customer))


@router.get("/customers/{customer_id}/history", response_model=CustomerHistoryOut)
async def customer_history(
    customer_id: uuid.UUID,
    limit: int = Query(default=20, ge=1, le=svc.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _view,
) -> dict[str, object]:
    customer = await svc.get_customer(session, customer_id)
    history = await svc.customer_history(
        session, customer_id=customer.id, limit=limit, allowed_branch_ids=scope
    )
    return success_envelope(history)
