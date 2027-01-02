"""License endpoints: status / activate / revocation (P4 §6).

These endpoints are in the unauthenticated, unlicensed allowlist so a freshly
installed device can inspect its state, complete initial activation, and accept a
signed revocation notice. None of them can be abused by the device owner: status
is a read, activate needs a file only the issuer key can sign, and a revocation
notice needs the same key and only ever REMOVES capability.
"""

import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.config import ConfigError
from pharmaos_api.db import get_session, get_session_factory
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import ApiError, ErrorCode, success_envelope
from pharmaos_api.licensing import recovery, runtime
from pharmaos_api.licensing.activation import activate_license
from pharmaos_api.licensing.errors import LicensingError, licence_error_parts
from pharmaos_api.licensing.external_stores import default_providers
from pharmaos_api.licensing.hwid import HwidCollectionError, compute_hwid
from pharmaos_api.licensing.payload import validate_license_container
from pharmaos_api.licensing.revocation import (
    parse_revocation_notice,
    record_revocation,
    validate_revocation_container,
)
from pharmaos_api.licensing.state import evaluate_license
from pharmaos_api.licensing.vendor_key import vendor_key_ring
from pharmaos_api.models import User
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.security.keystore import KeystoreUnavailableError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/license", tags=["license"])


class LicenseStatusData(BaseModel):
    """The device's licence, as `runtime.public_view` shows it.

    This is the frozen nullability contract (P4 §6): an unlicensed device answers
    `valid_until: null`, `days_left: null` and `needs_activation: true`, and no
    signature, customer name or licence id ever leaves the authenticated surface.
    """

    status: str
    hwid: str | None
    valid_until: str | None
    days_left: int | None
    # Additive: null unless there is a licence, and the only true count once `days_left` has reached
    # 0.
    grace_until: str | None = None
    needs_activation: bool
    diagnostic: str | None
    # `runtime.public_view` has always sent these two, and the model was dropping them: the check
    # ran, the service knew the licence was running on a machine it was not issued for, and the
    # screen could not say so. `device_mismatch` is that fact. `device_mismatch_deadline` is the
    # instant it stops working, and it is null in the ordinary case - a licence on its own machine
    # has no deadline to show.
    device_mismatch: bool
    device_mismatch_deadline: str | None
    # WHEN THE CORRECTION WINDOW CLOSES, or null. `runtime.public_view` sends it and this model has
    # to declare it or FastAPI drops it - the same defect that hid `device_mismatch_deadline`. The
    # strip the window needs cannot show a deadline it never receives. Null in the ordinary case.
    clock_correction_until: str | None = None
    # WHICH KEY SIGNED THIS LICENCE. `runtime.public_view` sends it, and this model has to
    # declare it or FastAPI drops it - the same defect that hid `supplier_payments` on the
    # counter's sheet this morning. It is a kid, a public identifier the device trusts.
    signing_kid: str | None = None
    # WHICH KEY SIGNED THIS LICENCE. `runtime.public_view` sends it, and this model has to
    # declare it or FastAPI drops it - the same defect that hid `supplier_payments` on the
    # counter's sheet this morning. It is a kid, a public identifier the device trusts.


class LicenseStatusOut(BaseModel):
    success: Literal[True]
    data: LicenseStatusData


class LicenseDeviceData(BaseModel):
    """The device code, and nothing else.

    THE CODE HAS TO OUTLIVE THE READ THAT NORMALLY CARRIES IT. Every consumer of the hwid - the
    shell's recovery card, setup, settings, login, the about card - reads it from
    `GET /api/v1/license/status`, which is the endpoint whose failure produces the "could not read
    the licence" state. So the one screen a support call starts on ("open about and read me the
    code") went blank exactly when something was wrong, and the card could not tell "this device
    has no code" from "we could not read it".

    A narrower read is what lets it answer: this route reads the in-memory snapshot and nothing
    else - no session, no database, no live correction - so a database that cannot be read, or a
    status read that fails for any reason other than the licence itself, leaves this one answering.
    That is why it carries no licence state, no dates and no payload: every field added here is a
    new way for the read to fail, and the code is the only thing a support call needs.
    """

    hwid: str | None


class LicenseDeviceOut(BaseModel):
    success: Literal[True]
    data: LicenseDeviceData


def _lic_error_to_api(exc: LicensingError) -> ApiError:
    """The envelope, built by licensing.errors so the words can be tested without a running app."""
    code, status_code, message, details = licence_error_parts(exc)
    return ApiError(code, status_code, message=message, details=details)


@router.get("/status", response_model=LicenseStatusOut)
async def license_status(
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, Any]:
    """Inspect current device license status (P4 §6).

    The answer is the runtime snapshot corrected by the licence row's tamper flag. The
    snapshot is written at boot and on activation only, so on its own it can report a
    flagged device as active for the life of the process; the row is live. The gate and
    the tamper screen must agree about one fact, and this is where they are made to.
    """
    state = runtime.get_state()
    if state is None:
        raise ApiError(ErrorCode.LICENSE_STATE_ERROR, 503)
    return success_envelope(runtime.public_view(await recovery.live_view(session, state)))


@router.get("/device", response_model=LicenseDeviceOut)
async def license_device() -> dict[str, Any]:
    """The device code alone, so a failed status read cannot take it down (P4 §6).

    Deliberately NOT `license_status`: no `Depends(get_session)`, so no database connection is
    opened for a fact the process already holds, and `recovery.live_view` is not consulted because
    the correction it applies only ever rewrites the status, never the hwid. A device that cannot
    read its licence can still read its own code, which is what the pharmacy reads out to get
    support.

    It is allowlisted exactly where `/status` is - the recovery allowlist before any locked-state
    branch, the unlicensed branch, and the tamper confinement list - because it exists for the
    states in which `/status` is the thing that failed.
    """
    state = runtime.get_state()
    if state is None:
        raise ApiError(ErrorCode.LICENSE_STATE_ERROR, 503)
    return success_envelope({"hwid": state.hwid})


@router.post("/activate", response_model=LicenseStatusOut)
async def license_activate(request: Request) -> dict[str, Any]:
    """Activate or update license using a raw .license container (P4 §6)."""
    body = await request.body()
    if not body:
        raise ApiError(ErrorCode.LICENSE_INVALID_SIGNATURE, 400)

    # THE FILE IS JUDGED BEFORE THE MACHINE IS ASKED ANYTHING. A body that cannot be a licence is
    # refused as
    # E-LIC-003 here, before the hardware identity is collected: on a machine with no OS keyring
    # that collection
    # raises 503, and a junk body was therefore answered "keystore unavailable" instead of "this is
    # not a
    # licence". The customer reads the first as their device being broken.
    try:
        validate_license_container(body)
    except LicensingError as exc:
        raise _lic_error_to_api(exc) from exc

    # One key set, addressed by kid: a build trusting both the retiring and the
    # incoming key activates a licence signed by either. A kid the build does not
    # trust is refused as unknown_kid, not as a corrupt file.
    try:
        key_ring = vendor_key_ring()
    except Exception as exc:
        raise ApiError(ErrorCode.LICENSE_STATE_ERROR, 503) from exc

    # Collected once, outside the activation try: if the device cannot read its
    # own hardware identity the answer is "we could not check", not "this
    # licence belongs to another device". A mismatch would be a wrong accusation
    # against the customer, and the collector failure is our bug.
    # A DEVICE WHOSE COLLECTOR FAILED CAN STILL ACTIVATE (27 Dec 2026, audit N3). Refusing here was
    # a lockout with no route: 503 E-LIC-011 told a new pharmacy "Windows PowerShell could not be
    # found - contact support", and support had nothing to run. compute_hwid raises for reasons that
    # are ordinary on a paid install - an antivirus blocking PowerShell, WMI stopped, a virtualised
    # board - and none of them say anything about the licence file the customer holds.
    #
    # The activation below binds the device to the identity THE SIGNED FILE NAMES and records that
    # the binding was not verified on this machine, so the status surface says so. The file's
    # signature, expiry, revocation and clock high-water checks are untouched: this adds no way to
    # run on a forged file, only a way for an unverified-but-genuine one to sell.
    machine_hwid: str | None = None
    hwid_unavailable = False
    try:
        machine_hwid = compute_hwid()
    except HwidCollectionError:
        logger.exception("licence activation: the device hardware identity is unavailable")
        hwid_unavailable = True

    try:
        result = await activate_license(
            get_session_factory(),
            license_file=body,
            keys=key_ring,
            external_providers=default_providers(),
            hwid=machine_hwid,
            hwid_unavailable=hwid_unavailable,
        )
    except LicensingError as exc:
        raise _lic_error_to_api(exc) from exc
    except (ConfigError, KeystoreUnavailableError) as exc:
        # Do not turn a missing device secret into an opaque ASGI 500. The
        # license file cannot repair the DB keystore by itself.
        raise ApiError(
            ErrorCode.LICENSE_KEYSTORE_UNAVAILABLE,
            503,
        ) from exc

    return success_envelope(runtime.public_view(result.runtime))


@router.post("/revocation", response_model=LicenseStatusOut)
async def license_revocation(request: Request) -> dict[str, Any]:
    """Apply a vendor-signed revocation notice for this device's licence.

    The offline answer to a refund: the owner signs a small notice with the
    issuer key and sends it like a licence file. The device records it, then
    re-evaluates, so the status flips to `revoked` (read-only) immediately
    instead of at the next boot. Re-importing the same notice is a no-op, and a
    NEW licence id is unaffected — that is the way back.
    """
    body = await request.body()
    if not body:
        raise ApiError(ErrorCode.LICENSE_INVALID_SIGNATURE, 400)

    # THE NOTICE IS JUDGED BEFORE THE MACHINE IS ASKED ANYTHING, for the same reason as activate: a
    # junk body was
    # answered 503 "keystore unavailable" from the hardware-identity collection, when the honest
    # answer is 400
    # "this is not a revocation notice".
    try:
        validate_revocation_container(body)
    except LicensingError as exc:
        raise _lic_error_to_api(exc) from exc

    try:
        key_ring = vendor_key_ring()
        notice = parse_revocation_notice(body, keys=key_ring)
    except LicensingError as exc:
        raise _lic_error_to_api(exc) from exc
    except (ConfigError, KeystoreUnavailableError) as exc:
        raise ApiError(ErrorCode.LICENSE_KEYSTORE_UNAVAILABLE, 503) from exc

    # One collection for both uses: two calls could disagree if the collector
    # degraded between them, and the notice would then be recorded against a
    # device the evaluation never saw.
    try:
        machine_hwid = compute_hwid()
    except HwidCollectionError as exc:
        raise ApiError(ErrorCode.LICENSE_HWID_UNAVAILABLE, 503) from exc

    try:
        session_factory = get_session_factory()
        await record_revocation(session_factory, notice, machine_hwid=machine_hwid)
        outcome = await evaluate_license(
            session_factory,
            keys=key_ring,
            external_providers=default_providers(),
            hwid=machine_hwid,
        )
    except LicensingError as exc:
        raise _lic_error_to_api(exc) from exc
    except (ConfigError, KeystoreUnavailableError) as exc:
        raise ApiError(ErrorCode.LICENSE_KEYSTORE_UNAVAILABLE, 503) from exc

    return success_envelope(runtime.public_view(outcome.runtime))


# --------------------------------------------------------------------------- #
# Tamper recovery: a person's act, with their password and their reason
# (20261218000400). Deliberately NOT in the unauthenticated allowlist below: a
# locked device may reach it, but only a signed-in user with their own password
# can use it.
# --------------------------------------------------------------------------- #

_licence_admin = Depends(require_permission("settings.edit"))


class TamperClearIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=500)


class AcceptDamagedHistoryIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=500)
    # the first bad entry the refusal showed, typed back: what is accepted is what was shown
    confirm_first_bad_seq: int = Field(ge=0)


class AcceptRestoredHistoryIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=500)
    # the head the refusal showed that the stored record claims, typed back
    confirm_store_head_seq: int = Field(ge=0)


class TamperStateData(BaseModel):
    """What the recovery screen says before anyone tries: is the device flagged, and is
    the clock still holding the clearance.

    `waiting_until` is null both when nothing is holding it and when the hold has passed,
    which is the same answer to the only question the screen asks.
    """

    tampered: bool
    waiting_until: str | None
    cleared_at: str | None
    reason: str | None
    # WHY the flag stands, in the same words a refused clear uses, so the screen can say it on
    # load instead of after a person presses a button and is refused. A reinstalling customer
    # meets this block before they have pressed anything; the explanation used to arrive only on
    # the first refusal, which is the moment they are already being told no.
    cause: str | None = None
    stores: list[str] = []
    first_bad_seq: int | None = None
    failure: str | None = None
    claimed_head_seq: int | None = None
    db_head_seq: int | None = None
    can_accept: bool | None = None


class TamperClearedData(BaseModel):
    """The result of clearing the flag: what changed, by whom, and why."""

    cleared: bool
    cleared_at: str
    cleared_by: str
    reason: str
    status: str


class TamperClearanceData(BaseModel):
    """One clearance read back out of the audit log.

    `by_username` is null when the account that did it has since been deleted; the
    clearance still happened and its id is kept beside it.
    """

    at: str
    by_username: str | None
    by_user_id: str | None
    reason: str | None
    previous_status: str | None


class TamperHistoryData(BaseModel):
    """Every clearance of this device's flag, newest first, with the machine it names."""

    hwid: str | None
    count: int
    clearances: list[TamperClearanceData]


class TamperStateOut(BaseModel):
    success: Literal[True]
    data: TamperStateData


class TamperClearedOut(BaseModel):
    success: Literal[True]
    data: TamperClearedData


class TamperHistoryOut(BaseModel):
    success: Literal[True]
    data: TamperHistoryData


class DamagedHistoryAcceptedData(BaseModel):
    """What was accepted, and where verification resumes from.

    `failure` is the kind the chain reported, a field rather than a sentence: the row that
    records the acceptance stores the same value, and a reader compares two fields instead
    of parsing two messages.
    """

    accepted: bool
    first_bad_seq: int
    failure: str
    accepted_seq_from: int
    accepted_seq_to: int
    verified_from_seq: int


class DamagedHistoryAcceptedOut(BaseModel):
    success: Literal[True]
    data: DamagedHistoryAcceptedData


class RestoredHistoryAcceptedData(BaseModel):
    """Which stores were resealed, the head each claimed, and the head the database has.

    `entries_not_in_database` is the size of what the restore discarded, stated so nobody
    has to subtract two numbers to find out.
    """

    accepted: bool
    stores: list[str]
    claimed_head_seq: int
    database_head_seq: int
    entries_not_in_database: int


class AcceptRestoredMirrorIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=500)
    # the two marks the screen showed, typed back
    confirm_mirror_mark: str = Field(min_length=1, max_length=64)
    confirm_database_mark: str | None = Field(default=None, max_length=64)


class RestoredMirrorAcceptedData(BaseModel):
    """The restore, as accepted: the mark the file held, the mark the database held, and
    the effective mark both now agree on."""

    mirror_mark: str
    database_mark: str | None
    effective_mark: str


class RestoredMirrorAcceptedOut(BaseModel):
    success: Literal[True]
    data: RestoredMirrorAcceptedData


class RestoredHistoryAcceptedOut(BaseModel):
    success: Literal[True]
    data: RestoredHistoryAcceptedData


@router.get("/tamper", response_model=TamperStateOut)
async def tamper_state(
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _licence_admin,
) -> dict[str, object]:
    """Is this device flagged, and if the clock is holding the clearance, until when."""
    return success_envelope(await recovery.tamper_state(session))


@router.get("/tamper/history", response_model=TamperHistoryOut)
async def tamper_history(
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _licence_admin,
) -> dict[str, object]:
    """Who cleared this device's flag, when and why - read from the audit log."""
    return success_envelope(await recovery.clearance_history(session))


@router.post("/tamper/accept-damaged-history", response_model=DamagedHistoryAcceptedOut)
async def accept_damaged_history(
    body: AcceptDamagedHistoryIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _licence_admin,
) -> dict[str, object]:
    """Accept a licence history that fails verification, as its own recorded act. Does
    not clear the flag; clear it afterwards."""
    enforce_csrf(request)
    return success_envelope(
        await recovery.accept_damaged_history(
            session,
            actor=actor,
            password=body.password,
            reason=body.reason,
            confirm_first_bad_seq=body.confirm_first_bad_seq,
        )
    )


@router.post("/tamper/accept-restored-history", response_model=RestoredHistoryAcceptedOut)
async def accept_restored_history(
    body: AcceptRestoredHistoryIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _licence_admin,
) -> dict[str, object]:
    """Accept that the database is behind the stored licence records (a restored older
    backup) and reseal them to it, as its own recorded act. Does not clear the flag."""
    enforce_csrf(request)
    return success_envelope(
        await recovery.accept_restored_history(
            session,
            actor=actor,
            password=body.password,
            reason=body.reason,
            confirm_store_head_seq=body.confirm_store_head_seq,
        )
    )


@router.post("/tamper/accept-restored-mirror", response_model=RestoredMirrorAcceptedOut)
async def accept_restored_mirror(
    body: AcceptRestoredMirrorIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _licence_admin,
) -> dict[str, object]:
    """Accept a restore the high-water mirror detected, without a new licence file.

    The mirror survives a restore by design, so after restoring an older backup it is ahead
    of the database and the boot reports a detected restore. This is the act that puts it
    on the record - the caller's own password, a written reason, and both marks typed back.
    """
    enforce_csrf(request)
    return success_envelope(
        await recovery.accept_restored_mirror(
            session,
            actor=actor,
            password=body.password,
            reason=body.reason,
            confirm_mirror_mark=body.confirm_mirror_mark,
            confirm_database_mark=body.confirm_database_mark,
        )
    )


@router.post("/tamper/clear", response_model=TamperClearedOut)
async def clear_tamper(
    body: TamperClearIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _licence_admin,
) -> dict[str, object]:
    """Clear the flag. Needs the caller's own password, a reason, and a clock that has
    caught up with the high-water mark - each of which fails closed."""
    enforce_csrf(request)
    return success_envelope(
        await recovery.clear_tamper(
            session, actor=actor, password=body.password, reason=body.reason
        )
    )
