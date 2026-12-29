"""Branch & settings endpoints (P1-M4).

Reads require `settings.view` (super_admin + branch_manager); mutations require
`settings.edit` (super_admin). Mutations enforce CSRF and audit settings.changed.
"""

import uuid
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.branch_access import is_global, request_scope
from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import ApiError, ErrorCode, success_envelope
from pharmaos_api.models import Branch, Settings, TaxProfile, User
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import config_service as svc
from pharmaos_api.validation_text import (
    CODE_LIST_FORMAT,
    GLN_FORMAT,
    TAX_REGISTRATION_FORMAT,
    normalize_digits,
    normalize_gln,
    normalize_tax_registration_no,
    printable_text,
)

router = APIRouter(prefix="/api/v1", tags=["config"])

_view = Depends(require_permission("settings.view"))
_edit = Depends(require_permission("settings.edit"))


def _branch(b: Branch) -> dict[str, object]:
    return {
        "id": str(b.id),
        "name": b.name,
        "country_code": b.country_code,
        "currency_code": b.currency_code,
        "is_active": b.is_active,
    }


def _settings(s: Settings) -> dict[str, object]:
    return {
        "id": str(s.id),
        "branch_id": str(s.branch_id),
        "pharmacy_name": s.pharmacy_name,
        "pharmacy_logo": s.pharmacy_logo,
        "license_number": s.license_number,
        "address": s.address,
        "phone": s.phone,
        "tax_registration_no": s.tax_registration_no,
        "eta_enrolled": s.eta_enrolled,
        # The seller block the manager fills in. Returned so the settings screen can show what it
        # saved: a PUT that accepts a value and a GET that does not return it is the shape that let
        # these seven columns be writable in the request and unreadable in the answer.
        "eta_branch_code": s.eta_branch_code,
        "eta_activity_code": s.eta_activity_code,
        "eta_address_country": s.eta_address_country,
        "eta_address_governate": s.eta_address_governate,
        "eta_address_region_city": s.eta_address_region_city,
        "eta_address_street": s.eta_address_street,
        "eta_address_building_number": s.eta_address_building_number,
        # Returned for the same reason as the seller block above: a PUT that accepts a value and a
        # GET that does not return it is how seven columns became writable and unreadable.
        "eda_location_code": s.eda_location_code,
        "return_policy": s.return_policy,
        "thank_you_message": s.thank_you_message,
        "paper_size": s.paper_size,
        "show_pharmacist_signature": s.show_pharmacist_signature,
        "show_qr_code": s.show_qr_code,
        "max_discount_percent": float(s.max_discount_percent),
        "refuse_sales_below_cost": s.refuse_sales_below_cost,
    }


def _tax_profile(tp: TaxProfile) -> dict[str, object]:
    return {
        "id": str(tp.id),
        "name": tp.name,
        "vat_rate": float(tp.vat_rate),
        "medicine_vat_rate": (
            float(tp.medicine_vat_rate) if tp.medicine_vat_rate is not None else None
        ),
        "einvoice_system": tp.einvoice_system,
    }


class UpdateBranchIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    currency_code: str | None = Field(default=None, min_length=3, max_length=3)
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def _branch_name_is_printed(cls, value: str | None) -> str | None:
        """The branch label heads every receipt from that branch."""
        return printable_text(value)


class SettingsIn(BaseModel):
    pharmacy_name: str = Field(min_length=1, max_length=255)
    pharmacy_logo: str | None = Field(default=None, max_length=500)
    license_number: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=500)
    phone: str | None = Field(default=None, max_length=32)
    tax_registration_no: str | None = Field(default=None, max_length=50)
    eta_enrolled: bool = False
    # The ETA seller block. The lengths are the authority's own maxima for these fields
    # (receipt v1.2, seller and branchAddress), not round numbers: a value the authority would
    # reject for its length is refused here, while the manager is looking at the form. Blank is
    # None rather than "", because the column's NULL is this product's "not filled in yet" and an
    # empty string would read as filled in to every check that asks `if value`.
    eta_branch_code: str | None = Field(default=None, max_length=50)
    eta_activity_code: str | None = Field(default=None, max_length=10)
    eta_address_country: str | None = Field(default=None, max_length=2)
    eta_address_governate: str | None = Field(default=None, max_length=100)
    eta_address_region_city: str | None = Field(default=None, max_length=100)
    eta_address_street: str | None = Field(default=None, max_length=200)
    eta_address_building_number: str | None = Field(default=None, max_length=100)
    # The EPTTS location code — the site's GLN. The length is checked by the validator below, not by
    # this bound: a 14-digit paste has to reach the validator, or the manager is answered with
    # pydantic's "at most 13 characters" — a sentence that states the number and not where the code
    # comes from. This bound only stops a body that is not a code at all. Blank is None, because the
    # column's NULL is this product's "not registered yet" and an empty string would read as filled
    # in to every check that asks `if value`.
    eda_location_code: str | None = Field(default=None, max_length=32)
    return_policy: str | None = None
    thank_you_message: str | None = Field(default=None, max_length=255)
    paper_size: str = Field(default="80mm", pattern="^(80mm|A4|A5)$")
    show_pharmacist_signature: bool = False
    show_qr_code: bool = False
    max_discount_percent: Decimal = Field(default=Decimal(0), ge=Decimal(0), le=Decimal(100))
    # FALSE (the default) warns the till and records the acknowledgement; TRUE refuses a
    # below-cost sale outright. The permissive default is deliberate: a branch whose owner never
    # touched this must still be able to serve the customer in front of them.
    refuse_sales_below_cost: bool = False

    @field_validator("pharmacy_name", "license_number", "phone", "tax_registration_no")
    @classmethod
    def _single_line_printed(cls, value: str | None) -> str | None:
        """These print on one line: a control character would be a command."""
        return printable_text(value)

    @field_validator(
        "eta_branch_code",
        "eta_activity_code",
        "eta_address_country",
        "eta_address_governate",
        "eta_address_region_city",
        "eta_address_street",
        "eta_address_building_number",
    )
    @classmethod
    def _eta_seller_field_is_one_printable_line(cls, value: str | None) -> str | None:
        """Every seller-block field is one line on the receipt, and it prints.

        A line break inside the branch address is the failure this refuses: the address is five
        separate fields precisely because a free-text block cannot be split reliably, and a value
        carrying its own newlines would arrive at the authority as one field with gaps in it.
        Surrounding whitespace is stripped, because the checks that follow ask `if value` and a
        value of one space would pass them while saying nothing.
        """
        if value is None:
            return None
        text = value.strip()
        if not text:
            return None
        return printable_text(text)

    @field_validator("eda_location_code")
    @classmethod
    def _eda_location_code_is_a_gln(cls, value: str | None) -> str | None:
        """The EPTTS location code is the site's 13-digit GLN, and it is the pharmacy's to supply.

        The message names where the value comes from, because this is the one field on the screen
        that a manager cannot work out for themselves: EDA defines the location code as the
        identifier of one geographical site (EDREX:GL.CIP/PPMA.001 §2), and the pharmacy obtains it
        for its site. A manager told "invalid" and nothing else has nowhere to go.

        The GS1 check digit is not checked — see validation_text.normalize_gln for why the
        authority's own sample would fail it.
        """
        if value is None:
            return None
        text = value.strip()
        if not text:
            return None
        normalized = normalize_gln(text)
        if normalized is None:
            raise PydanticCustomError(
                GLN_FORMAT,
                "The EPTTS location code is 13 digits — the GLN of this site, as it appears on the "
                "pharmacy's registration in EDA's track-and-trace system. Check the digits, and "
                "ask whoever registered the pharmacy in EPTTS if you do not have it.",
            )
        return normalized

    @field_validator("eta_activity_code")
    @classmethod
    def _eta_activity_code_is_four_digits(cls, value: str | None) -> str | None:
        """ETA's Activity Types list is four-digit codes; retail pharmacy is 4772.

        Source: sdk.invoicing.eta.gov.eg/codes/activity-types/ - every code in the list is four
        digits - and seller.activityCode is String (10) in receipt v1.2, so a longer value has no
        code it could be. A code outside the list is a document the authority rejects, and the
        manager finds out at the counter a day later unless it is refused here.
        """
        if value is None:
            return None
        digits = normalize_digits(value)
        if len(digits) != 4 or not digits.isascii() or not digits.isdigit():
            raise PydanticCustomError(
                CODE_LIST_FORMAT,
                "The activity code is four digits from ETA's activity list "
                "(a retail pharmacy is 4772).",
            )
        return digits

    @field_validator("eta_address_country")
    @classmethod
    def _eta_address_country_is_a_two_letter_code(cls, value: str | None) -> str | None:
        """branchAddress.country is an ISO 3166 two-letter code, so a country name is not one.

        Whether it may be anything other than EG is the branch's business, not this model's: the
        service checks that against the branch's own country, where that fact lives.
        """
        if value is None:
            return None
        code = value.upper()
        if len(code) != 2 or not code.isascii() or not code.isalpha():
            raise PydanticCustomError(
                CODE_LIST_FORMAT,
                "The address country is the two-letter ISO code ETA expects, such as EG.",
            )
        return code

    @field_validator("tax_registration_no")
    @classmethod
    def _tax_registration_number_has_nine_digits(cls, value: str | None) -> str | None:
        """ETA requires a 9-digit seller RIN, but an unregistered branch may be blank.

        Source: supplied compliance spec, p. 1, §1 item 1; Article 37(c), Law
        206/2020; ETA Main Calculations, rule 1 (seller.rin length must be 9 digits).
        """
        if value is None or not value.strip():
            return None
        normalized = normalize_tax_registration_no(value)
        if normalized is None:
            raise PydanticCustomError(
                TAX_REGISTRATION_FORMAT,
                "The tax registration number must be 9 digits, as shown on the tax card.",
            )
        return normalized

    @field_validator("address", "thank_you_message", "return_policy")
    @classmethod
    def _multiline_printed(cls, value: str | None) -> str | None:
        """These legitimately take several lines, so newline and tab are allowed."""
        return printable_text(value, allow_newlines=True)


class TaxProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    vat_rate: Decimal = Field(ge=Decimal(0), le=Decimal(100))
    medicine_vat_rate: Decimal | None = Field(default=None, ge=Decimal(0), le=Decimal(100))
    einvoice_system: str | None = Field(default=None, pattern="^(eta_ereceipt|zatca)$")


class CreateBranchIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    country_code: str = Field(default="EG", min_length=2, max_length=2)
    currency_code: str = Field(default="EGP", min_length=3, max_length=3)

    @field_validator("name")
    @classmethod
    def _branch_name_is_printed(cls, value: str) -> str:
        """The branch label heads every receipt from that branch."""
        return printable_text(value)  # type: ignore[return-value]


class BranchData(BaseModel):
    """A branch of the pharmacy: the four fields a screen selects and labels by."""

    id: str
    name: str
    country_code: str
    currency_code: str
    is_active: bool


class BranchSettingsData(BaseModel):
    """One branch's receipt and tax settings.

    `max_discount_percent` is a rate, so it is a number on the wire - the screen formats it
    and the form still sends a string, which is the one place a decimal survives. It is not
    money: an amount stays a string so cents cannot be lost through a float. The nullable
    fields are the ones a pharmacy can leave blank on the settings screen, and the model says
    so rather than letting a client discover it by rendering "None".
    """

    id: str
    branch_id: str
    pharmacy_name: str
    pharmacy_logo: str | None
    license_number: str | None
    address: str | None
    phone: str | None
    tax_registration_no: str | None
    eta_enrolled: bool
    # The ETA seller block: the seven fields a manager fills in so the branch can report to the Tax
    # Authority. `_settings()` has always sent them, and this model was dropping all seven, so the
    # settings screen could save a value and never show it back. Each is null until somebody enters
    # it, which is the ordinary state of a branch that has not finished its ETA enrolment.
    eta_branch_code: str | None
    eta_activity_code: str | None
    eta_address_country: str | None
    eta_address_governate: str | None
    eta_address_region_city: str | None
    eta_address_street: str | None
    eta_address_building_number: str | None
    # The EPTTS location code, null until the site is registered. Sent so the settings screen shows
    # what it saved, and so the same row answers the readiness question.
    eda_location_code: str | None
    return_policy: str | None
    thank_you_message: str | None
    paper_size: str
    show_pharmacist_signature: bool
    show_qr_code: bool
    max_discount_percent: float
    refuse_sales_below_cost: bool


class TaxProfileData(BaseModel):
    """The VAT rates a branch charges, and which e-invoice system it reports to.

    `medicine_vat_rate` is nullable because a branch can charge one rate for everything; null
    then means "the general rate applies", not zero.

    `einvoice_system` is nullable for the same kind of reason, and it used to be declared `str`
    here while the column was nullable and TaxProfileIn accepted `str | None` (line 229). That
    mismatch made a profile with no enrolment a document this API could not render: GET or PATCH
    answered 500 (ResponseValidationError) instead of 200 with null. Not-yet-enrolled is the NORMAL
    state on day one - enrolment needs EDA credentials and takes time, and the pharmacy has to run
    before that lands - so the product must be able to show it. Requiring a value here would force
    a fabricated enrolment into a legally meaningful field, which is worse than a null: the existing
    test only passed because it seeded 'eta_ereceipt' into a profile it called non-enrolled.
    """

    id: str
    name: str
    vat_rate: float
    medicine_vat_rate: float | None
    einvoice_system: str | None


class BranchOut(BaseModel):
    success: Literal[True]
    data: BranchData


class BranchListOut(BaseModel):
    success: Literal[True]
    data: list[BranchData]


class BranchSettingsOut(BaseModel):
    """`data` is null when the branch has no settings row yet - a branch is created before
    it is configured, and the screen shows defaults rather than an error."""

    success: Literal[True]
    data: BranchSettingsData | None


class TaxProfileOut(BaseModel):
    """`data` is null when no tax profile is attached to the branch yet."""

    success: Literal[True]
    data: TaxProfileData | None


class TaxProfileWrittenOut(BaseModel):
    success: Literal[True]
    data: TaxProfileData


@router.post("/branches", response_model=BranchOut)
async def create_branch(
    body: CreateBranchIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    enforce_csrf(request)
    if not is_global(actor):  # F-001: opening a new branch is an owner-level action
        raise ApiError(ErrorCode.PERMISSION_DENIED, 403)
    branch = await svc.create_branch(
        session,
        actor=actor,
        name=body.name,
        country_code=body.country_code,
        currency_code=body.currency_code,
    )
    return success_envelope(_branch(branch))


@router.get("/branches", response_model=BranchListOut)
async def list_branches(
    session: AsyncSession = Depends(get_session, scope="function"),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _view,
) -> dict[str, object]:
    branches = await svc.list_branches(session)
    if scope is not None:  # F-001: members see only their own branches
        branches = [b for b in branches if b.id in scope]
    return success_envelope([_branch(b) for b in branches])


@router.get("/branches/{branch_id}", response_model=BranchOut)
async def get_branch(
    branch_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    return success_envelope(_branch(await svc.get_branch(session, branch_id)))


@router.patch("/branches/{branch_id}", response_model=BranchOut)
async def update_branch(
    branch_id: uuid.UUID,
    body: UpdateBranchIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    enforce_csrf(request)
    branch = await svc.get_branch(session, branch_id)
    branch = await svc.update_branch(
        session,
        actor=actor,
        branch=branch,
        name=body.name,
        country_code=body.country_code,
        currency_code=body.currency_code,
        is_active=body.is_active,
    )
    return success_envelope(_branch(branch))


@router.get("/branches/{branch_id}/settings", response_model=BranchSettingsOut)
async def get_settings(
    branch_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    await svc.get_branch(session, branch_id)
    settings = await svc.get_settings(session, branch_id)
    return success_envelope(_settings(settings) if settings is not None else None)


@router.put("/branches/{branch_id}/settings", response_model=BranchSettingsOut)
async def put_settings(
    branch_id: uuid.UUID,
    body: SettingsIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    enforce_csrf(request)
    # `exclude_unset` is the whole of the null semantics, and it has to happen here: a
    # full `model_dump()` fills every omitted field with its default (None for the
    # optional ones, False for the switches), so by the time the service sees the dict
    # "the form did not send this" and "the manager cleared this" are the same thing.
    # The service cannot tell them apart and neither could any screen. Only what the
    # request carried is passed on, so an absent field is untouched and a null clears.
    settings = await svc.upsert_settings(
        session, actor=actor, branch_id=branch_id, values=body.model_dump(exclude_unset=True)
    )
    return success_envelope(_settings(settings))


@router.get("/branches/{branch_id}/tax-profile", response_model=TaxProfileOut)
async def get_tax_profile(
    branch_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """The branch's effective VAT profile (via its country); null if unconfigured."""
    await svc.get_branch(session, branch_id)
    profile = await svc.get_tax_profile(session, branch_id)
    return success_envelope(_tax_profile(profile) if profile is not None else None)


@router.patch("/tax-profiles/{profile_id}", response_model=TaxProfileWrittenOut)
async def update_tax_profile(
    profile_id: uuid.UUID,
    body: TaxProfileIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    enforce_csrf(request)
    profile = await svc.get_tax_profile_by_id(session, profile_id)
    # ABSENT IS NOT NULL. A body that carries only `name` and `vat_rate` must leave
    # `medicine_vat_rate` and `einvoice_system` alone. With a full model_dump() the two
    # optionals arrived at the service as None, absent and null were the same thing, and the
    # write loop set them to None: renaming a profile also cleared the branch's e-invoice
    # system and its medicine VAT rate, and the only thing that stopped it was a 422 that
    # fires for another reason on an enrolled branch. exclude_unset keeps the fields the
    # caller did not send out of the dict, so the service's own "keep the current value"
    # default is the one that applies. An explicit `null` still clears a nullable column,
    # because that is a caller saying so rather than a caller saying nothing.
    profile = await svc.update_tax_profile(
        session, actor=actor, profile=profile, values=body.model_dump(exclude_unset=True)
    )
    return success_envelope(_tax_profile(profile))
