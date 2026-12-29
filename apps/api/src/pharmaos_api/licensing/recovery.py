"""Clearing a tamper flag: a person's act, with their password and their reason.

Why it exists: today the only way out of `tamper` is a vendor-issued higher-numbered
licence, so a pharmacy's recovery is a phone call to the owner. That is a support cost
for him and a stuck device for them.

Why it cannot be automatic: `test_tamper_then_new_file_heals_reseal` proves that
clearing the flag as a side effect of re-activating the device's own licence lets a
device that rolled its clock back launder the rollback. At that point in the code a
keystore failure and a rollback look the same, so nothing automatic can tell them
apart. A person can.

The three conditions, each of which fails closed:
  1. the caller's own password, re-verified here rather than trusted from the session,
     because the whole point is that this is deliberate;
  2. the clock is at or past the high-water mark. Clearing while the clock is still
     behind would erase the evidence the flag exists to keep, so the refusal names the
     instant it is waiting for and the screen says what it is waiting for;
  3. a written reason, which goes on the row AND in the audit log.

The anomaly counter is reset with the flag: it is the counter that produced the flag,
and leaving it at or above the threshold would re-raise it on the next evaluation and
make the clearance look like it did nothing.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.db import settle
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.licensing import chain as chain_mod
from pharmaos_api.licensing import highwater, runtime
from pharmaos_api.licensing.errors import LicensingError
from pharmaos_api.licensing.external_stores import default_providers, read_store
from pharmaos_api.licensing.state import _highwater_dir, _record_head
from pharmaos_api.models import LicenseState, User
from pharmaos_api.security.passwords import verify_password
from pharmaos_api.services import audit_service

_TAMPERED_STATUSES = {"tamper"}


async def _singleton(session: AsyncSession) -> LicenseState | None:
    # populate_existing: the licence row is also written by raw SQL elsewhere, and a stale
    # identity-mapped copy would let this function decide on a flag that has already changed - which
    # for a tamper flag is the difference between refusing and clearing.
    return (
        await session.execute(
            select(LicenseState).execution_options(populate_existing=True).limit(1)
        )
    ).scalar_one_or_none()


async def _cause_snapshot(session: AsyncSession, row: LicenseState) -> dict[str, Any] | None:
    """The cause of the flag, in the words a refused clear would use.

    Read-only, and deliberately quiet: any refusal _look raises becomes its own cause field, and a
    look that fails for a reason the screen has no words for returns None rather than a guess.
    """
    try:
        verification, wiped, corrupt, ahead = await _look(
            session, row, session_factory=None, external_providers=None
        )
    except ApiError as exc:
        details = getattr(exc, "details", None) or {}
        return dict(details) if details.get("cause") else None
    if not verification.ok:
        return {
            "cause": "chain",
            "first_bad_seq": verification.first_bad_seq,
            "failure": verification.failure,
            "can_accept": verification.head_seq is not None,
            "db_head_seq": verification.head_seq,
        }
    if corrupt:
        return {"cause": "store_corrupt", "stores": sorted(corrupt), "can_accept": False}
    if ahead:
        return {
            "cause": "store_ahead_of_chain",
            "stores": sorted(a[0] for a in ahead),
            "claimed_head_seq": max(a[1] for a in ahead),
            "db_head_seq": verification.head_seq,
            "can_accept": True,
        }
    # THE FOURTH CAUSE, WHICH WAS COMPUTED AND DROPPED ONE LINE BEFORE IT WAS NEEDED (2026-12-26).
    # _look already returns the stores that were synced before and are now gone, and this function
    # bound it to `_wiped` and never read it, so a device flagged for a missing mirror answered
    # cause=None and the screen fell back to the generic sentence about the licence file changing
    # "by a route that is not its usual one" - an accusation the evidence does not support, since
    # the chain verified and there is no other copy left to compare against. Ordered after the
    # ahead case on purpose: a rolled-back database with one mirror missing is still the restore
    # case, and the restore acceptance is the right act for it.
    if wiped:
        return {"cause": "store_wiped", "stores": sorted(wiped), "can_accept": False}
    return None


async def tamper_state(session: AsyncSession) -> dict[str, Any]:
    """What the screen needs to say before anyone tries: is there a flag, and what
    is the clock waiting for."""
    row = await _singleton(session)
    if row is None:
        return {"tampered": False, "waiting_until": None, "cleared_at": None, "reason": None}
    durable = highwater.read(_highwater_dir())
    waiting = max(
        [t for t in (row.high_water_utc, durable) if t is not None],
        default=None,
    )
    now = dt.datetime.now(dt.UTC)
    tampered = bool(row.tamper_flag) or row.status in _TAMPERED_STATUSES
    # THE CAUSE ON LOAD. Computed only when there is a flag to explain, and best-effort: a cause
    # that cannot be computed is absent rather than guessed, and never stops the screen from
    # rendering. Read-only - _look performs no writes.
    cause = await _cause_snapshot(session, row) if tampered else None
    # BUILT LITERALLY, NOT SPREAD. The keys a caller gets are the ones written here, which is
    # what lets the response-model audit read this return path and compare it with
    # TamperStateData - the spread over `cause` made the shape unreadable, so the licence
    # screen's model was the one route the audit could not check. Every key below is declared
    # on TamperStateData, and `stores` defaults to a list because the model says so.
    snapshot = cause or {}
    return {
        "cause": snapshot.get("cause"),
        "stores": list(snapshot.get("stores") or []),
        "first_bad_seq": snapshot.get("first_bad_seq"),
        "failure": snapshot.get("failure"),
        "claimed_head_seq": snapshot.get("claimed_head_seq"),
        "db_head_seq": snapshot.get("db_head_seq"),
        "can_accept": snapshot.get("can_accept"),
        "tampered": tampered,
        "waiting_until": waiting.isoformat() if waiting is not None and now < waiting else None,
        "cleared_at": row.tamper_cleared_at.isoformat() if row.tamper_cleared_at else None,
        "reason": row.tamper_clear_reason,
    }


async def live_view(
    session: AsyncSession, state: runtime.LicenseRuntimeState
) -> runtime.LicenseRuntimeState:
    """The runtime snapshot, corrected by the row's tamper flag before anyone reads it.

    WHY THIS EXISTS. GET /license/status answered from the in-memory snapshot, which is
    written by the licence evaluation at boot and on activation and by nothing else.
    GET /license/tamper answers from the row, live. So a flag written to the row without
    an evaluation in this process - by an operator, by a second process, by a CLI run -
    was invisible to the gate, and the shell kept the app open while the tamper screen
    behind it said the device was flagged. Two reads of one fact disagreeing about when,
    which for a licensing gate is the difference between stopping and not stopping.

    The correction is one-directional and only in the safe direction: the row can turn a
    clean snapshot into a flagged one, never the reverse. Clearing a flag is a person's
    audited act (clear_tamper), and nothing here may perform it by omission.

    A database that cannot be read leaves the snapshot exactly as it was. A gate that
    fails closed on a connection blip takes a paying pharmacy's till offline, which is a
    worse outcome than a flag being noticed one tick later.
    """
    if state.status in _TAMPERED_STATUSES:
        return state
    try:
        row = await _singleton(session)
    except Exception:  # noqa: BLE001 - any read failure keeps the snapshot as it was
        return state
    if row is None or not row.tamper_flag:
        return state
    return dataclasses.replace(state, status=runtime.STATUS_TAMPER, tamper_flag=True)


async def clear_tamper(
    session: AsyncSession,
    *,
    actor: User,
    password: str,
    reason: str,
    commit: bool = True,
    session_factory: Any | None = None,
    external_providers: list[Any] | None = None,
) -> dict[str, Any]:
    """Clear the flag, if this person may, the clock allows it, and no cause still stands."""
    clean_reason = reason.strip()
    if not clean_reason:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="A clearance needs a written reason; it goes on the record with your name.",
        )
    if not password or not verify_password(actor.password_hash, password):
        # The password is the deliberate act. A session alone is not: a session can be
        # left open on a counter, and this is the one button that rewrites trust.
        raise ApiError(
            ErrorCode.PERMISSION_DENIED,
            403,
            message="That password is not correct. Clearing a tamper flag needs your own password.",
        )

    row = await _singleton(session)
    if row is None:
        raise ApiError(
            ErrorCode.LICENSE_STATE_ERROR, 409, message="There is no licence state to clear."
        )
    if not row.tamper_flag and row.status not in _TAMPERED_STATUSES:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message="This device is not flagged; there is nothing to clear.",
        )

    durable = highwater.read(_highwater_dir())
    waiting = max([t for t in (row.high_water_utc, durable) if t is not None], default=None)
    now = dt.datetime.now(dt.UTC)
    if waiting is not None and now < waiting:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                "The device clock is behind the last time this licence recorded"
                f" ({waiting.isoformat()}). Clearing now would erase the evidence the flag"
                " exists to keep; set the clock forward and try again."
            ),
            details={"waiting_until": waiting.isoformat()},
        )

    # --- is any cause still true? A flag that is cleared while its cause stands is
    # re-raised at the next evaluation, which is a clearance that did nothing. This
    # refuses with the cause named, or REFUSES TO HALF-SUCCEED when it cannot look:
    # no key, no readable chain, or an unreadable store all mean "cannot tell", and
    # clearing on "cannot tell" is how a device reports active until its next boot.
    wiped = await _refuse_while_a_cause_stands(
        session, row, session_factory=session_factory, external_providers=external_providers
    )

    previous_status = row.status
    # The wiped stores are the consequence being cleared: forget that they were ever
    # synced, so the next boot seeds them instead of reading their absence as tamper.
    if wiped:
        row.external_sync_state = {
            k: v for k, v in dict(row.external_sync_state or {}).items() if k not in wiped
        }
    row.tamper_flag = False
    row.anomaly_count = 0
    if row.status in _TAMPERED_STATUSES:
        row.status = "active"
    row.tamper_cleared_at = now
    row.tamper_cleared_by = actor.id
    row.tamper_clear_reason = clean_reason
    row.updated_by = actor.id

    await audit_service.record(
        session,
        AuditAction.LICENSE_TAMPER_CLEARED,
        actor=actor,
        entity_type="license_state",
        entity_id=row.id,
        metadata={
            "reason": clean_reason,
            "previous_status": previous_status,
            "high_water": waiting.isoformat() if waiting is not None else None,
            "forgot_wiped_stores": sorted(wiped),
        },
    )
    if commit:
        await settle(session)
    # THE GATE MUST OPEN IN THE SAME BREATH. GET /license/status answers from the in-memory
    # snapshot, and live_view only ever corrects that snapshot TOWARD tamper - so after a
    # successful clear the row said active while the shell went on showing the block, and the
    # person who had just cleared was told they were still blocked. That is the state that makes a
    # manager reinstall, which is the one act that makes a rollback worse. The row is the
    # authority and it now says cleared, so the snapshot is refreshed FROM it, not invented.
    current = runtime.get_state()
    if current is not None and current.status in _TAMPERED_STATUSES:
        runtime.set_state(dataclasses.replace(current, status=row.status, tamper_flag=False))
    return {
        "cleared": True,
        "cleared_at": now.isoformat(),
        "cleared_by": str(actor.id),
        "reason": clean_reason,
        "status": row.status,
    }


async def clearance_history(session: AsyncSession, *, limit: int = 20) -> dict[str, Any]:
    """Who cleared this device's flag, when, and why.

    The audit log holds every clearance and is append-only, so this is a read of that
    log rather than a second record. The device's own HWID comes from the licence row:
    the question a pharmacy owner asks is "was this machine cleared, by whom", and a
    row without the machine does not answer it.
    """
    row = await _singleton(session)
    hwid = row.hwid if row is not None else None
    capped = min(max(limit, 1), 100)
    rows = (
        (
            await session.execute(
                text(
                    "SELECT a.created_at, a.actor_username, a.actor_user_id, a.metadata"
                    " FROM audit_logs a"
                    " WHERE a.action = 'license.tamper_cleared'"
                    " ORDER BY a.created_at DESC, a.id DESC LIMIT :l"
                ).bindparams(l=capped)
            )
        )
        .mappings()
        .all()
    )
    return {
        "hwid": hwid,
        "count": len(rows),
        "clearances": [
            {
                "at": r["created_at"].isoformat(),
                "by_username": r["actor_username"],
                "by_user_id": str(r["actor_user_id"]) if r["actor_user_id"] else None,
                "reason": (r["metadata"] or {}).get("reason"),
                "previous_status": (r["metadata"] or {}).get("previous_status"),
            }
            for r in rows
        ],
    }


__all__ = ["clear_tamper", "clearance_history", "tamper_state"]


def _cause_refusal(cause: str, message: str, **details: Any) -> ApiError:
    # the cause lives in its own field, not in the sentence
    return ApiError(
        ErrorCode.VALIDATION_FAILED, 409, message=message, details={"cause": cause, **details}
    )


async def _look(
    session: AsyncSession,
    row: LicenseState,
    *,
    session_factory: Any | None,
    external_providers: list[Any] | None,
) -> tuple[chain_mod.ChainVerification, list[str], list[str], list[tuple[str, int, str]]]:
    """Read-only: (chain verification, wiped stores, corrupt stores, stores ahead of the chain).

    Raises the refusal itself when it cannot look at all."""
    from pharmaos_api.db import get_session_factory
    from pharmaos_api.licensing.external_stores import derive_ext_key
    from pharmaos_api.security.keystore import get_clock_hmac_key

    key = get_clock_hmac_key()
    if key is None:
        raise _cause_refusal(
            "key_unavailable",
            "This device cannot reach its licence clock key, so it cannot check whether the"
            " cause of the flag is gone. Nothing was cleared. Restore the key (or ask for a"
            " recovery licence) and try again.",
        )
    factory = session_factory or get_session_factory()
    try:
        verification = await chain_mod.verify_chain(
            factory, clock_key=key, verified_from_seq=row.verified_from_seq
        )
    except Exception as exc:  # noqa: BLE001 - "cannot read" is its own refusal
        raise _cause_refusal(
            "chain_unreadable",
            "The licence history on this device cannot be read, so it cannot be checked."
            " Nothing was cleared.",
        ) from exc
    providers = external_providers if external_providers is not None else default_providers()
    ext_key = derive_ext_key(key)
    sync_state = dict(row.external_sync_state or {})
    wiped: list[str] = []
    corrupt: list[str] = []
    ahead: list[tuple[str, int, str]] = []
    claimed: dict[str, tuple[int, str]] = {}
    for provider in providers:
        try:
            record = read_store(provider, ext_key)
        except LicensingError:
            corrupt.append(provider.name)
            continue
        if record is None:
            if provider.name in sync_state:
                wiped.append(provider.name)
            continue
        head = _record_head(record)
        if head is not None:
            claimed[provider.name] = head
    # A STORE'S HEAD MUST NAME AN ENTRY THE DATABASE HAS. A restore rolls the database back, so
    # the store names an entry the database no longer has - and that is the restore this
    # acceptance exists for. Comparing the head only against the CURRENT head loses it as soon
    # as the accused boot writes its own entries at the same sequence numbers: measured
    # 2026-12-29, a backup one boot old left the store one entry ahead, the flagged boot wrote
    # three entries of its own, and the refusal then said "nothing is ahead" while the device sat
    # confined with no route back. So the comparison is per entry: a head is ahead when the
    # database has no such entry at that number.
    if claimed:
        async with factory() as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT seq, entry_hash FROM license_clock_events" " WHERE seq = ANY(:seqs)"
                    ),
                    {"seqs": sorted({seq for seq, _hash in claimed.values()})},
                )
            ).all()
        have: dict[int, str] = {}
        for seq_value, entry_hash in rows:
            have[seq_value] = entry_hash
        for name, (seq, head_hash) in claimed.items():
            if have.get(seq) != head_hash:
                ahead.append((name, seq, head_hash))
    return verification, wiped, corrupt, ahead


async def _refuse_while_a_cause_stands(
    session: AsyncSession,
    row: LicenseState,
    *,
    session_factory: Any | None,
    external_providers: list[Any] | None,
) -> list[str]:
    verification, wiped, corrupt, ahead = await _look(
        session, row, session_factory=session_factory, external_providers=external_providers
    )
    if not verification.ok:
        raise _cause_refusal(
            "chain",
            "The licence history on this device fails its integrity check"
            f" (first bad entry {verification.first_bad_seq}). Clearing the flag would bring it"
            " straight back. If you accept the damaged history, that is a separate step with"
            " its own password and reason; it is recorded with exactly what was accepted.",
            first_bad_seq=verification.first_bad_seq,
            head_seq=verification.head_seq,
            failure=verification.failure,
            can_accept=verification.head_seq is not None,
        )
    if corrupt:
        raise _cause_refusal(
            "store_corrupt",
            "A licence record kept outside the database fails its integrity check"
            f" ({', '.join(sorted(corrupt))}). Nothing was cleared.",
            stores=sorted(corrupt),
        )
    if ahead:
        raise _cause_refusal(
            "store_ahead_of_chain",
            "A licence record kept outside the database is ahead of the database history"
            f" ({', '.join(sorted(a[0] for a in ahead))}). That is what an older database"
            " backup looks like after it is restored, and also what removed history looks like."
            " Clearing the flag would bring it straight back. If you restored a backup, accepting"
            " it is a separate step with its own password and reason; it is recorded with exactly"
            " what was accepted.",
            stores=sorted(a[0] for a in ahead),
            claimed_head_seq=max(a[1] for a in ahead),
            db_head_seq=verification.head_seq,
            can_accept=verification.head_seq is not None,
        )
    return wiped


async def accept_damaged_history(
    session: AsyncSession,
    *,
    actor: User,
    password: str,
    reason: str,
    confirm_first_bad_seq: int,
    commit: bool = True,
    session_factory: Any | None = None,
    external_providers: list[Any] | None = None,
) -> dict[str, Any]:
    """Accept a licence history that fails verification, and verify from here on.

    A concession, so a separate act from clearing the flag: the caller's own password,
    a written reason, and the first bad entry number that the refusal showed them, typed
    back, so what is accepted is what they were told. It records WHAT was accepted (the
    range, the failing entry, why verification failed), not that something was. It does
    not clear the flag; the clear that follows finds the chain verifying.
    """
    clean_reason = reason.strip()
    if not clean_reason:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="Accepting damaged history needs a written reason; it goes on the record.",
        )
    if not password or not verify_password(actor.password_hash, password):
        raise ApiError(
            ErrorCode.PERMISSION_DENIED,
            403,
            message=(
                "That password is not correct. Accepting damaged history needs your own password."
            ),
        )
    row = await _singleton(session)
    if row is None:
        raise ApiError(
            ErrorCode.LICENSE_STATE_ERROR, 409, message="There is no licence state to act on."
        )
    verification, _wiped, _corrupt, _ahead = await _look(
        session, row, session_factory=session_factory, external_providers=external_providers
    )
    if verification.ok:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message="The licence history verifies; there is no damage to accept.",
        )
    if verification.head_seq is None:
        raise _cause_refusal(
            "chain_unreadable",
            "There is no readable licence history to accept, so it cannot be known what"
            " would be accepted. Nothing was changed.",
        )
    if confirm_first_bad_seq != verification.first_bad_seq:
        raise _cause_refusal(
            "confirmation_mismatch",
            "The entry number you confirmed is not the first bad entry. Nothing was changed.",
            first_bad_seq=verification.first_bad_seq,
        )
    accepted_from = int(verification.first_bad_seq or 0)
    accepted_to = int(verification.head_seq)
    previous_anchor = row.verified_from_seq
    row.verified_from_seq = accepted_to
    row.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.LICENSE_DAMAGED_HISTORY_ACCEPTED,
        actor=actor,
        entity_type="license_state",
        entity_id=row.id,
        metadata={
            "reason": clean_reason,
            "first_bad_seq": accepted_from,
            "failure": verification.failure,
            "accepted_seq_from": accepted_from,
            "accepted_seq_to": accepted_to,
            "accepted_entries": accepted_to - accepted_from + 1,
            "head_hash": verification.head_hash,
            "previous_verified_from_seq": previous_anchor,
            "verified_from_seq": accepted_to,
        },
    )
    if commit:
        await settle(session)
    return {
        "accepted": True,
        "first_bad_seq": accepted_from,
        "failure": verification.failure,
        "accepted_seq_from": accepted_from,
        "accepted_seq_to": accepted_to,
        "verified_from_seq": accepted_to,
    }


async def accept_restored_mirror(
    session: AsyncSession,
    *,
    actor: User,
    password: str,
    reason: str,
    confirm_mirror_mark: str,
    confirm_database_mark: str | None = None,
    commit: bool = True,
) -> dict[str, Any]:
    """Accept a restore the high-water mirror detected, without a new licence file.

    THE ORDINARY CAUSE IS A RESTORE, AND IT IS NOT AN ACCUSATION. The mirror survives a
    restore by design (it exists so a restore cannot un-expire a lapsed licence) and the
    database's mark goes back with the backup, so after restoring an older backup the
    mirror is ahead. The boot already treats that as `restore_detected` rather than tamper;
    this is the act that puts it on the record: the pharmacy's own password, a written
    reason, and both marks typed back from the screen that showed them.

    WHAT IS NOT ACCEPTED HERE: a forged mirror. The file is signed with the clock key, and
    a MAC mismatch is not proof on its own (an older backup, or a rotated key, restores a
    key the file was not written under) - so the boot decides by direction and this act
    refuses anything that is not a readable, signed-or-unsigned file. A file whose MAC does
    not match in the dangerous direction stays a vendor matter, like a corrupt store.
    """
    from pharmaos_api.licensing import highwater
    from pharmaos_api.security.keystore import get_clock_hmac_key

    clean_reason = reason.strip()
    if not clean_reason:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="Accepting a restore needs a written reason; it goes on the record.",
        )
    if not password or not verify_password(actor.password_hash, password):
        raise ApiError(
            ErrorCode.PERMISSION_DENIED,
            403,
            message="That password is not correct. Accepting a restore needs your own password.",
        )
    row = await _singleton(session)
    if row is None:
        raise ApiError(
            ErrorCode.LICENSE_STATE_ERROR, 409, message="There is no licence state to act on."
        )
    key = get_clock_hmac_key()
    if key is None:
        raise _cause_refusal(
            "key_unavailable",
            "This device cannot reach its licence clock key, so the mirror cannot be read."
            " Nothing was changed.",
        )
    from pharmaos_api.licensing import state as state_mod

    mirror_mark, mirror_status = highwater.read_checked(state_mod._highwater_dir(), key)
    if mirror_mark is None or mirror_status in ("absent", "unreadable"):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message="There is no readable high-water mirror on this device; there is nothing"
            " to accept.",
        )
    if mirror_status == "forged":
        raise _cause_refusal(
            "mirror_forged",
            "The high-water mirror does not carry this device's signature. That is not a"
            " restore this screen can accept; it needs a recovery licence. Nothing was"
            " changed.",
        )
    database_mark = row.high_water_utc
    if confirm_mirror_mark.strip() != mirror_mark.isoformat():
        raise _cause_refusal(
            "confirmation_mismatch",
            "The mirror mark you confirmed is not the one this device holds. Nothing was"
            " changed.",
            mirror_mark=mirror_mark.isoformat(),
            database_mark=database_mark.isoformat() if database_mark is not None else None,
        )
    if (
        confirm_database_mark is not None
        and database_mark is not None
        and confirm_database_mark.strip() != database_mark.isoformat()
    ):
        raise _cause_refusal(
            "confirmation_mismatch",
            "The database mark you confirmed is not the one this device holds. Nothing"
            " was changed.",
            mirror_mark=mirror_mark.isoformat(),
            database_mark=database_mark.isoformat(),
        )
    # The effective mark is the LATER of the two, and the mirror is never lowered: the
    # acceptance raises the database's mark to the mirror's and re-signs the file, so the
    # next boot reads the same thing this act recorded.
    effective = max([t for t in (mirror_mark, database_mark) if t is not None])
    row.high_water_utc = effective
    row.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.LICENSE_RESTORED_MIRROR_ACCEPTED,
        actor=actor,
        entity_type="license_state",
        entity_id=row.id,
        metadata={
            "reason": clean_reason,
            "mirror_mark": mirror_mark.isoformat(),
            "database_mark": database_mark.isoformat() if database_mark is not None else None,
            "effective_mark": effective.isoformat(),
            "mirror_status": mirror_status,
        },
    )
    if commit:
        await settle(session)
    highwater.record_signed(state_mod._highwater_dir(), effective, key)
    return {
        "mirror_mark": mirror_mark.isoformat(),
        "database_mark": database_mark.isoformat() if database_mark is not None else None,
        "effective_mark": effective.isoformat(),
    }


async def accept_restored_history(
    session: AsyncSession,
    *,
    actor: User,
    password: str,
    reason: str,
    confirm_store_head_seq: int,
    commit: bool = True,
    session_factory: Any | None = None,
    external_providers: list[Any] | None = None,
) -> dict[str, Any]:
    """Accept that the database history is behind the stores, and reseal the stores to it.

    The ordinary cause is a restored backup older than the last boot. What is accepted is
    the entries between the database head and the head the store claimed: they existed and
    are gone. So the act needs its own password, a written reason, and the head the refusal
    showed typed back; it records both heads and the count; it does not clear the flag.

    Corrupt stores (a MAC or parse failure) are deliberately NOT accepted here: nothing
    ordinary produces one, so the two possibilities are corruption and tampering, and
    neither is for a pharmacy to accept away on its own. That stays a vendor licence.
    """
    from pharmaos_api.licensing.external_stores import derive_ext_key, write_store
    from pharmaos_api.licensing.state import _canonical_record, _sync_entry
    from pharmaos_api.security.keystore import get_clock_hmac_key

    clean_reason = reason.strip()
    if not clean_reason:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="Accepting a restored history needs a written reason; it goes on the record.",
        )
    if not password or not verify_password(actor.password_hash, password):
        raise ApiError(
            ErrorCode.PERMISSION_DENIED,
            403,
            message=(
                "That password is not correct. Accepting a restored history needs your own "
                "password."
            ),
        )
    row = await _singleton(session)
    if row is None:
        raise ApiError(
            ErrorCode.LICENSE_STATE_ERROR, 409, message="There is no licence state to act on."
        )
    verification, _wiped, corrupt, ahead = await _look(
        session, row, session_factory=session_factory, external_providers=external_providers
    )
    if not verification.ok:
        raise _cause_refusal(
            "chain",
            "The licence history itself fails its integrity check; that is a different act."
            " Nothing was changed.",
            first_bad_seq=verification.first_bad_seq,
        )
    if corrupt:
        raise _cause_refusal(
            "store_corrupt",
            "A licence record kept outside the database fails its integrity check. That cannot"
            " be accepted here; it needs a recovery licence. Nothing was changed.",
            stores=sorted(corrupt),
        )
    if not ahead:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                "No licence record is ahead of the database history; there is nothing to accept."
            ),
        )
    if verification.head_seq is None or verification.head_hash is None:
        raise _cause_refusal(
            "chain_unreadable",
            "There is no readable database history to reseal to. Nothing was changed.",
        )
    claimed = max(a[1] for a in ahead)
    if confirm_store_head_seq != claimed:
        raise _cause_refusal(
            "confirmation_mismatch",
            "The entry number you confirmed is not the one the record claims. Nothing was changed.",
            claimed_head_seq=claimed,
        )
    now = dt.datetime.now(dt.UTC)
    key = get_clock_hmac_key()
    if key is None:  # _look refuses first; this is the same refusal if the key vanished since
        raise _cause_refusal(
            "key_unavailable",
            "This device cannot reach its licence clock key. Nothing was changed.",
        )
    ext_key = derive_ext_key(key)
    providers = external_providers if external_providers is not None else default_providers()
    by_name = {p.name: p for p in providers}
    fresh = _canonical_record(
        head_seq=verification.head_seq,
        head_hash=verification.head_hash,
        high_water=max(
            [t for t in (row.high_water_utc, verification.head_high_water_utc) if t is not None],
            default=now,
        ),
        last_activation_rank=verification.last_activation_rank,
        verified_from_seq=row.verified_from_seq,
        synced_at=now,
    )
    sync_state = dict(row.external_sync_state or {})
    for name, _seq, _hash in ahead:
        sync_state[name] = _sync_entry(fresh, now)
    row.external_sync_state = sync_state
    row.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.LICENSE_RESTORED_HISTORY_ACCEPTED,
        actor=actor,
        entity_type="license_state",
        entity_id=row.id,
        metadata={
            "reason": clean_reason,
            "stores": [
                {"name": n, "claimed_head_seq": q, "claimed_head_hash": h} for n, q, h in ahead
            ],
            "database_head_seq": verification.head_seq,
            "database_head_hash": verification.head_hash,
            # WHAT THE RESTORE COST, COUNTED. When the store names an entry the database now has
            # a different entry for - the accused boot wrote its own there - nothing is missing
            # by count and the conflict is the fact to record.
            "entries_not_in_database": max(0, claimed - verification.head_seq),
            "claimed_entry_conflict": claimed <= verification.head_seq,
        },
    )
    if commit:
        # THE ACCEPTANCE IS MADE DURABLE HERE, BEFORE A STORE IS TOUCHED, and inside a
        # request that means a real commit. `settle()` flushes a request session, so the
        # licence row and the audit entry below were still in the request's transaction
        # when the reseal could fail - and the 500 that reports a failed reseal rolled back
        # the very acceptance whose message says "the acceptance is recorded". A retry then
        # found the store untouched and no record of the first attempt, while the operator
        # held a receipt for an acceptance that did not exist.
        #
        # The store rewrite is a file outside PostgreSQL, so it can never commit with this
        # row; the ORDER is what makes a retry safe: the record says the stores are ahead
        # until they have actually been rewritten, and a second attempt reseals them.
        from pharmaos_api.db import commit_request_now

        await commit_request_now(
            session,
            why="the acceptance must be on the record before a licence store outside the "
            "database is rewritten, or a failed rewrite leaves a resealed store and no "
            "record of who accepted it",
        )
    try:
        for name, _seq, _hash in ahead:
            write_store(by_name[name], ext_key, fresh)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            ErrorCode.LICENSE_STATE_ERROR,
            500,
            message="The acceptance is recorded but a licence record could not be rewritten."
            " Try again.",
        ) from exc
    return {
        "accepted": True,
        "stores": sorted(a[0] for a in ahead),
        "claimed_head_seq": claimed,
        "database_head_seq": verification.head_seq,
        "entries_not_in_database": max(0, claimed - verification.head_seq),
    }
