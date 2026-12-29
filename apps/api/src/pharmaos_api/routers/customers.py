"""Customer endpoints (P2-M5): CRUD with the customers.* permission tiers, the
loyalty ledger (view + manual adjust), and purchase history.

Permission tiers (CLAUDE.md matrix):
  view   = customers.view   (all roles)
  create = customers.create (super_admin, branch_manager, pharmacist, cashier)
  edit   = customers.edit   (super_admin, branch_manager, pharmacist) — also gates
           manual loyalty adjustments
  delete = customers.delete (super_admin)
Mutations enforce CSRF; lists are paginated (<=100). PII (national_id,
insurance_number) is never decrypted by a read: it comes back only from
POST /customers/{id}/identifiers/reveal, which audits the reveal.
"""

import datetime as dt
import time
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api import branch_access
from pharmaos_api.branch_access import request_scope
from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission, user_has_permission
from pharmaos_api.egypt_ids import national_id_problem, normalise_phone, phone_problem
from pharmaos_api.errors import ApiError, ErrorCode, success_envelope
from pharmaos_api.models import Branch, User
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import customer_analytics as analytics_service
from pharmaos_api.services import customer_merge_service as merge_service
from pharmaos_api.services import customer_service as svc
from pharmaos_api.services import customer_timeline as timeline
from pharmaos_api.services import idempotency as idem

router = APIRouter(prefix="/api/v1", tags=["customers"])

_view = Depends(require_permission("customers.view"))
_create = Depends(require_permission("customers.create"))
_edit = Depends(require_permission("customers.edit"))
_delete = Depends(require_permission("customers.delete"))
_admin = Depends(require_permission("settings.users"))
_identifiers = Depends(require_permission("customers.identifiers.view"))
#: A medicine purchase history is health data (spec 5.6), so reading it is its own grant and
#: not part of customers.view - which every role holds because finding a person is the job.
_history = Depends(require_permission("customers.history.view"))
#: Consolidating two accounts moves a balance, a debt and a medicine history and marks one
#: record dead. It is a manager's decision, not a counter action.
_merge = Depends(require_permission("customers.merge"))


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    phone: str | None = Field(default=None, max_length=32)
    national_id: str | None = Field(default=None, max_length=32)
    insurance_number: str | None = Field(default=None, max_length=64)
    notes: str | None = Field(default=None, max_length=2000)
    #: The pharmacist saw the candidates and said "this is a different person". Without it a
    #: create that matches an existing phone or national ID answers 409 with the candidates
    #: instead of silently splitting the loyalty balance and the medicine history in two.
    acknowledge_duplicate: bool = False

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
    #: The `sync_version` the form was opened with. Omit to keep last-write-wins for callers
    #: that do not hold a record (a script, a migration); a screen always sends it.
    expected_sync_version: int | None = None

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
    #: True when the caller does not hold `customers.identifiers.view`. The two values above
    #: are then omitted from the response (response_model_exclude_none) and the screen says
    #: which permission is missing instead of drawing a blank field.
    identifiers_withheld: bool
    #: The version this read saw; the edit form sends it back so a second save cannot silently
    #: overwrite the first (E-CUS-003).
    sync_version: int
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


# ----------------------------- the profile page -----------------------------
#
# The list answers "who is this" in one line. The profile answers "what happened to this
# person": every invoice with its lines, every prescription with what was dispensed against
# it, the returns, the clinical record, the balance. It is ONE route because it is one page:
# a screen that fires eight requests shows eight loading states and eight failure states, and
# the pharmacist reads whichever one lands last.


class ProfileLineData(BaseModel):
    """One sold line: the product as it was sold, and whether any of it came back.

    `as_sold` is false on lines written before 20261223000400, where the name is the
    catalogue's current one because no snapshot exists. A screen that prints the two
    identically is asserting something the record does not support.
    """

    name: str
    name_en: str | None
    scientific_name: str | None
    strength: str | None
    dosage_form: str | None
    unit: str
    quantity: str
    unit_price: str
    line_total: str
    #: How much of this line has been returned, in the line's own sold unit.
    returned_quantity: str
    as_sold: bool


class ProfileInvoiceData(BaseModel):
    id: str
    invoice_number: str
    created_at: str
    total: str
    currency_code: str
    status: str
    payment_method: str
    lines: list[ProfileLineData]


class ProfileRxItemData(BaseModel):
    name: str
    name_en: str | None
    prescribed: str
    prescribed_smallest: str
    dispensed_smallest: str
    is_dispensed: bool


class ProfilePrescriptionData(BaseModel):
    id: str
    reference: str
    prescription_date: str
    valid_until: str
    status: str
    doctor_name: str
    created_at: str
    items: list[ProfileRxItemData]


class ProfileReturnLineData(BaseModel):
    name: str
    name_en: str | None
    quantity: str
    line_total: str


class ProfileReturnData(BaseModel):
    id: str
    return_number: str
    created_at: str
    total: str
    currency_code: str
    reason: str | None
    refund_method: str
    invoice_number: str
    lines: list[ProfileReturnLineData]


class ProfileLedgerData(BaseModel):
    entry_type: str
    amount: str
    business_day: str
    created_at: str
    note: str | None
    method: str | None


class ProfileStoreCreditData(BaseModel):
    entry_type: str
    amount: str
    created_at: str


class ProfileAccountData(BaseModel):
    credit_limit: str | None
    balance: str
    available_credit: str | None
    store_credit_balance: str
    is_active: bool


class ClinicalFlagData(BaseModel):
    id: str
    kind: str
    label: str
    severity: str | None
    note: str | None
    created_at: str


class ClinicalRecordData(BaseModel):
    allergies: list[ClinicalFlagData]
    conditions: list[ClinicalFlagData]
    #: TRUE ON AN ERASED PERSON (plan 4.2). The flags that remain are the safety markers the
    #: erasure left behind - a recorded allergy with nobody's name on it - and the screen has to
    #: be able to say that, rather than presenting a marker as if it were a diagnosis.
    identity_erased: bool = False


class CustomerProfileData(BaseModel):
    """One person, everything the pharmacy knows, in one read.

    `is_anonymised` is not a display detail: when it is true every list below is empty and
    `erased_at` says when. A screen must render the erasure notice rather than an empty
    profile, because "we hold nothing" and "this person asked us to hold nothing" are
    different facts and only one of them is a state the pharmacy chose.
    """

    customer: CustomerDetailData
    is_anonymised: bool
    erased_at: str | None
    account: ProfileAccountData
    clinical: ClinicalRecordData
    #: True when the caller does not hold `customers.history.view`. The invoices are still
    #: listed (a cashier taking a payment needs the numbers and totals) but their LINES, the
    #: prescriptions and the return lines are withheld: what a person bought is health data.
    history_withheld: bool
    invoices: list[ProfileInvoiceData]
    prescriptions: list[ProfilePrescriptionData]
    returns: list[ProfileReturnData]
    loyalty: CustomerLoyaltyData
    ledger: list[ProfileLedgerData]
    store_credit: list[ProfileStoreCreditData]
    last_interaction_at: str | None


class CustomerProfileOut(BaseModel):
    success: Literal[True]
    data: CustomerProfileData


class MedicationHistoryRowData(BaseModel):
    """One medicine this customer has bought, aggregated over every sale of it.

    `quantity_smallest_total` is in SMALLEST UNITS and `smallest_unit` names them. Sold-level
    quantities are not additive - one box plus two strips is not three of anything - so the
    total is counted in the unit every level converts to, and the line's own quantity stays on
    the invoice line where it is unambiguous.
    """

    medication_id: str
    name: str
    name_en: str | None
    scientific_name: str | None
    strength: str | None
    dosage_form: str | None
    as_sold: bool
    quantity_smallest_total: str
    smallest_unit: str | None
    value_total: str
    times_purchased: int
    line_count: int
    returned_smallest_total: str
    first_purchased_at: str
    last_purchased_at: str


class CustomerMedicationHistoryOut(BaseModel):
    success: Literal[True]
    data: list[MedicationHistoryRowData]


class TimelineActorData(BaseModel):
    id: str
    username: str
    full_name: str | None


class TimelineEntityData(BaseModel):
    type: str
    id: str | None
    reference: str | None


class TimelineLinkData(BaseModel):
    entity_type: str
    entity_id: str
    relation: str


class TimelineBranchData(BaseModel):
    id: str
    name: str | None


class TimelineEntryData(BaseModel):
    """One event, in the shared timeline's shape (services/customer_timeline).

    `amount_direction` is this lane's addition to that contract: "charge" increases what the
    customer owes and "relief" reduces it, because the amount's sign is the ledger's convention
    and a screen that renders a collection as a debt has printed the opposite of the truth.
    """

    id: str
    chain_seq: int | None
    at: str
    action: str
    family: str
    role: str
    actor: TimelineActorData | None
    approver: TimelineActorData | None
    reason: str | None
    entity: TimelineEntityData
    links: list[TimelineLinkData]
    amount: str | None
    currency_code: str | None
    amount_direction: str | None
    branch: TimelineBranchData | None
    ip_address: str | None
    metadata: dict[str, object]
    tiebreak: str


class TimelineWindowData(BaseModel):
    since: str | None
    until: str | None


class TimelineEntityRefData(BaseModel):
    type: str
    id: str


class CustomerTimelineData(BaseModel):
    """`total` is what the filters match, not the page: a screen that pages a history needs
    the denominator or it cannot say "3 of 47". `next_offset` is null on the last page."""

    entity: TimelineEntityRefData
    window: TimelineWindowData
    entries: list[TimelineEntryData]
    total: int
    next_offset: int | None


class CustomerTimelineOut(BaseModel):
    success: Literal[True]
    data: CustomerTimelineData


class DuplicateCandidateData(CustomerSummaryData):
    matched_on: list[str]


class CustomerDuplicatesOut(BaseModel):
    success: Literal[True]
    data: list[DuplicateCandidateData]


class CustomerMergeIn(BaseModel):
    """Which record to absorb, and why.

    `reason` is required and is not decoration: a merge moves money and history between two
    records and marks one dead, and whoever reads the trail afterwards has to know what the
    person at the counter believed they were doing.
    """

    duplicate_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=200)


class CustomerMergeData(BaseModel):
    """What the merge did.

    `already_merged` is true when the call was a retry: the money moved once, and the second
    answer says so instead of moving it again.
    """

    target_id: str
    duplicate_id: str
    already_merged: bool
    balance_moved: str
    documents_moved: str
    points_moved: int
    store_credit_moved: str
    records_moved: int


class CustomerMergeOut(BaseModel):
    success: Literal[True]
    data: CustomerMergeData


class AnalyticsRelationshipData(BaseModel):
    """When this person first came, how often, and how many documents there are.

    `average_days_between_visits` is measured between VISIT DAYS and is null for a customer with
    one visit - a rate computed from a single point is not a rate.
    """

    first_purchase_at: str | None
    last_purchase_at: str | None
    visit_days: int
    invoices: int
    cancelled_invoices: int
    average_days_between_visits: float | None


class AnalyticsSpendingData(BaseModel):
    """`net` is gross minus what came back, and `average_invoice` divides that by the completed
    invoices - so a customer whose only sale was returned reads a net of zero rather than a
    flattering average."""

    gross: str
    returned: str
    net: str
    average_invoice: str | None


class AnalyticsReturnsData(BaseModel):
    count: int
    value: str


class AnalyticsAccountData(BaseModel):
    """`settled_share` is the percentage of credit charged that has been collected, and is null
    when nothing was ever charged on credit. It is NOT "on time": no due date is stored."""

    balance: str
    credit_charged: str
    collected: str
    payments: int
    last_payment_at: str | None
    settled_share: str | None


class AnalyticsWeekdayData(BaseModel):
    weekday: int
    label: str
    visits: int


class AnalyticsMonthData(BaseModel):
    month: int
    label: str
    visits: int


class AnalyticsRhythmData(BaseModel):
    busiest_weekday: AnalyticsWeekdayData | None
    busiest_month: AnalyticsMonthData | None


class AnalyticsMedicineData(BaseModel):
    medication_id: str
    name: str
    times_purchased: int
    value_total: str
    quantity_smallest_total: str
    smallest_unit: str | None
    last_purchased_at: str


class NotComputableData(BaseModel):
    """A figure the records cannot answer, with the reason.

    SENT RATHER THAN OMITTED. A screen that draws a blank where "payment punctuality" would go
    has told the reader the customer is fine; this says the question cannot be answered from what
    the pharmacy records, which is different and true.
    """

    metric: str
    reason: str


class CustomerAnalyticsData(BaseModel):
    customer_id: str
    # EVERY AMOUNT BELOW IS IN THIS CURRENCY, sent rather than assumed: the screen formats money
    # and cannot know the code from a string of digits. Read from the customer's own sales.
    currency_code: str
    relationship: AnalyticsRelationshipData
    spending: AnalyticsSpendingData
    returns: AnalyticsReturnsData
    account: AnalyticsAccountData
    rhythm: AnalyticsRhythmData
    top_medicines_by_value: list[AnalyticsMedicineData]
    top_medicines_by_times: list[AnalyticsMedicineData]
    not_computable: list[NotComputableData]


class CustomerAnalyticsOut(BaseModel):
    success: Literal[True]
    data: CustomerAnalyticsData


class ClinicalFlagIn(BaseModel):
    kind: Literal["allergy", "condition"]
    label: str = Field(min_length=1, max_length=160)
    severity: Literal["mild", "moderate", "severe"] | None = None
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _severity_belongs_to_allergies(self) -> "ClinicalFlagIn":
        """A CONDITION HAS NO SEVERITY, and a client that sends one has a bug.

        Dropping it silently would leave the caller believing the severity was stored, and
        the next screen would have to guess whether "asthma, severe" meant anything. The
        refusal names the field, which is the only way the person who wrote the client can
        fix it.
        """
        if self.kind == "condition" and self.severity is not None:
            raise ValueError("severity belongs to an allergy, not a chronic condition")
        return self


class ClinicalFlagOut(BaseModel):
    success: Literal[True]
    data: ClinicalFlagData


class DeletedFlagOut(BaseModel):
    success: Literal[True]
    data: CustomerDeletedData


IDENTIFIERS_PERMISSION = "customers.identifiers.view"

#: A reveal is the one call in this module that puts a person's national number on a screen, so it
#: is the one call worth limiting. Twenty in a minute from one actor is a queue, not a person.
REVEAL_LIMIT_PER_MINUTE = 20
_reveal_hits: dict[str, list[float]] = {}


def _note_reveal_attempt(actor_id: str) -> bool:
    """Record an attempt. False when this actor has spent the minute's allowance.

    IN-PROCESS AND PER API INSTANCE, on purpose: one pharmacy runs one API instance, so this
    counter is the product's real concurrency and a shared store would be infrastructure nobody
    needs yet. Whoever runs a second instance has to move this to a shared store - that is the
    sentence to find before the incident, not after it.
    """
    now = time.monotonic()
    hits = [stamp for stamp in _reveal_hits.get(actor_id, []) if now - stamp < 60]
    if len(hits) >= REVEAL_LIMIT_PER_MINUTE:
        _reveal_hits[actor_id] = hits
        return False
    hits.append(now)
    _reveal_hits[actor_id] = hits
    return True


async def _may_reveal_identifiers(session: AsyncSession, actor: User) -> bool:
    """Whether this caller may decrypt the national ID and the insurance number.

    The record itself is device-wide on purpose (a patient walks into whichever branch is
    open); these two fields are a separate permission because they are what turns a name into
    a person. See services/customer_service.detail for what the response does either way.
    """
    return await user_has_permission(session, actor, IDENTIFIERS_PERMISSION)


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
        acknowledge_duplicate=body.acknowledge_duplicate,
    )
    return success_envelope(
        svc.detail(customer, may_reveal=await _may_reveal_identifiers(session, actor))
    )


@router.get("/customers/duplicates", response_model=CustomerDuplicatesOut)
async def find_duplicate_customers(
    phone: str | None = Query(default=None, max_length=32),
    national_id: str | None = Query(default=None, max_length=32),
    exclude: uuid.UUID | None = Query(default=None),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _create,
) -> dict[str, object]:
    """The same person, already on file - asked before the form is submitted.

    A route of its own rather than a side effect of POST: the screen needs to warn while the
    pharmacist is still typing, and a create that answers 409 after the fact makes them fill
    the form twice.
    """
    rows = await svc.find_duplicates(
        session, phone=phone, national_id=national_id, exclude_customer_id=exclude
    )
    return success_envelope(rows)


@router.get(
    "/customers/{customer_id}",
    response_model=CustomerDetailOut,
    response_model_exclude_none=True,
)
async def get_customer(
    customer_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> dict[str, object]:
    """Single-customer read. NO IDENTIFIERS AND NO REVEAL ROW.

    This read used to decrypt both identifiers and write a reveal row whenever the caller held
    `customers.identifiers.view`. Opening a customer to look up a phone number is not a request to
    see a national number, and a trail written on every page view answers "who was on this page",
    not "who asked to see this person's number". The values come from POST
    /customers/{id}/identifiers/reveal, which is the only thing that writes the row."""
    customer = await svc.get_customer(session, customer_id)
    return success_envelope(
        svc.detail(
            customer, reveal_pii=False, may_reveal=await _may_reveal_identifiers(session, actor)
        )
    )


class RevealedIdentifiers(BaseModel):
    national_id: str | None
    insurance_number: str | None


class CustomerIdentifiersOut(BaseModel):
    success: Literal[True]
    data: RevealedIdentifiers


@router.post("/customers/{customer_id}/identifiers/reveal", response_model=CustomerIdentifiersOut)
async def reveal_customer_identifiers(
    customer_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _identifiers,
) -> dict[str, object]:
    """The only place a national ID or an insurance number leaves this API.

    ONE CUSTOMER, BY ID. There is no list form and no body: a reveal that takes a list is a reveal
    that gets called in a loop by the first client that wants to export.

    A REVEAL IS A DELIBERATE ACT, so this is the only route that writes
    CUSTOMER_IDENTIFIERS_REVEALED, and the row names the fields. A page view no longer writes it,
    because "someone opened the customer" is not the question anyone asks of a national number.

    AN ERASED PERSON IS REFUSED, not answered with nulls. Returning the number would undo a
    deletion request, and a null would read as "this person has no national ID".
    """
    enforce_csrf(request)
    customer = await svc.get_customer(session, customer_id)
    ip_address = request.client.host if request.client else None
    if customer.subject.is_anonymised:
        # Its own transaction: the 409 below rolls the request's back, and a refusal that only
        # ever existed inside a rolled-back transaction is a refusal nobody can find.
        await svc.record_identifier_reveal_refusal(
            actor=actor,
            customer=customer,
            ip_address=ip_address,
            reason="erased",
        )
        raise ApiError(
            ErrorCode.CUSTOMER_ERASED,
            409,
            message="This person's data was erased; their identifiers no longer exist.",
        )
    if not _note_reveal_attempt(str(actor.id)):
        await svc.record_identifier_reveal_refusal(
            actor=actor,
            customer=customer,
            ip_address=ip_address,
            reason="rate_limited",
        )
        raise ApiError(
            ErrorCode.RATE_LIMITED,
            429,
            message="Too many reveals in a minute.",
            headers={"Retry-After": "60"},
        )
    revealed = svc.detail(customer, reveal_pii=True)
    await svc.record_identifier_reveal(
        session,
        actor=actor,
        customer=customer,
        ip_address=ip_address,
        surface="customer_identifiers_reveal",
        fields=["national_id", "insurance_number"],
    )
    return success_envelope(
        {
            "national_id": revealed["national_id"],
            "insurance_number": revealed["insurance_number"],
        }
    )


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
    return success_envelope(
        svc.detail(customer, may_reveal=await _may_reveal_identifiers(session, actor))
    )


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


@router.post("/customers/{customer_id}/merge", response_model=CustomerMergeOut)
async def merge_customers(
    customer_id: uuid.UUID,
    body: CustomerMergeIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _merge,
) -> dict[str, object]:
    """Consolidate a duplicate account into this one.

    The duplicate is KEPT and pointed here rather than deleted: its invoices, returns and ledger
    rows still resolve, and a search that finds it can say where the person went. Its balance,
    store credit and loyalty move across as transfer entries - both money ledgers are
    append-only in the database, so nothing is rewritten, and the source reads zero afterwards
    or the whole merge fails and saves nothing.

    A retry answers `already_merged: true` with the same summary rather than moving the money a
    second time.
    """
    enforce_csrf(request)
    target = await svc.get_customer(session, customer_id)
    result = await merge_service.merge(
        session,
        actor=actor,
        target=target,
        duplicate_id=body.duplicate_id,
        reason=body.reason,
    )
    return success_envelope(result)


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
    """Manual loyalty adjustment (customers.edit). Cannot go below zero.

    THE KEY THE CLIENT HAS BEEN SENDING ALL ALONG. apiFetch attaches an Idempotency-Key to every
    mutating request; this route received it and threw it away, so a double-click awarded the points
    twice (measured 28 Dec 2026). The ledger row is the effect, so the key is written on it and a
    retry returns the customer as they stand."""
    enforce_csrf(request)
    idem_key = idem.read_key(body_key=None, header_key=request.headers.get("idempotency-key"))
    customer = await svc.get_customer(session, customer_id)
    customer = await svc.adjust_points(
        session,
        actor=actor,
        customer=customer,
        points_delta=body.points_delta,
        reason=body.reason,
        idempotency_key=idem_key,
    )
    return success_envelope(
        svc.detail(customer, may_reveal=await _may_reveal_identifiers(session, actor))
    )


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


@router.get(
    "/customers/{customer_id}/profile",
    response_model=CustomerProfileOut,
    response_model_exclude_none=True,
)
async def customer_profile(
    customer_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _view,
) -> dict[str, object]:
    """Everything about one customer, in one read. See the service for the erasure rule.

    Like the detail read: no identifiers in the body and no reveal row in the trail. A profile is
    opened to serve somebody, not to inspect their national number."""
    customer = await svc.get_customer(session, customer_id)
    return success_envelope(
        await svc.profile(
            session,
            customer,
            allowed_branch_ids=scope,
            reveal_pii=False,
            may_reveal=await _may_reveal_identifiers(session, actor),
            # THE MEDICINES ARE THE GRANTED PART. A cashier finds the person and takes the
            # payment; what they were treated for is behind customers.history.view.
            include_history=await user_has_permission(session, actor, "customers.history.view"),
        )
    )


@router.get(
    "/customers/{customer_id}/medications",
    response_model=CustomerMedicationHistoryOut,
)
async def customer_medication_history(
    customer_id: uuid.UUID,
    limit: int = Query(default=svc.PROFILE_SECTION_LIMIT, ge=1, le=svc.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _history,
) -> dict[str, object]:
    """What this person has bought, per medicine, newest first.

    Gated on `customers.history.view` rather than `customers.view`: this is the read that
    answers "what is this patient being treated for" in one screen, and section 5.6 of the
    transformation spec says that history is health data. A cashier holds customers.view and
    does not hold this.
    """
    customer = await svc.get_customer(session, customer_id)
    return success_envelope(
        await svc.medication_history(session, customer, allowed_branch_ids=scope, limit=limit)
    )


@router.get("/customers/{customer_id}/analytics", response_model=CustomerAnalyticsOut)
async def customer_analytics(
    customer_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _history,
) -> dict[str, object]:
    """This customer's figures: what they buy, how often, what they owe and what comes back.

    Gated on customers.history.view, like the medicine history and the timeline: every number
    here is derived from what the person bought, which is the health data section 5.6 names.

    Every total is an aggregate the database computes over the whole filtered set - no figure is
    summed from a page. What the records cannot answer is listed in `not_computable` with the
    reason rather than approximated.
    """
    customer = await svc.get_customer(session, customer_id)
    return success_envelope(
        await analytics_service.analytics(session, customer.id, allowed_branch_ids=scope)
    )


@router.get("/customers/{customer_id}/timeline", response_model=CustomerTimelineOut)
async def customer_timeline(
    customer_id: uuid.UUID,
    since: dt.date | None = Query(default=None),
    until: dt.date | None = Query(default=None),
    actions: list[str] | None = Query(default=None),
    limit: int = Query(default=timeline.DEFAULT_PAGE_SIZE, ge=1, le=timeline.MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session, scope="function"),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _history,
) -> dict[str, object]:
    """Everything that happened with this person, newest first, in one read.

    The entries come from the records themselves (sales, the receivables ledger, credit notes,
    loyalty, store credit, the clinical record and the audit ledger) and are shaped like the
    shared timeline contract, so this becomes one source of that reader rather than a second
    history beside it. See services/customer_timeline for what that contract still needs.

    An erased subject is refused: the timeline is the purchase history by another route, and
    the erasure promise is that the history stops being readable.
    """
    customer = await svc.get_customer(session, customer_id)
    if customer.subject.is_anonymised:
        raise ApiError(
            ErrorCode.CUSTOMER_ERASED,
            409,
            message="This person's data was erased; there is no history to read.",
        )
    return success_envelope(
        await timeline.for_customer(
            session,
            customer.id,
            allowed_branch_ids=scope,
            since=since,
            until=until,
            actions=actions,
            limit=limit,
            offset=offset,
        )
    )


@router.post("/customers/{customer_id}/clinical", response_model=ClinicalFlagOut)
async def add_clinical_flag(
    customer_id: uuid.UUID,
    body: ClinicalFlagIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _edit,
) -> dict[str, object]:
    enforce_csrf(request)
    customer = await svc.get_customer(session, customer_id)
    # A GLOBAL USER HAS NO SCOPE, NOT AN EMPTY ONE. `request_scope` answers None for the owner
    # and for a super_admin, and treating that as "no branch" refused the owner a write on a
    # device that has exactly one branch. The flag is branch-scoped data, so it needs a branch:
    # the owner's own scope is every active branch, and the first one is where a counter
    # records it. A user with no membership at all still gets the named refusal.
    if scope is None:
        branch_id = (
            await session.execute(
                select(Branch.id)
                .where(Branch.is_deleted.is_(False), Branch.is_active.is_(True))
                .order_by(Branch.created_at, Branch.id)
                .limit(1)
            )
        ).scalar_one_or_none()
        if branch_id is None:
            raise branch_access.no_branch_error(actor)
    else:
        if not scope:
            raise branch_access.no_branch_error(actor)
        branch_id = sorted(scope)[0]
    flag = await svc.add_clinical_flag(
        session,
        actor=actor,
        customer=customer,
        branch_id=branch_id,
        kind=body.kind,
        label=body.label,
        severity=body.severity,
        note=body.note,
    )
    return success_envelope(flag)


@router.delete("/customers/{customer_id}/clinical/{flag_id}", response_model=DeletedFlagOut)
async def delete_clinical_flag(
    customer_id: uuid.UUID,
    flag_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    enforce_csrf(request)
    customer = await svc.get_customer(session, customer_id)
    await svc.delete_clinical_flag(session, actor=actor, customer=customer, flag_id=flag_id)
    return success_envelope({"deleted": True})
