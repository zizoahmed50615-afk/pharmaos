"""Branch + settings management (P1-M4).

Both are "system configuration"; mutations record the audited operation
`settings.changed` (the one AUDITED_OPERATIONS entry that covers config), with
metadata naming the entity and the changed fields. Branch currency/country
changes are configuration too, so they map to the same audited event.

No self-lockout concerns here; the settings.edit permission (super_admin) already
gates all mutations at the router.
"""

import re
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Branch, Country, Currency, Settings, TaxProfile, User
from pharmaos_api.services import audit_service
from pharmaos_api.validation_text import normalize_tax_registration_no

_PAPER_SIZES = {"80mm", "A4", "A5"}
ETA_SYSTEM = "eta_ereceipt"


def require_eta_enrollment_fields(
    *, tax_registration_no: str | None, show_qr_code: bool, require_qr: bool = True
) -> str:
    """Validate the two branch fields required before ETA enrollment or issue.

    `require_qr` is True for ENROLLMENT, where switching the QR on is part of the setup, and False
    where the question is whether a document can be ISSUED: the QR is rendered from the accepted
    document at print time, so a print preference cannot be a condition of the submission.
    """
    normalized = normalize_tax_registration_no(tax_registration_no)
    if normalized is None:
        raise ApiError(ErrorCode.TAX_REGISTRATION_INVALID, 422)
    if require_qr and not show_qr_code:
        raise ApiError(ErrorCode.ETA_QR_REQUIRED, 422)
    return normalized


def _eta_seller_settings(
    branch_settings: object | None,
    *,
    country_code: str | None,
    overrides: dict[str, Any] | None = None,
) -> object:
    """Pass the branch values and country fallback to the ETA seller-block checker."""
    from types import SimpleNamespace

    fields = (
        "pharmacy_name",
        "tax_registration_no",
        "eta_branch_code",
        "eta_activity_code",
        "eta_address_country",
        "eta_address_governate",
        "eta_address_region_city",
        "eta_address_street",
        "eta_address_building_number",
    )
    # A key PRESENT in `overrides` wins even when its value is None: a null in the request
    # means the manager cleared that field, so this check has to see the state the row is
    # about to be in. Reading the stored value instead would let an enrolled branch be
    # emptied of the seller field the authority requires and pass on the value it is
    # losing. An absent key still falls back to what is stored.
    values = {
        name: (
            overrides[name]
            if overrides is not None and name in overrides
            else getattr(branch_settings, name, None)
        )
        for name in fields
    }
    values["country_code"] = country_code or getattr(branch_settings, "country_code", None)
    return SimpleNamespace(**values)


def eta_submission_gaps(
    branch_settings: object | None,
    *,
    country_code: str | None,
    branch_name: str,
    overrides: dict[str, Any] | None = None,
) -> list[str]:
    """Everything still missing before this branch can issue an ETA e-receipt, by name.

    THE ONE DEFINITION OF "READY". Two callers ask the question and they need different answers:
    the enrollment save path refuses, and the till's readiness notice reports. They must not each
    carry their own copy of the checks - a second copy drifts, and the copy that drifts is the one
    the user is looking at. So the checks live here, `require_eta_submission_available` raises with
    this list, and `GET /api/v1/pos/ereceipt-readiness` returns it.

    Each entry names the settings column and the ETA field it feeds, so the answer says both what
    to fill in and where the authority expects it. An empty list means the branch can issue.
    """
    from pharmaos_api.config import get_settings
    from pharmaos_api.security import keystore
    from pharmaos_api.services.compliance import ereceipt_service, eta_adapter, eta_provisioning

    provisioning = eta_provisioning.checklist(get_settings(), read_secret=keystore.get_secret)
    gaps = list(provisioning["missing"])
    seller_settings = _eta_seller_settings(
        branch_settings, country_code=country_code, overrides=overrides
    )
    seller_missing = eta_adapter.seller_block_missing(
        seller_settings, device_serial=ereceipt_service.installation_device_id()
    )
    gaps.extend(f"seller block, branch {branch_name}: {item}" for item in seller_missing)
    if not provisioning["complete"] and not gaps:
        # The checklist said "not complete" and named nothing. Rare, but it must not read as ready.
        gaps.append("ETA provisioning is incomplete and the checklist named no missing item")
    return gaps


def require_eta_submission_available(
    branch_settings: object | None,
    *,
    country_code: str | None,
    branch_name: str,
    overrides: dict[str, Any] | None = None,
) -> None:
    """Refuse enrollment unless the provisioning and seller-block checks are complete.

    The message is unchanged in shape: the same sentence, then every missing item named. The list
    itself comes from eta_submission_gaps so the refusal and the till's notice cannot disagree.
    """
    gaps = eta_submission_gaps(
        branch_settings, country_code=country_code, branch_name=branch_name, overrides=overrides
    )
    if not gaps:
        return
    raise ApiError(
        ErrorCode.ETA_SUBMISSION_UNAVAILABLE,
        422,
        message=(
            "ETA e-receipt cannot be enabled for this branch until its setup is complete. "
            "Complete the listed items, then retry. Missing: " + "; ".join(gaps)
        ),
    )


# --------------------------- branches ---------------------------


async def list_branches(session: AsyncSession) -> list[Branch]:
    return list(
        (
            await session.execute(
                select(Branch)
                .where(Branch.is_deleted.is_(False))
                .order_by(Branch.created_at, Branch.id)
            )
        )
        .scalars()
        .all()
    )


async def get_branch(session: AsyncSession, branch_id: uuid.UUID) -> Branch:
    branch = (
        await session.execute(
            select(Branch).where(Branch.id == branch_id, Branch.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if branch is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Branch not found.")
    return branch


async def _currency_exists(session: AsyncSession, code: str) -> bool:
    return (
        await session.execute(select(Currency.code).where(Currency.code == code))
    ).scalar_one_or_none() is not None


async def create_branch(
    session: AsyncSession,
    *,
    actor: User,
    name: str,
    country_code: str = "EG",
    currency_code: str = "EGP",
) -> Branch:
    branch = Branch(
        name=name.strip(),
        country_code=country_code.strip().upper(),
        currency_code=currency_code.strip().upper(),
    )
    branch.created_by = actor.id
    branch.updated_by = actor.id
    session.add(branch)
    await audit_service.record(
        session,
        AuditAction.SETTINGS_CHANGED,
        actor=actor,
        entity_type="branch",
        entity_id=branch.id,
        metadata={"action": "created", "name": branch.name},
    )
    await session.flush()
    await session.refresh(branch)
    return branch


async def update_branch(
    session: AsyncSession,
    *,
    actor: User,
    branch: Branch,
    name: str | None = None,
    country_code: str | None = None,
    currency_code: str | None = None,
    is_active: bool | None = None,
) -> Branch:
    changed: list[str] = []
    if name is not None and name != branch.name:
        branch.name = name
        changed.append("name")
    if country_code is not None and country_code != branch.country_code:
        exists = (
            await session.execute(select(Country.code).where(Country.code == country_code))
        ).scalar_one_or_none()
        if exists is None:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown country.")
        branch.country_code = country_code
        changed.append("country_code")
    if currency_code is not None and currency_code != branch.currency_code:
        if not await _currency_exists(session, currency_code):
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown currency.")
        branch.currency_code = currency_code
        changed.append("currency_code")
    if is_active is not None and is_active != branch.is_active:
        branch.is_active = is_active
        changed.append("is_active")

    if not changed:
        return branch

    branch.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.SETTINGS_CHANGED,
        actor=actor,
        entity_type="branch",
        entity_id=branch.id,
        metadata={"entity": "branch", "fields": changed},
    )
    await session.flush()
    await session.refresh(branch)
    return branch


# --------------------------- settings ---------------------------

_SETTINGS_FIELDS = (
    "pharmacy_name",
    "pharmacy_logo",
    "license_number",
    "address",
    "phone",
    "tax_registration_no",
    "eta_enrolled",
    # The ETA seller block. Listed here because this tuple is the only place a settings value is
    # written: a column missing from it is accepted by the request model, validated, and then
    # dropped on the floor, which is exactly what happened to these seven until 17 December.
    "eta_branch_code",
    "eta_activity_code",
    "eta_address_country",
    "eta_address_governate",
    "eta_address_region_city",
    "eta_address_street",
    "eta_address_building_number",
    # 20261224000200: the EDA track & trace location code. In this tuple or the settings form
    # accepts it, validates it, and drops it on the floor — the failure this comment already
    # records for the seven ETA fields above.
    "eda_location_code",
    "return_policy",
    "thank_you_message",
    "paper_size",
    "show_pharmacist_signature",
    "show_qr_code",
    "max_discount_percent",
    # 20261222120000: the owner's below-cost policy. In this tuple or it is accepted by the form,
    # validated, and dropped - the failure the comment above records for seven other fields.
    "refuse_sales_below_cost",
)


#: The identity a receipt carries, column by column. One list, so the snapshot written at issue and
#: the values the paper prints cannot drift apart by a field someone forgot to add on one side.
ISSUER_IDENTITY_FIELDS = (
    "pharmacy_name",
    "address",
    "phone",
    "license_number",
    "tax_registration_no",
    "return_policy",
    "thank_you_message",
)


def issuer_identity(settings: Settings | None) -> dict[str, str | None] | None:
    """The branch's identity AS IT STANDS NOW, frozen onto a document at the moment it is issued.

    Written by the sale (20261229000600) and read by every later reprint, so the paper a customer
    walks out with and the paper the till prints from the same sale three months later say the same
    thing. None when the branch has no settings row at all: a snapshot of nothing is not a snapshot,
    and the print path falls back to the live row exactly as it did before the column existed.
    """
    if settings is None:
        return None
    # EXPLICIT ATTRIBUTES, NOT getattr(..., None): a renamed column must raise here rather than
    # freeze a null into a document that outlives the rename.
    return {
        "pharmacy_name": settings.pharmacy_name,
        "address": settings.address,
        "phone": settings.phone,
        "license_number": settings.license_number,
        "tax_registration_no": settings.tax_registration_no,
        "return_policy": settings.return_policy,
        "thank_you_message": settings.thank_you_message,
    }


async def get_settings(session: AsyncSession, branch_id: uuid.UUID) -> Settings | None:
    return (
        await session.execute(
            select(Settings).where(Settings.branch_id == branch_id, Settings.is_deleted.is_(False))
        )
    ).scalar_one_or_none()


def _validate_settings(values: dict[str, Any]) -> None:
    paper = values.get("paper_size")
    if paper is not None and paper not in _PAPER_SIZES:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Invalid paper size.")
    discount = values.get("max_discount_percent")
    if discount is not None and not (Decimal(0) <= Decimal(str(discount)) <= Decimal(100)):
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Discount must be 0..100.")


def _validate_eta_address_country(
    values: dict[str, Any], *, branch_country_code: str | None
) -> None:
    """An Egyptian branch's seller address country must be EG, because ETA says so.

    Source: receipt v1.2, branchAddress.country - "Must be EG for internal business issuers". The
    request model can only check the shape of the code (two letters, ISO 3166); whether the branch
    may name a country other than its own is a fact about the branch, which is why the check lives
    here. A branch outside Egypt keeps whatever code its own registration carries, because this
    product's tax profile decides that case, not this function.
    """
    country = values.get("eta_address_country")
    if country is None:
        return
    if (branch_country_code or "").upper() != "EG":
        return
    if str(country).upper() != "EG":
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                "The seller address country must be EG: ETA issues receipts for Egyptian taxpayers "
                "only, and it rejects a document whose branch address names another country."
            ),
        )


#: The index that makes one location code one site (20261224000200_eptts_location_code.sql).
EDA_LOCATION_CODE_INDEX = "uq_settings_eda_location_code"


def _refused_by_eda_location_code_index(exc: IntegrityError) -> bool:
    """Whether this flush was refused by the location-code index, and not by something else.

    A settings save can collide on more than one constraint — `uq_settings_branch` refuses a second
    row for the same branch — so a bare `except IntegrityError` would answer a duplicate-branch
    race with a sentence about EPTTS site codes. The check reads the constraint name Postgres puts
    in the error (asyncpg exposes it as `constraint_name`, and it is also in the message), and
    answers False when it cannot tell: an honest 500 beats a confident wrong explanation.
    """
    orig = getattr(exc, "orig", None)
    name = getattr(orig, "constraint_name", None)
    if name is None:
        name = getattr(getattr(orig, "diag", None), "constraint_name", None)
    if name:
        return str(name) == EDA_LOCATION_CODE_INDEX
    return EDA_LOCATION_CODE_INDEX in str(orig if orig is not None else exc)


async def upsert_settings(
    session: AsyncSession, *, actor: User, branch_id: uuid.UUID, values: dict[str, Any]
) -> Settings:
    """Create or update the branch's settings row. Audits settings.changed."""
    branch = await get_branch(session, branch_id)  # ensure branch exists
    _validate_settings(values)
    _validate_eta_address_country(values, branch_country_code=branch.country_code)

    settings = await get_settings(session, branch_id)
    is_new = settings is None
    effective_eta_enrolled = bool(
        values.get("eta_enrolled", settings.eta_enrolled if settings is not None else False)
    )
    if effective_eta_enrolled:
        require_eta_enrollment_fields(
            tax_registration_no=values.get(
                "tax_registration_no",
                settings.tax_registration_no if settings is not None else None,
            ),
            show_qr_code=bool(
                values.get("show_qr_code", settings.show_qr_code if settings is not None else False)
            ),
        )
        profile = await get_tax_profile(session, branch_id)
        if profile is None or profile.einvoice_system != ETA_SYSTEM:
            raise ApiError(ErrorCode.ETA_SYSTEM_UNAVAILABLE, 422)
        require_eta_submission_available(
            settings,
            country_code=branch.country_code,
            branch_name=branch.name,
            overrides=values,
        )

    if settings is None:
        if not values.get("pharmacy_name"):
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="pharmacy_name is required.")
        settings = Settings(
            branch_id=branch_id, pharmacy_name=values["pharmacy_name"], created_by=actor.id
        )
        session.add(settings)

    changed: list[str] = []
    for field in _SETTINGS_FIELDS:
        if field not in values:
            # Absent from the request: this is a partial update, and untouched means
            # untouched. The route sends only the keys the request carried, so a field
            # that is not here was not mentioned.
            continue
        new_value = values[field]
        if new_value is None and not Settings.__table__.columns[field].nullable:
            # An explicit null on a column that cannot hold one is a request the product
            # cannot honour. The request model refuses it first for every field typed
            # non-optional; this is the guard that stops a future column from turning
            # that mistake into a 500 from the database.
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message=f"{field} cannot be cleared.")
        # THE DATABASE HAS THE LAST WORD AND IT SHOULD NOT HAVE TO SPEAK. 20261224000200 puts a
        # CHECK on this column (13 digits), and without this guard a manager typing a 12-digit code
        # met an IntegrityError from the flush rather than a sentence. The lane's own test asserted
        # the ApiError; on this tree it got the constraint violation instead, which is how this gap
        # was found. Refusing here does not weaken the CHECK - it makes the same refusal arrive
        # with words.
        if (
            field == "eda_location_code"
            and new_value is not None
            and not re.fullmatch(r"[0-9]{13}", str(new_value))
        ):
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message="The EDA location code is 13 digits.",
            )
        if getattr(settings, field) != new_value:
            # None is an instruction, not a missing value: the manager emptied the field.
            # Every clearable column holds NULL as "not filled in yet", and the checks
            # that ask `if value` read the cleared row correctly.
            setattr(settings, field, new_value)
            changed.append(field)
    settings.updated_by = actor.id
    # A savepoint, so the one constraint a manager can hit with ordinary typing — the location code
    # already held by another branch — answers in words instead of a 500. One code identifies one
    # geographical site (20261224000200_eptts_location_code.sql), so this is a real collision, not a
    # technicality, and the person who typed it is the only one who can tell which branch it is.
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as exc:
        # Only the index that refused this write gets to put words in the manager's mouth. The
        # other way a settings flush can collide is uq_settings_branch, and telling that person
        # their site code is taken would send them to check the wrong thing entirely.
        if not _refused_by_eda_location_code_index(exc):
            raise
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                "This EPTTS location code is already registered to another branch. One code "
                "identifies one site, and two branches reporting under it would both claim the "
                "same location. Check the digits, or ask EDA which site this code belongs to."
            ),
        ) from exc

    if is_new or changed:
        await audit_service.record(
            session,
            AuditAction.SETTINGS_CHANGED,
            actor=actor,
            entity_type="settings",
            entity_id=settings.id,
            metadata={"entity": "settings", "fields": changed, "created": is_new},
        )
    await session.flush()
    await session.refresh(settings)
    return settings


async def count_branches(session: AsyncSession) -> int:
    return (await session.execute(select(func.count(Branch.id)))).scalar_one()


# --------------------------- tax profile (P2-M6) ---------------------------

_TAX_FIELDS = ("name", "vat_rate", "medicine_vat_rate", "einvoice_system")


async def get_tax_profile(session: AsyncSession, branch_id: uuid.UUID) -> TaxProfile | None:
    """The branch's effective VAT profile (via its country); None if unconfigured."""
    return (
        await session.execute(
            select(TaxProfile)
            .join(Country, Country.tax_profile_id == TaxProfile.id)
            .join(Branch, Branch.country_code == Country.code)
            .where(
                Branch.id == branch_id,
                Branch.is_deleted.is_(False),
                TaxProfile.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()


async def get_tax_profile_by_id(session: AsyncSession, profile_id: uuid.UUID) -> TaxProfile:
    profile = (
        await session.execute(
            select(TaxProfile).where(TaxProfile.id == profile_id, TaxProfile.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if profile is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Tax profile not found.")
    return profile


async def update_tax_profile(
    session: AsyncSession, *, actor: User, profile: TaxProfile, values: dict[str, Any]
) -> TaxProfile:
    """Update country VAT settings without silently orphaning enrolled branches."""
    proposed_system = values.get("einvoice_system", profile.einvoice_system)
    enrolled = (
        await session.execute(
            select(Settings, Branch.country_code, Branch.name)
            .join(Country, Branch.country_code == Country.code)
            .join(
                Settings,
                and_(Settings.branch_id == Branch.id, Settings.is_deleted.is_(False)),
            )
            .where(
                Country.tax_profile_id == profile.id,
                Branch.is_active.is_(True),
                Branch.is_deleted.is_(False),
                Settings.eta_enrolled.is_(True),
            )
        )
    ).all()
    if enrolled and proposed_system != ETA_SYSTEM:
        raise ApiError(ErrorCode.ETA_SYSTEM_UNAVAILABLE, 422)
    if enrolled:
        for branch_settings, country_code, branch_name in enrolled:
            require_eta_enrollment_fields(
                tax_registration_no=branch_settings.tax_registration_no,
                show_qr_code=bool(branch_settings.show_qr_code),
            )
            require_eta_submission_available(
                branch_settings, country_code=country_code, branch_name=branch_name
            )

    changed: list[str] = []
    for field in _TAX_FIELDS:
        if field in values and getattr(profile, field) != values[field]:
            setattr(profile, field, values[field])
            changed.append(field)
    if not changed:
        return profile
    profile.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.SETTINGS_CHANGED,
        actor=actor,
        entity_type="tax_profile",
        entity_id=profile.id,
        metadata={"entity": "tax_profile", "fields": changed},
    )
    await session.flush()
    await session.refresh(profile)
    return profile
