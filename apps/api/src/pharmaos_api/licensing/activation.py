"""License activation (P4 §3) — the new-vs-old file rules, the key_lost
acceptance rule, and the re-seal recovery path.
 Rules (frozen):
  * A file is NEW iff its rank `(issued_at, year, number)` is strictly greater
    than the maximum rank across the DB (last `activation` event) and the
    MAC-authenticated external stores — never a single source (a crash between
    store writes must not accept an older file as new).
  * NEW ⇒ high_water := issued_at (may LOWER it — the deliberate cure for a
    forward-poisoned clock), verified_from_seq := the new activation row (the
    verification window moves past any prior damage — the ONLY way a broken
    chain is healed), tamper flag and anomaly count cleared, payload updated,
    `activation` event appended with ref = license_id.
  * OLD/matching (≤) ⇒ accepted idempotently: NO flag clearing, NO payload/
    high_water change (re-activating the same file after tampering empties
    detection of all value). The activation event is still appended — the
    NEW/OLD distinction lives in the state effects, not in the ledger.
  * issued_at > effective_now + 24h ⇒ E-LIC-003 / details.reason =
    issued_at_in_future (an owner-side clock error must not push the client's
    high-water into the future). A device with NO chain has no high-water yet —
    the raw clock is used and the rejection reads "fix the device date".
  * key_lost (missing keystore key + existing state): re-activation is accepted
    ONLY for a file with issued_at ≥ the last chain row's high_water_utc (a
    trigger-protected reference readable without the key); acceptance ROTATES
    the key and re-seals. Older files are rejected (E-LIC-008) — deleting the
    keystore entry is not a reset. Declared residual (P4 §0): a fresh,
    never-activated owner file can be used once as a reset — bounded by its own
    signed issued_at, and every issuance is in the owner's ledger.
"""

import base64
import logging
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharmaos_api.errors import ErrorCode
from pharmaos_api.licensing import chain as chain_mod
from pharmaos_api.licensing import revocation
from pharmaos_api.licensing.canonical import iso_z
from pharmaos_api.licensing.errors import LicensingError
from pharmaos_api.licensing.event import LicenseClockEventV1
from pharmaos_api.licensing.external_stores import (
    ExternalStoreProvider,
    derive_ext_key,
    read_store,
    write_store,
)
from pharmaos_api.licensing.hwid import (
    HwidMatch,
    collect_sources,
    hwid_from_sources,
    match_licence_hwid,
)
from pharmaos_api.licensing.keyring import LicenseKeyRing
from pharmaos_api.licensing.payload import (
    LicensePayloadV1,
    license_id_parts,
    parse_license_file,
)
from pharmaos_api.licensing.runtime import (
    DIAGNOSTIC_HWID_UNAVAILABLE,
    STATUS_ACTIVE,
    STATUS_CLOCK_AHEAD,
    STATUS_GRACE,
    STATUS_READ_ONLY,
    STATUS_TAMPER,
    LicenseRuntimeState,
    build_runtime_state,
    set_state,
)
from pharmaos_api.licensing.state import ROLLBACK_TOLERANCE
from pharmaos_api.models.license import LicenseState
from pharmaos_api.security.keystore import get_clock_hmac_key, set_clock_hmac_key

logger = logging.getLogger(__name__)

FUTURE_ISSUED_TOLERANCE = timedelta(hours=24)
GRACE_DAYS = 30


@dataclass(frozen=True, slots=True)
class ActivationResult:
    status: str
    runtime: LicenseRuntimeState
    license_id: str
    new_activation: bool
    key_rotated: bool
    resealed: bool
    valid_until: datetime
    grace_until: datetime


async def activate_license(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    license_file: bytes,
    keys: LicenseKeyRing | None = None,
    public_key: Any | None = None,
    accepted_kids: frozenset[str] | None = None,
    external_providers: list[ExternalStoreProvider],
    now_utc: datetime | None = None,
    hwid: str | None = None,
    hwid_unavailable: bool = False,
) -> ActivationResult:
    now = (now_utc or datetime.now(UTC)).astimezone(UTC)

    # 1) structural + signature verification (E-LIC-003 with details.reason)
    #    The key is resolved by the file's kid, so a build trusting more than one
    #    kid activates a licence signed by any of them.
    container = parse_license_file(
        license_file, keys=keys, public_key=public_key, accepted_kids=accepted_kids
    )

    # 2) expiry at activation (E-LIC-005)
    if now > container.payload.valid_until:
        raise LicensingError(ErrorCode.LICENSE_EXPIRED)

    # 3) hardware binding (E-LIC-004)
    #
    # A file issued against an identity this product used to derive still opens.
    # Every identity change so far was ours, not the customer's, and a pharmacy
    # whose licence stops working because we changed a hash has no way to see
    # that. The tier that matched is logged so support can tell "the same machine"
    # from "a different machine" without guessing.
    binding_unverified = False
    # DECLARED AS THE UNION IT IS. Three branches below assign `matched`, two of them an HwidMatch
    # and one a match_licence_hwid result that can be None - and the very next statement after the
    # chain is `if matched is None: raise`, so the None is handled explicitly. Without this line
    # mypy reads the first assignment as the variable's type and reports the later ones.
    matched: HwidMatch | None
    if hwid_unavailable:
        # THE COLLECTOR COULD NOT RUN ON THIS MACHINE, AND THAT IS NOT THE CUSTOMER'S FAULT.
        # compute_hwid raises when an antivirus blocks PowerShell, WMI is stopped, or the board is
        # virtualised - all ordinary on a paid install. Refusing here was a lockout with no route:
        # a new device answered 503 E-LIC-011 forever and the screen offered no other action.
        #
        # So the device is bound to the identity THE SIGNED FILE NAMES. The file's signature still
        # proves the vendor issued it; what cannot be established on this machine is that the file
        # was issued for it. That is recorded rather than assumed: `binding_unverified` reaches the
        # status surface as DIAGNOSTIC_HWID_UNAVAILABLE, so support sees a device whose binding was
        # never checked instead of a silent gap. Nothing else is relaxed - expiry, revocation,
        # clock high-water and the tamper flag all still run below.
        machine_hwid = container.payload.hwid
        matched = HwidMatch(0, "unverified", machine_hwid, "")
        binding_unverified = True
    elif hwid is not None:
        machine_hwid = hwid
        matched = (
            HwidMatch(1, "supplied", machine_hwid, "")
            if container.payload.hwid == machine_hwid
            else None
        )
    else:
        sources = collect_sources()
        machine_hwid = hwid_from_sources(*sources)
        matched = match_licence_hwid(container.payload.hwid, *sources)
    if matched is None:
        raise LicensingError(ErrorCode.LICENSE_DEVICE_MISMATCH)
    if matched.tier != 1:
        logger.warning(
            "licence %s matched the %s fingerprint: issued against %s, this device reports %s, "
            "disk in use: %s",
            container.payload.license_id,
            matched.label,
            container.payload.hwid,
            matched.device_hwid,
            matched.disk or "not readable",
        )

    async with session_factory() as session:
        row = (await session.execute(select(LicenseState).limit(1))).scalar_one_or_none()
        head = await chain_mod.current_head(session)

        # --- withdrawn licence: the SAME file never comes back -----------------
        # A revoked license_id is refused before any state is touched, so
        # re-importing the file the customer already has cannot undo a
        # revocation. A NEW licence id is a different licence and activates
        # normally — that is the documented way back (licensing/revocation.py).
        if await revocation.is_revoked(session, container.payload.license_id):
            raise LicensingError(ErrorCode.LICENSE_REVOKED, "license_revoked")

        # --- keystore resolution --------------------------------------------
        clock_key = get_clock_hmac_key()
        key_lost = clock_key is None and (
            head is not None or _externals_present(external_providers)
        )
        key_rotated = False
        if clock_key is None:
            if key_lost:
                # Acceptance rule: issued_at ≥ the last chain row's
                # high_water_utc (None when only external stores exist — there
                # is no older on-chain reference to lose against).
                head_high_water = head[2] if head is not None else None
                if head_high_water is not None and container.payload.issued_at < head_high_water:
                    raise LicensingError(ErrorCode.LICENSE_KEY_LOST)
                logger.warning(
                    "licensing: keystore clock key lost — rotating on activation of %s",
                    container.payload.license_id,
                )
            key_bytes = os.urandom(32)
            set_clock_hmac_key(key_bytes)
            clock_key = key_bytes
            key_rotated = key_lost

        # future-dated check against the effective clock (P4 §3)
        head_high_water = head[2] if head is not None else None
        effective_now = now if head_high_water is None else max(now, head_high_water)
        if container.payload.issued_at > effective_now + FUTURE_ISSUED_TOLERANCE:
            raise LicensingError(ErrorCode.LICENSE_INVALID_SIGNATURE, "issued_at_in_future")

        # chain verification → a broken window is healed ONLY by a new file
        verification = await chain_mod.verify_chain(
            session_factory,
            clock_key=clock_key,
            verified_from_seq=row.verified_from_seq if row is not None else None,
        )
        chain_broken = not verification.ok

        # --- new-vs-old rank: max across DB + MAC-verified externals ---------
        baseline = verification.last_activation_rank
        ext_key = derive_ext_key(clock_key)
        for provider in external_providers:
            try:
                record = read_store(provider, ext_key)
            except LicensingError:
                record = None
            rank = _record_activation_rank(record) if record else None
            if rank is not None and (baseline is None or rank > baseline):
                baseline = rank

        # A row with no stored payload is an unlicensed device, whatever the chain or
        # the external store says about this licence id. Deriving new_activation from
        # the rank alone meant re-importing the customer's own file onto an empty row
        # reported success while persisting nothing - the next boot then found no
        # payload and declared the device unlicensed.
        stored_state_ok = (
            row is not None and bool(row.payload) and bool(row.signature) and bool(row.license_id)
        )
        new_activation = (
            not stored_state_ok
            or baseline is None
            or container.payload.activation_rank() > baseline
        )

        # A FUTURE-DATED INCUMBENT PROVIDES NO RANKING FLOOR.
        # A device whose clock was wrong when it activated holds a licence whose issue date is
        # ahead of the device's own clock, and every real licence then ranks older than it: the
        # cure file is read as an old file and the device answers clock_ahead for ever, with no
        # licence the vendor can issue able to release it. Measured on the forward-clock
        # activation sequence - a permanent lockout nobody had named.
        #
        # It cannot be manufactured: signing is the vendor's, so the only way to hold a
        # future-dated licence is for the vendor to have issued it while this device's clock was
        # wrong, which is a state its owner did not choose.
        #
        # THE ANCHOR COMES FIRST AND THE RANKING SECOND. Dropping the floor must not let through a
        # file the device's own last activation refuses, so a candidate older than the trusted
        # anchor stays a non-activation and the device keeps its state. An activation that
        # happened at a forward clock is not an anchor either - it is the same trap one level up.
        # The band is the same 24 hours activation already allows for a file issued ahead of this
        # device's clock. A device a few minutes slow must not enter a different ranking class
        # because of skew, and one window for "issued ahead" and a second for "unrankable" would be
        # two rules where one is enough. Inside the band the incumbent keeps its rank, so an older
        # file is still refused; outside it the incumbent has no rank at all. The anchor applies
        # either way.
        incumbent_unrankable = baseline is not None and baseline[0] > now + FUTURE_ISSUED_TOLERANCE
        if incumbent_unrankable:
            anchor = verification.last_activation_observed_at
            if anchor is not None and anchor > now + ROLLBACK_TOLERANCE:
                anchor = None
            if anchor is not None and (
                container.payload.issued_at < anchor - FUTURE_ISSUED_TOLERANCE
            ):
                new_activation = False
                logger.warning(
                    "licensing: %s is older than this device's last activation (%s); the "
                    "incumbent's issue date is in the future and gives it no ranking floor, "
                    "but it does not lower the anchor either",
                    container.payload.license_id,
                    anchor.isoformat(),
                )
            else:
                baseline = None
                new_activation = True

        # --- append the activation event (always) ----------------------------
        # No session factory: the append uses the chain-writer role, which can INSERT
        # on license_clock_events and read the three columns it needs to link the next
        # entry - and nothing else. The serving role is REVOKEd from the chain on
        # purpose, so passing its factory here is what broke activation.
        seq, entry_hash = await chain_mod.append_clock_event(
            None,
            clock_key=clock_key,
            event=LicenseClockEventV1(
                event_type="activation",
                origin="activation",
                observed_at=now,
                high_water_utc=container.payload.issued_at,
                ref=container.payload.license_id,
                anomaly_count=0 if new_activation else (row.anomaly_count if row else 0),
            ),
        )

        if new_activation:
            high_water: datetime | None = container.payload.issued_at
            verified_from_seq: int | None = seq  # re-seal — window moves past damage
            anomaly_count = 0
            # A FILE WITH NO HISTORY BEHIND IT CANNOT CLEAR A FLAG. Clearing the tamper on
            # activation is the documented cure for a genuinely NEW file - a rank higher
            # than a baseline the device still remembers. A wiped device has no baseline,
            # so every file looks new. Measured on aa7a5ca4: boot, activate, delete the
            # licence row and the chain head, keep the key file and the durable mirror,
            # then activate the same file at a clock two days back - activation returned
            # active, cleared tamper_flag and re-anchored high_water to the file's
            # issued_at, a month earlier. A reboot caught it; a till that runs for weeks
            # did not. With no baseline the flag stays, and recovery.clear_tamper - which
            # looks at whether the cause is gone - remains the only way out.
            tamper_flag = bool(row.tamper_flag) if (row is not None and baseline is None) else False
            resealed = chain_broken or key_lost
        else:
            high_water = row.high_water_utc if row is not None else None
            verified_from_seq = row.verified_from_seq if row is not None else None
            anomaly_count = row.anomaly_count if row is not None else 0
            tamper_flag = bool(row.tamper_flag) if row is not None else False
            resealed = False

        status = _post_activation_status(container.payload, now, high_water, tamper_flag)

        # --- persist (same transaction the reads auto-began) ------------------
        fresh_row = (await session.execute(select(LicenseState).limit(1))).scalar_one_or_none()
        if fresh_row is None:
            fresh_row = LicenseState()
            session.add(fresh_row)
            await session.flush()
        # THE CURE IS A LICENCE ISSUED AT OR AFTER THE LAST ACTIVATION, NOT ONE THAT MERELY
        # VERIFIES. A licence's issue date is the vendor's clock; the anchor is this device's
        # own record of when it last activated a file, which is the same anchor the clock rule
        # uses, and an activation that happened at a forward clock is ignored so it cannot set
        # a cure floor in the future that no licence could ever reach. The window is the same
        # 24 hours activation already allows for a file issued ahead of this device's clock: a
        # licence is normally issued shortly before it is activated, and anything older than a
        # day predates the state it is supposed to cure.
        #
        # The anchor is the PREVIOUS activation: this activation must not cure itself by moving
        # the anchor to now.
        previous_activated_at = fresh_row.activated_at
        if new_activation:
            fresh_row.payload = container.payload.to_canonical_dict()
            fresh_row.signature = base64.b64encode(container.signature).decode("ascii")
            fresh_row.license_id = container.payload.license_id
            fresh_row.customer_name = container.payload.customer
            fresh_row.hwid = container.payload.hwid
            fresh_row.kid = container.kid
            fresh_row.activated_at = now
            fresh_row.high_water_utc = high_water
            fresh_row.verified_from_seq = verified_from_seq
            fresh_row.anomaly_count = anomaly_count
            fresh_row.tamper_flag = tamper_flag
            fresh_row.last_activation_issued_at = container.payload.issued_at
            fresh_row.last_activation_license_id = container.payload.license_id
            # A file that matched THIS machine ends any mismatch window: the
            # reason for it is gone. (The chain event recording the first sighting
            # stays - history is not edited.)
            fresh_row.device_mismatch_since = None
        # idempotent (old-file) activation touches NOTHING licensing-relevant —
        # only the last-seen heartbeat, the tamper flag it may have just cleared, and
        # the derived status below.
        # (the comparison is against the previous activation, captured above)
        if fresh_row.clock_ahead_observed_at is not None:
            anchor = previous_activated_at
            if anchor is not None and anchor > now + ROLLBACK_TOLERANCE:
                anchor = now  # a forward-clock activation cannot set a cure floor in the future
            if new_activation and (
                anchor is None or container.payload.issued_at >= anchor - FUTURE_ISSUED_TOLERANCE
            ):
                fresh_row.clock_ahead_observed_at = None
            else:
                # Not a new file, or a file older than this device's own last activation: the
                # device keeps reading and exporting, and keeps refusing to sell.
                status = STATUS_CLOCK_AHEAD
        fresh_row.tamper_flag = tamper_flag
        fresh_row.status = status
        fresh_row.last_seen_utc = now
        await session.commit()

        # --- read back: the response must describe what is stored ----------
        # Everything below reports the status this process computed. Read the row
        # back and refuse to answer success unless the verified payload, its
        # signature and the licence id are actually on disk, so a persistence bug
        # is a loud failure here instead of a silent unlicensed device on the next
        # boot.
        persisted = (await session.execute(select(LicenseState).limit(1))).scalar_one_or_none()
        _require_persisted(persisted)

    # --- external stores: post-activation record (MAC'd), best-effort --------
    record = {
        "high_water": iso_z(high_water) if high_water is not None else None,
        "head_seq": seq,
        "head_hash": entry_hash,
        "last_activation_issued_at": iso_z(container.payload.issued_at),
        "last_activation_license_id": container.payload.license_id,
        "verified_from_seq": verified_from_seq,
        "last_successful_sync_utc": iso_z(now),
    }
    for provider in external_providers:
        try:
            write_store(provider, ext_key, record)
        except OSError:
            logger.warning("licensing: could not write external store %s", provider.name)

    # An activation that ends in a refusal or a no-op must say so. A 200 with a status
    # and a null diagnostic is a refusal with no reason, which is the same defect class
    # as a button that looks enabled and refuses.
    if status == STATUS_TAMPER:
        diagnostic = (
            "the device is flagged as tampered and this file did not clear it: a tamper flag is "
            "cleared only by a licence that outranks the stored one, so the file presented is "
            "the same licence or an older one"
        )
    elif not new_activation:
        diagnostic = (
            "this licence was already the installed one, so nothing changed; the status "
            "reported is the device's status after the call"
        )
    else:
        diagnostic = None
    if binding_unverified and diagnostic is None:
        # A SUCCESS THAT WAS NOT FULLY CHECKED SAYS SO. The status carries the diagnostic and the
        # shell shows the licence as active with the binding unverified, which is what is true.
        diagnostic = DIAGNOSTIC_HWID_UNAVAILABLE

    runtime = build_runtime_state(
        status=status,
        payload=container.payload,
        now_utc=now,
        high_water_utc=high_water,
        hwid=machine_hwid,
        signing_kid=container.kid,
        tamper_flag=tamper_flag,
        diagnostic=diagnostic,
    )
    set_state(runtime)
    return ActivationResult(
        status=status,
        runtime=runtime,
        license_id=container.payload.license_id,
        new_activation=new_activation,
        key_rotated=key_rotated,
        resealed=resealed,
        valid_until=container.payload.valid_until,
        grace_until=container.payload.valid_until + timedelta(days=GRACE_DAYS),
    )


def _require_persisted(row: Any) -> None:
    """Refuse to report success unless the row actually holds the licence.

    The activation result is built from the state this process computed, so a
    persistence bug would answer "active" for a device that has nothing stored
    and is unlicensed at the next boot. Reading the row back turns that silent
    lie into a loud failure here, naming the field that is missing.
    """
    missing = [
        field
        for field, value in (
            ("payload", row.payload if row is not None else None),
            ("signature", row.signature if row is not None else None),
            ("license_id", row.license_id if row is not None else None),
        )
        if not value
    ]
    if missing:
        raise LicensingError(
            ErrorCode.LICENSE_STATE_ERROR,
            "activation_not_persisted",
            "activation did not persist: " + ", ".join(missing),
        )


def _record_activation_rank(record: dict[str, Any]) -> tuple[datetime, int, int] | None:
    issued_raw = record.get("last_activation_issued_at")
    license_id = record.get("last_activation_license_id")
    if not isinstance(issued_raw, str) or not isinstance(license_id, str):
        return None
    try:
        issued_at = datetime.fromisoformat(issued_raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    try:
        year, number = license_id_parts(license_id)
    except ValueError:
        return None
    return issued_at, year, number


def _externals_present(external_providers: list[ExternalStoreProvider]) -> bool:
    return any(provider.read_raw() is not None for provider in external_providers)


def _post_activation_status(
    payload: LicensePayloadV1, now: datetime, high_water: datetime | None, tamper_flag: bool
) -> str:
    if tamper_flag:
        return STATUS_TAMPER
    effective = now if high_water is None else max(now, high_water)
    if effective > payload.valid_until + timedelta(days=GRACE_DAYS):
        return STATUS_READ_ONLY
    if effective > payload.valid_until:
        return STATUS_GRACE
    return STATUS_ACTIVE
