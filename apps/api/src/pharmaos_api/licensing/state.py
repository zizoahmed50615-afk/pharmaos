"""Boot evaluation + multi-source reconciliation (P4 §3).

Classification order:
  * tamper (immediate, E-LIC-006 family): external head AHEAD of the DB (tail
    truncation), a store that was SYNCED BEFORE but is now ABSENT (wiped —
    distinguishable via external_sync_state, which is why a fresh install never
    false-positives), any MAC/parse failure, a stored-payload signature
    failure, a broken chain window, a persisted tamper flag, or a clock
    rollback beyond the tolerance.
  * anomaly (accumulating): a source that REGRESSED against its own last-synced
    snapshot — anomaly_count += 1; ≥ 3 ⇒ tamper_flag (never immediate).
  * benign stale: a source BEHIND the DB head — resynced, never penalized.
  * initialization: absent externals with no prior sync snapshot — seeded from
    the post-append DB head, never an anomaly (first run / genuinely new
    device).

Sequencing: chain events (boot_seen / incidents / state_changed) are appended
FIRST, then absent-but-initializable stores are seeded from the POST-APPEND
head — a fresh install therefore ends boot #1 with a seeded store, and boot #2
sees a consistent world. Fail-closed: any unexpected exception ⇒ the `error`
state (retryable), never a silent pass.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharmaos_api.licensing import chain as chain_mod
from pharmaos_api.licensing import clock_correction, highwater, revocation
from pharmaos_api.licensing.canonical import iso_z
from pharmaos_api.licensing.device_binding import (
    DIAGNOSTIC_DEVICE_MISMATCH,
    Window,
    evaluate_binding,
    mismatch_window,
)
from pharmaos_api.licensing.errors import LicensingError
from pharmaos_api.licensing.event import LicenseClockEventV1
from pharmaos_api.licensing.external_stores import (
    ExternalStoreProvider,
    derive_ext_key,
    read_store,
    write_store,
)
from pharmaos_api.licensing.keyring import LicenseKeyRing
from pharmaos_api.licensing.payload import (
    LicensePayloadV1,
    license_id_str,
    verify_stored_payload,
)
from pharmaos_api.licensing.runtime import (
    DIAGNOSTIC_KEY_LOST,
    STATUS_CLOCK_AHEAD,
    STATUS_CLOCK_CORRECTION,
    STATUS_CLOCK_KEY_UNAVAILABLE,
    STATUS_ERROR,
    STATUS_KEY_LOST,
    STATUS_READ_ONLY,
    STATUS_TAMPER,
    LicenseRuntimeState,
    build_runtime_state,
    set_state,
)
from pharmaos_api.models.license import LicenseState
from pharmaos_api.security.keystore import get_clock_hmac_key

logger = logging.getLogger(__name__)

ROLLBACK_TOLERANCE = timedelta(hours=6)
ANOMALY_TAMPER_THRESHOLD = 3
BOOT_SEEN_MIN_ADVANCE = timedelta(hours=1)


@dataclass(frozen=True, slots=True)
class EvaluationOutcome:
    status: str
    runtime: LicenseRuntimeState
    high_water_utc: datetime | None
    tamper_flag: bool
    anomaly_count: int
    key_lost: bool
    incidents: tuple[tuple[str, str], ...]
    resynced: tuple[str, ...]


def _highwater_dir() -> Path:
    """The licence state directory: outside the database, so a restore cannot
    replace it, and outside pgdata, which belongs to the PostgreSQL account."""
    from pharmaos_api.config import license_state_dir

    return license_state_dir()


def decide_status(
    *,
    payload: LicensePayloadV1 | None,
    now_utc: datetime,
    high_water_utc: datetime | None,
    tamper: bool,
    key_lost: bool,
    structure_error: bool,
    revoked: bool = False,
    clock_ahead: bool = False,
    expiry_high_water_utc: datetime | None = None,
    clock_correction: bool = False,
) -> str:
    """Pure status decision (P4 §3 ladder) — heavy integration paths test this
    directly. effective_now = max(now, high_water): the high-water mark never
    lets a rolled-back clock un-expire a license between reconciliations.

    `revoked` sits after the integrity states and before the expiry ladder: a
    withdrawn licence is not "expired" and must not drift into `grace` or
    `read_only` as the clock moves. It only ever applies to the licence actually
    installed here, so it can never turn an unlicensed device into anything."""
    # BEFORE `payload is None`, and the order is load-bearing: a device whose clock disagrees
    # with a verifying chain is clock_ahead whether or not a licence is installed, and putting
    # this below the unlicensed check turned a revoked licence into `error`.
    # THE WINDOW IS THE CURE FOR clock_ahead, AND IT DOES NOT BYPASS THE LADDER. An accusation about
    # the history or the licence itself - tamper, a lost key, a broken structure, a revocation -
    # outranks both words. With none of those, a window turns the clock verdict into a sellable
    # state, and the ladder below still decides whether the LICENCE has expired, judged by the
    # corrected clock rather than by the mark the jumped boot left behind.
    in_window = (
        clock_correction
        and payload is not None
        and not (tamper or key_lost or structure_error or revoked)
    )
    if clock_ahead and not in_window:
        return STATUS_CLOCK_AHEAD
    if tamper:
        return "tamper"
    if key_lost:
        return "key_lost"
    if structure_error:
        return "error"
    if revoked and payload is not None:
        return "revoked"
    if payload is None:
        return "unlicensed"
    # WHICH MARK THE EXPIRY LADDER READS, AND WHY IT IS NOT ALWAYS THE TABLE MAXIMUM. The ladder
    # must never be un-expired by a clock set BACK, and the table maximum is what enforces that.
    # But the same maximum keeps a mark written by a clock that ran FORWARD, so after the device's
    # clock is corrected and a new licence is activated, the ladder still counts the poisoned mark
    # and the till refuses to sell while the activation said `active` - measured 27 Dec 2026:
    # activate at now+400d with a 365-day licence, correct the clock, activate a fresh file
    # (`active`), and the NEXT BOOT answered read_only with days_left 0 and grace_until 400 days
    # out. The cure has to be able to lower the mark for a device whose clock ran ahead, and only
    # that: `expiry_high_water_utc` is the floor rebuilt from the last GENUINE activation
    # (post_activation_high_water_utc), so it can never walk back past the last activation the
    # device actually performed, and a rollback is caught by the mirror and the tamper flag before
    # the ladder is reached.
    if in_window:
        ladder_high_water = None
    else:
        ladder_high_water = (
            high_water_utc if expiry_high_water_utc is None else expiry_high_water_utc
        )
    effective = now_utc if ladder_high_water is None else max(now_utc, ladder_high_water)
    if effective > payload.valid_until + timedelta(days=30):
        return "read_only"
    if effective > payload.valid_until:
        return "grace"
    return STATUS_CLOCK_CORRECTION if in_window else "active"


def _record_high_water(record: dict[str, Any]) -> datetime | None:
    raw = record.get("high_water")
    if not isinstance(raw, str):
        return None
    return _parse_iso(raw)


def _record_head(record: dict[str, Any]) -> tuple[int, str] | None:
    seq = record.get("head_seq")
    head_hash = record.get("head_hash")
    if not isinstance(seq, int) or not isinstance(head_hash, str):
        return None
    return seq, head_hash


def _parse_iso(raw: str) -> datetime | None:
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def _record_first_sighting(record: dict[str, Any]) -> tuple[str | None, datetime | None]:
    """The device-mismatch anchor a store record carries, as (licence id, first sighting).

    The anchor is kept WITH the licence it belongs to. A mismatch window is about one licence
    meeting one machine; a store anchor from a previous licence must not shorten the window of
    the licence installed today, and a store anchor from a licence this device no longer runs
    says nothing about this one.
    """
    since = record.get("device_mismatch_since")
    licence_id = record.get("device_mismatch_license_id")
    if not isinstance(since, str):
        return (licence_id if isinstance(licence_id, str) else None), None
    parsed = _parse_iso(since)
    if parsed is None:
        return (licence_id if isinstance(licence_id, str) else None), None
    return (licence_id if isinstance(licence_id, str) else None), parsed


async def _correction_grants(session: AsyncSession) -> list[datetime]:
    """Every correction window this device has granted itself, oldest first.

    Read from the CHAIN, not from a state row: a row is the thing a restore rewrites, and the whole
    point of the budget is that a device cannot buy a second window by restoring a backup.
    """
    rows = (
        (
            await session.execute(
                text(
                    "SELECT observed_at FROM license_clock_events"
                    " WHERE event_type = 'clock_correction' ORDER BY seq"
                )
            )
        )
        .scalars()
        .all()
    )
    return [v.astimezone(UTC) if v.tzinfo else v.replace(tzinfo=UTC) for v in rows]


async def _first_sighting_in_chain(session: AsyncSession) -> datetime | None:
    """When the chain says this installation first saw a device mismatch, or None.

    The window is anchored on the first sighting. The row holds that anchor between boots, and the
    chain holds the event behind it; the row is restorable and the chain is not, so the chain wins
    when the row has lost it.
    """
    # THE BOUNDARY, ANNOTATED: a raw-SQL scalar() is Any, and the column is a timestamptz. The
    # declared return of this function is datetime | None, and the None is the real case - no
    # mismatch has ever been seen on this install.
    value: datetime | None = (
        await session.execute(
            text(
                "SELECT min(observed_at) FROM license_clock_events"
                " WHERE event_type = 'device_mismatch'"
            )
        )
    ).scalar()
    if value is None:
        return None
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


async def evaluate_license(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    keys: LicenseKeyRing | None = None,
    public_key: Any | None = None,
    external_providers: list[ExternalStoreProvider],
    now_utc: datetime | None = None,
    hwid: str | None = None,
) -> EvaluationOutcome:
    """Full boot evaluation: read state row → resolve the keystore key →
    authenticate externals → reconcile → decide → persist → append events →
    seed/resync externals from the post-append head → atomic runtime swap."""
    now = (now_utc or datetime.now(UTC)).astimezone(UTC)
    try:
        return await _evaluate(
            session_factory,
            keys=keys,
            public_key=public_key,
            external_providers=external_providers,
            now=now,
            hwid=hwid,
        )
    except Exception:
        logger.exception("licensing boot: unexpected failure — fail-closed error state")
        return _terminal_outcome(
            status=STATUS_ERROR,
            payload=None,
            now=now,
            high_water=None,
            hwid=hwid,
            tamper_flag=False,
            anomaly_count=0,
            incidents=(),
            resynced=(),
        )


async def verified_stored_hwid(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    keys: LicenseKeyRing | None = None,
) -> str | None:
    """The hwid of the stored licence, when its signature verifies; None in every other case.

    WHY THIS EXISTS (patch 22). compute_hwid() raises when the collector fails or a
    component reports
    a placeholder serial, and the boot path used to answer that with hwid=None - which meant every
    e-receipt on the device failed with "no installation identity" while the till kept selling, and
    a 900-second re-evaluation could flip a healthy device into that state and back.

    The device's identity is not lost in that case: the licence it was activated with is stored, and
    its signature covers the hwid it binds. This returns that value ONLY from a payload that
    verifies. Anything else - no row, no signature, an unparseable payload, a signature that does
    not verify - returns None, and the caller fails closed exactly as it did before. The fallback
    must never be the reason a device without an identity can issue a receipt.
    """
    async with session_factory() as session:
        row = (await session.execute(select(LicenseState).limit(1))).scalar_one_or_none()
    if row is None or not row.signature or not row.payload:
        return None
    try:
        payload = verify_stored_payload(dict(row.payload), row.signature, kid=row.kid, keys=keys)
    except LicensingError:
        return None
    return payload.hwid or None


async def _evaluate(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    keys: LicenseKeyRing | None = None,
    public_key: Any | None = None,
    external_providers: list[ExternalStoreProvider],
    now: datetime,
    hwid: str | None,
) -> EvaluationOutcome:
    incidents: list[tuple[str, str]] = []  # (event_type, ref)

    async with session_factory() as session:
        row = (await session.execute(select(LicenseState).limit(1))).scalar_one_or_none()
        # Read the status BEFORE the persist step below mutates the same ORM
        # object: `fresh_row` is the identity-mapped `row`, so comparing
        # row.status after the update always matched and the state_changed event
        # never fired (found while making revocation leave a ledger trace).
        previous_status = row.status if row is not None else None
        head_row = await chain_mod.current_head(session)

        # --- stored payload re-verification (DB-side edits detectable) -------
        stored_payload: LicensePayloadV1 | None = None
        if row is not None and row.signature:
            try:
                stored_payload = verify_stored_payload(
                    dict(row.payload),
                    row.signature,
                    kid=row.kid,
                    keys=keys,
                    public_key=public_key,
                )
            except LicensingError:
                incidents.append(("rollback_detected", "stored_payload"))
        if row is not None and row.tamper_flag:
            incidents.append(("rollback_detected", "persisted_tamper_flag"))

        clock_key = get_clock_hmac_key()
        # A KEY FILE THAT PREDATES THIS BOOT IS THE DEVICE'S OWN WITNESS THAT IT HAS
        # BOOTED BEFORE. Captured here, before the virgin branch can generate one, so a
        # machine that has a key and no state reads as wiped rather than as bought.
        clock_key_preexisting = clock_key is not None
        ext_key: bytes | None = derive_ext_key(clock_key) if clock_key is not None else None

        # --- keystore resolution: virgin-only generation (P4 §3) -------------
        if clock_key is None:
            # AN EXTERNAL STORE ALONE IS NOT LOCAL STATE. A leftover anchor file from a
            # previous installation, read against a database with no licence and no
            # chain, is not a lost key: there is nothing to have lost. Only local state
            # (a licence row or a chain head) makes a missing key `key_lost`.
            external_present_any = any(
                provider.read_raw() is not None for provider in external_providers
            )
            if (
                external_present_any and (row is not None or head_row is not None)
            ) or head_row is not None:
                return await _key_lost_outcome(
                    session, now=now, hwid=hwid, keys=keys, public_key=public_key
                )
            # A KEY THAT CANNOT BE RESOLVED IS NOT A TAMPER, and a fresh key per
            # process is not a key. The durable file is the last link of the chain;
            # when even that fails the verdict is clock_key_unavailable, with its own
            # recovery, NOT the accusation a broken chain gets.
            from pharmaos_api.security.keystore import get_or_create_clock_hmac_key

            key_bytes, key_source = get_or_create_clock_hmac_key()
            if key_bytes is None:
                logger.error(
                    "licensing boot: clock key unavailable (%s) - refusing rather than "
                    "generating an ephemeral key",
                    key_source,
                )
                return _terminal_outcome(
                    status=STATUS_CLOCK_KEY_UNAVAILABLE,
                    payload=None,
                    now=now,
                    high_water=None,
                    hwid=hwid,
                    tamper_flag=False,
                    anomaly_count=0,
                    incidents=(("clock_key_unavailable", key_source),),
                    resynced=(),
                )
            # WHERE THE KEY CAME FROM IS A SUPPORT DIAGNOSTIC, NOT A LEDGER EVENT.
            # This used to be appended to the clock chain as an incident, and the
            # chain schema (LicenseClockEventV1 and the DB CHECK) has no such type:
            # the append failed, was caught, and logged at ERROR - a diagnostic that
            # cannot be written, which is worse than none because the code read as if
            # it recorded where the key came from. It belongs in the application log.
            logger.info("licensing boot: clock key resolved from %s", key_source)
            clock_key = key_bytes
            ext_key = derive_ext_key(clock_key)

        resolved_key = clock_key
        resolved_ext_key = ext_key
        if resolved_key is None or resolved_ext_key is None:
            # Unreachable — both branches above return or generate; fail-closed
            # rather than assert so a future refactor cannot weaken it.
            logger.error("licensing boot: clock key failed to resolve")
            return _terminal_outcome(
                status=STATUS_ERROR,
                payload=None,
                now=now,
                high_water=None,
                hwid=hwid,
                tamper_flag=False,
                anomaly_count=0,
                incidents=(),
                resynced=(),
            )

        # --- authenticate external stores ------------------------------------
        # A STORE BELONGS TO THIS INSTALLATION ONLY IF IT AUTHENTICATES UNDER THIS
        # INSTALLATION'S KEY. The store is machine-wide ($XDG_STATE_HOME/pharmaos/
        # license-store.json, or %PROGRAMDATA%\PharmaOS\license-store.json on Windows)
        # while the clock key that signs it belongs to one installation's keystore, so
        # the store outlives the key. A fresh install then finds the previous
        # installation's store, fails its MAC, and used to record rollback_detected
        # statefile:mac and answer TAMPER — before anyone touched the device and before
        # it had ever held a licence, so the first licence file the customer received
        # was refused. Measured on six databases with a control (20 Dec 2026).
        #
        # One that does not authenticate is ABSENT for this data dir, not tampered with.
        # Absent-with-history is still evidence: the directional rules below fire on the
        # sync snapshot, so a store this installation synced and then lost still answers
        # tamper (test_a_store_this_installation_synced_and_cannot_authenticate_is_still_tamper).
        #
        # WHY IT IS LOGGED RATHER THAN DROPPED SILENTLY. "No trace" and "logged as absent"
        # are different things: a support call about a machine that has been re-installed
        # needs to see that a store was found and why it was set aside. The log line names
        # the provider, the MAC reason and the decision; the incident list stays clean so
        # that a diagnostic is not also an accusation, and the file is left where it is so
        # it can still be inspected. Writing an audit row here would need a session and a
        # transaction on a boot that may have no licence at all, and would put a rollback
        # record in a fresh install's ledger for something that never happened.
        # A ZERO-BYTE STORE IS ABSENT-BEFORE-FIRST-WRITE, NOT CORRUPT - but only when this
        # installation has never synced that provider. install-steps.ps1 used to create
        # %ProgramData%\PharmaOS\license-store.json as an empty file before the API ever ran, and
        # loads_strict() raises on unparseable bytes, so every fresh install logged
        # "programdata:corrupt" on its first boot and sent the next reader looking for a key
        # problem that did not exist - there was no key in the file to disagree with. The narrow
        # rule matters: a store this installation synced and then emptied IS evidence (sync_state
        # remembers it), and that case keeps the warning and the incident below.
        never_synced = set(dict(row.external_sync_state) if row is not None else {})
        records: dict[str, dict[str, Any] | None] = {}
        for provider in external_providers:
            try:
                records[provider.name] = read_store(provider, resolved_ext_key)
            except LicensingError as exc:
                records[provider.name] = None
                if (
                    exc.reason == f"{provider.name}:corrupt"
                    and provider.name not in never_synced
                    and provider.read_raw() == b""
                ):
                    logger.info(
                        "licensing boot: %s store exists and is empty - nothing written to it yet, "
                        "so it is absent rather than corrupt",
                        provider.name,
                    )
                    continue
                logger.warning(
                    "licensing boot: %s store does not authenticate under this data dir's "
                    "key (%s) — treated as absent here, not as a rollback",
                    provider.name,
                    exc.reason,
                )

        # AN EMPTY CHAIN CANNOT BE BEHIND ITSELF. The anchor is only meaningful when
        # there is a head to anchor to: a stored verified_from_seq with no events is
        # a state left over from a re-provision, not evidence of a rollback, and it
        # used to produce exactly that verdict (chain:8 over an empty table).
        anchor_seq = (
            row.verified_from_seq
            if (row is not None and row.verified_from_seq is not None and head_row is not None)
            else None
        )
        verification = await chain_mod.verify_chain(
            session_factory,
            clock_key=resolved_key,
            verified_from_seq=anchor_seq,
        )
        # A CHAIN WRITTEN BY A NEWER SCHEMA IS NOT AN ACCUSATION. This build cannot say what its
        # own history means, so the device stops selling and keeps reading, exporting and backing
        # up. It is not tamper: nobody forged anything, and answering tamper here would put a
        # paying pharmacy's device into a state only support can clear because the vendor shipped
        # a newer build first.
        chain_schema_unknown = verification.unknown_schema_version
        if chain_schema_unknown is not None:
            logger.error(
                "licensing: this chain was written under schema version %s and this build knows "
                "older ones; the device is read-only until it is updated",
                chain_schema_unknown,
            )
        elif not verification.ok:
            # THE REF IS THE CAUSE'S IDENTITY, NOT ITS DESCRIPTION. _record_hard_incidents
            # de-duplicates on (event_type, ref), so a ref carrying head= and verified=
            # is a different ref on every boot: the standing flag wrote one event per
            # boot instead of one per cause. The comparison it made - which is what a
            # support call needs - goes to the log, where a diagnostic belongs.
            logger.error(
                "licensing: chain verification failed at seq %s (anchor=%s, head=%s, verified=%s)",
                verification.first_bad_seq,
                anchor_seq,
                verification.head_seq,
                verification.rows_verified,
            )
            incidents.append(("rollback_detected", f"chain:{verification.first_bad_seq}"))

        # --- directional head rules (P4 §3) -----------------------------------
        db_head_seq = verification.head_seq
        db_head_hash = verification.head_hash
        sync_state: dict[str, Any] = dict(row.external_sync_state) if row is not None else {}
        for name, record in records.items():
            ext_head = _record_head(record) if record else None
            if ext_head is None or db_head_seq is None or db_head_hash is None:
                continue
            ext_seq, ext_hash = ext_head
            if ext_seq > db_head_seq or (ext_seq == db_head_seq and ext_hash != db_head_hash):
                incidents.append(("rollback_detected", f"{name}:truncated_tail"))
        # A MISSING MIRROR IS A LOST WITNESS, NOT ALWAYS A WIPE (2026-12-26). A store that was
        # synced before and is now gone was treated as evidence of intent on its own, so a
        # Windows profile migration that lost the HKCU value while %ProgramData%\\PharmaOS\
        # license-store.json sat intact and in step still confined the device. The witness is a
        # REMAINING copy, not the number of copies: a store that is present, readable and not
        # ahead of the chain still vouches for the history, and losing the other one proves
        # nothing about it. The rule is deliberately not "one missing store is fine" - if every
        # remaining mirror is ahead of the database the truncated_tail incident above still
        # fires, because that is a rolled-back database and not a lost file, and if no copy is
        # left at all there is no witness and the accusation stands.
        missing = [
            provider.name
            for provider in external_providers
            if records.get(provider.name) is None and provider.name in sync_state
        ]
        if missing:
            witnesses = [
                provider.name
                for provider in external_providers
                if provider.name not in missing
                and (head := _record_head(records.get(provider.name) or {})) is not None
                and db_head_seq is not None
                and not (
                    head[0] > db_head_seq or (head[0] == db_head_seq and head[1] != db_head_hash)
                )
            ]
            if not witnesses:
                for name in missing:
                    incidents.append(("rollback_detected", f"{name}:wiped"))

        # --- high-water: never lowered; DB raised to any higher source --------
        highs = [
            value
            for value in (
                verification.db_high_water_utc,
                head_row[2] if head_row is not None else None,
                *(_record_high_water(record) for record in records.values() if record is not None),
            )
            if value is not None
        ]
        trusted_high_water = max(highs) if highs else None

        # --- clock rollback (the only immediate-lock clock rule) --------------
        # detected against the TRUSTED sources high-water, BEFORE now is folded
        # in (a boot's own now must never mask a rollback)
        # THE CLOCK RULE GETS ITS OWN FLOOR, AND IT IS NOT THE TABLE MAXIMUM. See
        # ChainVerification: the maximum keeps a forward-poisoned mark for ever, so a corrected
        # clock was accused permanently. The floor is rebuilt from the last activation - when it
        # HAPPENED, plus the marks written after it - and an activation that happened at a forward
        # clock is ignored until the clock comes back, so the cure cannot lock the device it is
        # curing. The EXPIRY ladder keeps using the table maximum below: a licence must not be un-
        # expired by a restored clock, and that is a different question from whether this device's
        # clock agrees with its own history.
        clock_floor = verification.post_activation_high_water_utc
        activation_at = verification.last_activation_observed_at
        if activation_at is not None and activation_at <= now:
            clock_floor = activation_at if clock_floor is None else max(clock_floor, activation_at)
        if clock_floor is None:
            clock_floor = trusted_high_water
        # A VERIFYING CHAIN THAT DISAGREES WITH THIS CLOCK IS NOT AN ACCUSATION. The same
        # comparison catches two different things: a rewritten history (the chain does not
        # verify - a tamper) and a clock that was set forward once and has come back (nobody
        # touched the history). The second used to answer `tamper`, set the durable flag, and
        # have no route back to selling.
        #
        # IT IS NOT A CHAIN EVENT, deliberately: `event_type` is a closed Literal and the only
        # timestamp available at append time is the jumped one, so a row would land in the
        # future and join the very high-water set this rule exists to escape. The observation
        # is durable on the licence row instead.
        clock_ahead_observed_at: datetime | None = None
        clock_ahead_behind: int | None = None
        # THE CORRECTION WINDOW, AND ITS PRECEDENCE, WRITTEN WHERE IT IS APPLIED (2026-12-28).
        # The window exists for ONE case: the only thing between the pharmacy and its till is a
        # wrong clock. Three rules follow from that and they are the whole of it:
        #   1. it is opened only on the boot that OBSERVES the corrected clock, and only when the
        #      chain verifies - a device whose history fails to verify is on the rollback path and a
        #      window is not its cure;
        #   2. a device holding a licence issued at or after its last activation is NOT in that
        #      case: the file is the stronger instrument and it has already cured the device, so a
        #      window there would put a three-day warning strip on a device in perfect order - and
        #      a warning nobody needs is how warnings stop being read;
        #   3. no licence payload at all means no window: `clock_ahead` outranking `unlicensed` is
        #      deliberate, and a window must not become the back door around it.
        # The budget is 72 hours once per rolling 365 days, counted from the chain's own grants
        # (licensing/clock_correction.py), so a device that farms the past gets under 1% of the
        # year.
        correction_until: datetime | None = None
        if clock_floor is not None and now < clock_floor - ROLLBACK_TOLERANCE:
            if verification.ok:
                clock_ahead_observed_at = now
                clock_ahead_behind = int((clock_floor - now).total_seconds())
                # "THE FILE IS THE CURE" IS A FACT ABOUT THE MARK, NOT ABOUT THE SIGNATURE DATE. A
                # file is signed before it is activated, so comparing its issue date to the
                # activation would call every healthy device uncured. What distinguishes the two
                # cases is which mark is ahead of the clock: when the FLOOR is the activation
                # itself, the device already holds a file activated at or after the disagreement
                # (activation.py:366-376 clears the observation on exactly that comparison, and a
                # forward-clock activation is ignored until the clock returns) - that device is
                # cured and needs no window. When the floor is a boot mark, nobody has been sent a
                # new file and the window is the cure.
                file_cure = (
                    stored_payload is not None
                    and activation_at is not None
                    and clock_floor <= activation_at
                )
                if stored_payload is not None and not file_cure:
                    grants = await _correction_grants(session)
                    window = clock_correction.open_window(grants, now)
                    if window is None:
                        allowed, why = clock_correction.may_grant(grants, now)
                        if allowed:
                            window = clock_correction.Correction(
                                granted_at=now, ends_at=now + clock_correction.WINDOW
                            )
                            incidents.append(
                                ("clock_correction", window.ends_at.isoformat(timespec="seconds"))
                            )
                            logger.warning(
                                "licensing: this device's clock came back and it is granted a "
                                "correction window until %s (72 hours, once per rolling 365 days)",
                                window.ends_at.isoformat(timespec="seconds"),
                            )
                        else:
                            logger.warning("licensing: no correction window: %s", why)
                    correction_until = window.ends_at if window is not None else None
                logger.warning(
                    "licensing: this device's clock is %ss behind its own verified history; "
                    "status is clock_ahead (not sellable) unless a correction window is open, "
                    "until a licence issued at or after the last activation is activated, or the "
                    "clock agrees with the history",
                    clock_ahead_behind,
                )
            else:
                incidents.append(("rollback_detected", "clock"))

        # --- update rule (P4 §3): high_water := max(old, now) — never lowered ---
        # folding now in is what makes a forward-poisoned clock STICK (and a
        # new-file activation is its only cure)
        high_water = max([*highs, now])

        # --- durable mirror: a RESTORE must not lower this ---------------------
        # The high-water used to live only in the database, so restoring an older
        # backup rolled it back and a restore could un-expire a lapsed licence.
        # The file in pgdata survives the restore; a database value behind it is a
        # restore rollback, not a legitimate lower value.
        # A MIRROR WITH NO INSTALL BEHIND IT IS NOT A ROLLBACK. On a virgin database (no
        # licence row, no chain head) a stale high-water file left by a previous install
        # raised `restore:high_water` and the product greeted a fresh activation with
        # `tamper` - the same false accusation as an unresolvable key, one file over. The
        # mirror protects an existing licence from being un-expired by a restore; with no
        # licence it protects nothing and accuses the installer.
        # WIPING THE STATE DIRECTORY DOES NOT MAKE A DEVICE NEW. It used to: with no row
        # and no chain head the durable mirror was skipped, so deleting the state and
        # restoring an older licence read as a first boot, the high-water was lowered to
        # the restored clock, and the mirror that exists to catch exactly that was the
        # one thing not consulted. Measured: a wiped device booted at now-2d recorded
        # high_water now-2d with the mirror saying now, and the next activation was
        # accepted as a new activation. The key file is what tells the two apart.
        virgin_install = row is None and head_row is None and not clock_key_preexisting
        # THE MIRROR IS READ WITH ITS OWN INTEGRITY CHECK, because the file is the only
        # thing that survives a restore and a bare timestamp cannot be told apart from an
        # edited one. `mirror_status` is what the file's MAC says about it, and it decides
        # which reading is available:
        #   valid / unsigned - usable. `unsigned` is every file written before this build:
        #                      re-signed at the next boot, never an accusation.
        #   forged           - parseable and the MAC does not match. THAT ALONE IS NOT
        #                      PROOF: the clock key rides the backup envelope, so an older
        #                      backup or a rotated key brings back a key the file was not
        #                      written under. The DIRECTION decides, below.
        #   unreadable       - present and not parseable (I/O error, truncated write): the
        #                      only honest "we do not know", and not an accusation here.
        #   absent           - no file: indistinguishable from an upgrade, so a log line.
        durable_high_water: datetime | None = None
        mirror_status = "absent"
        if not virgin_install:
            durable_high_water, mirror_status = highwater.read_checked(
                _highwater_dir(), resolved_key
            )
        # THE TWO DIRECTIONS ARE NOT SYMMETRICAL, AND ONLY ONE OF THEM IS AN ATTACK.
        #
        # AHEAD can only expire a licence EARLY: the effective mark rises, the device is
        # stricter than its data, and the worst outcome is a support call. That is what a
        # restore of an older backup leaves behind by design - the restore deliberately
        # keeps this file, because the file exists so a restore cannot UN-expire a lapsed
        # licence. So "ahead" is a DETECTED RESTORE, recorded and surfaced, not an
        # accusation. It used to be `rollback_detected`, a hard incident, `tamper`: every
        # legitimate restore of an older backup put the pharmacy on E-LIC-006.
        #
        # BEHIND cannot be evidence on its own: the database's mark legitimately runs ahead
        # of the file between a mark being committed and the file being advanced (measured:
        # a store sync and a boot that does not reach the write both do it). What can be
        # evidence is a file that is behind AND was rewritten - a forged one.
        #
        # AHEAD IS ONLY A RESTORE WHEN THERE IS A RESTORE TO READ. A database whose chain
        # is empty or fails verification is not a restore of an older backup, it is data
        # loss or an attack, and the mirror is the witness that the device has been here
        # before - so it is not a virgin install either. That case stays tamper.
        if durable_high_water is not None and durable_high_water > high_water:
            chain_is_intact = verification.ok and verification.head_seq is not None
            already_flagged = bool(row.tamper_flag) if row is not None else False
            if chain_is_intact and not already_flagged:
                incidents.append(("restore_detected", "restore:high_water"))
            else:
                incidents.append(("rollback_detected", "restore:high_water"))
            high_water = durable_high_water
        elif mirror_status == "forged":
            # Behind (or equal) and rewritten: the attack direction, and the one thing the
            # file's own integrity can prove that a bare timestamp could not.
            incidents.append(("rollback_detected", "mirror:forged"))
        elif mirror_status == "unreadable":
            logger.warning(
                "licensing boot: the high-water mirror is present and unreadable; the "
                "database mark is being used and the file will be rewritten"
            )
        elif mirror_status == "absent" and not virgin_install:
            logger.info("licensing boot: no high-water mirror on a device with a database mark")

        # --- per-source regression vs its own last-synced snapshot ------------
        anomaly_count = row.anomaly_count if row is not None else 0
        for name, record in records.items():
            if record is None:
                continue
            previous = sync_state.get(name)
            current_hw = _record_high_water(record)
            if isinstance(previous, dict) and current_hw is not None:
                previous_hw = previous.get("high_water")
                if isinstance(previous_hw, str):
                    previous_dt = _parse_iso(previous_hw)
                    if previous_dt is not None and current_hw < previous_dt:
                        anomaly_count += 1
                        incidents.append(("source_regression", name))
        if row is not None and not row.tamper_flag and anomaly_count >= ANOMALY_TAMPER_THRESHOLD:
            incidents.append(("rollback_detected", "anomaly_threshold"))

        persisted_tamper = bool(row.tamper_flag) if row is not None else False
        hard_incidents = [i for i in incidents if i[0] == "rollback_detected"]
        # AN ACCUSATION NEEDS SOMETHING TO HAVE BEEN ROLLED BACK FROM. A device with no
        # licence row and no chain head has never held a licence, so a hard incident on it
        # is evidence about the machine, not about this installation: it is recorded and
        # logged, but it cannot make the device tamper. This is the second guard, and it is
        # what keeps the rule honest for a store that authenticates under this key and then
        # fails its chain — that boot has a head row, so it is still tamper.
        # The witnesses are the device's OWN record that it has existed before: a licence
        # row, a chain head, or a clock key file that predates this boot. The key file is the
        # one that survives a wiped database
        # (`test_a_wiped_state_with_a_key_file_is_not_a_virgin_install`),
        # which is why it counts here even though it is not a row. A fresh install whose key
        # was minted by activation or a restore has it too, and that is correct: such a device
        # HAS local history, so an incident on it is still an accusation. What has no witness
        # at all is the machine that never held a licence, and only that one is excused.
        has_local_state = row is not None or head_row is not None or clock_key_preexisting
        tamper_flag = persisted_tamper or (bool(hard_incidents) and has_local_state)

        # --- withdrawn licence (licensing/revocation.py) ----------------------
        # Checked against the licence actually installed here, and read from the
        # database OR the pgdata mirror so a restore of an older backup cannot
        # bring a revoked licence back.
        revoked = await revocation.is_revoked(
            session, stored_payload.license_id if stored_payload is not None else None
        )

        # --- device binding: activation is not the only place it matters ------
        # A licence that verifies here was issued for a machine; this is where the
        # question "and is it THIS machine?" is asked. `unknown` (the collector
        # failed) is not a mismatch and refuses nothing: a sale must never stop
        # because our own identity collection did, and the e-receipt chain keys on
        # the same value.
        binding = evaluate_binding(
            licence_hwid=stored_payload.hwid if stored_payload is not None else None,
            machine_hwid=hwid,
        )
        mismatch_since = row.device_mismatch_since if row is not None else None
        binding_window: Window | None = None
        if binding.is_mismatch:
            licence_id_now = stored_payload.license_id if stored_payload is not None else None
            sightings: list[datetime] = []
            if mismatch_since is not None:
                sightings.append(mismatch_since)
            # THE CHAIN MAY ALREADY KNOW WHEN THIS WAS FIRST SEEN, and it is asked first.
            # `license_state` is an ordinary state table: restoring a database backup taken
            # before the first sighting takes the anchor with it, and a fresh anchor is a
            # fresh seven days - a window that never ends for whoever keeps an old backup.
            # The chain is the record a copy cannot quietly drop, so the earliest
            # `device_mismatch` event in it is the first sighting, whatever the row says.
            chain_sighting = await _first_sighting_in_chain(session)
            if chain_sighting is not None:
                sightings.append(chain_sighting)
            # AND A DATABASE RESTORE TAKES THE CHAIN WITH IT. The row and the chain are both
            # inside the backup, so a restore taken before the first sighting rolled both back
            # and the window started again - measured, 2026-12-29. The external stores live
            # outside the database and survive it, so the anchor is mirrored there too, under
            # the licence it belongs to. The EARLIEST of the three wins: a restore can only
            # lose sightings, never add an earlier one.
            for record in records.values():
                if record is None:
                    continue
                anchor_licence, anchor_since = _record_first_sighting(record)
                if anchor_since is not None and anchor_licence == licence_id_now:
                    sightings.append(anchor_since)
            if sightings:
                mismatch_since = min(sightings)
            else:
                # Genuinely the first sighting on this installation: start the window and leave a
                # chain event, which is what the line above reads back on every later boot.
                mismatch_since = now
                incidents.append(("device_mismatch", licence_id_now or ""))
            binding_window = mismatch_window(mismatch_since, now)

        # THE OBSERVATION OUTLIVES THE BOOT THAT MADE IT, and the earliest sighting wins: a
        # boot on which the rule does not fire no longer sees the disagreement, and the state
        # must not evaporate because the marks aged.
        persisted_clock_ahead = row.clock_ahead_observed_at if row is not None else None
        if clock_ahead_observed_at is None:
            clock_ahead_observed_at = persisted_clock_ahead
        elif persisted_clock_ahead is not None:
            clock_ahead_observed_at = min(clock_ahead_observed_at, persisted_clock_ahead)
        if clock_ahead_observed_at is None:
            clock_ahead_behind = None

        status = decide_status(
            payload=stored_payload,
            now_utc=now,
            high_water_utc=high_water,
            tamper=tamper_flag,
            key_lost=False,
            structure_error=False,
            revoked=revoked,
            # A TAMPER OUTRANKS THE CLOCK STATE. A forged mirror or a broken chain is an
            # accusation about the history itself, and answering `clock_ahead` there would
            # turn a real tamper into a state that a licence file cures.
            clock_ahead=clock_ahead_observed_at is not None and not tamper_flag,
            clock_correction=correction_until is not None and not tamper_flag,
            # THE CURE MUST BE ABLE TO LOWER THE EXPIRY LADDER. A device whose clock ran forward
            # once carries a mark in the future for ever; the floor rebuilt from its last genuine
            # activation is the only mark that says what actually happened here.
            expiry_high_water_utc=verification.post_activation_high_water_utc,
        )
        if chain_schema_unknown is not None:
            # Read-only, not a lock: reading, exporting and backup keep working.
            status = STATUS_READ_ONLY
        if binding_window is not None and binding_window.expired:
            # Read-only, not a lock: reading, exporting and backup keep working, so
            # the pharmacy's own records are never hostage, and a new file for this
            # machine clears it. Same shape as a revoked or expired licence.
            status = STATUS_READ_ONLY

        # --- persist the evaluation (same transaction the reads auto-began) ---
        fresh_row = (await session.execute(select(LicenseState).limit(1))).scalar_one_or_none()
        if fresh_row is None:
            fresh_row = LicenseState()
            session.add(fresh_row)
            await session.flush()
        # A flag may be PERSISTED only together with the event that explains it. The
        # incidents are written first, to the chain, and a failure to write them is
        # not swallowed: this boot still gates in memory (tamper_flag / status below
        # are what the runtime gets), but the row keeps what it had, so no durable
        # flag exists that no record accounts for. The chain-writer role is a
        # different database role from this session, so a single transaction across
        # both is not available; write-then-commit gives the same guarantee, because
        # an event with no flag is harmless and re-derived at the next evaluation.
        explained = True
        if hard_incidents:
            logger.warning(
                "licensing: tamper raised (persisted=%s) because: %s",
                persisted_tamper,
                ", ".join(f"{kind}:{ref}" for kind, ref in hard_incidents),
            )
            try:
                await _record_hard_incidents(
                    session,
                    session_factory,
                    resolved_key,
                    hard_incidents,
                    previously_flagged=persisted_tamper,
                    cleared_at=row.tamper_cleared_at if row is not None else None,
                    now=now,
                    high_water=high_water or now,
                    anomaly_count=anomaly_count,
                )
            except Exception:
                explained = False
                logger.exception(
                    "licensing: could not record the reason for a tamper flag; the device "
                    "is gated for this evaluation and the flag is not persisted"
                )
        persist_flag = tamper_flag if explained else persisted_tamper
        persist_status = status if explained else (previous_status or status)
        fresh_row.last_seen_utc = now
        fresh_row.high_water_utc = high_water
        fresh_row.tamper_flag = persist_flag
        fresh_row.anomaly_count = anomaly_count
        fresh_row.status = persist_status
        fresh_row.device_mismatch_since = mismatch_since
        fresh_row.clock_ahead_observed_at = clock_ahead_observed_at
        for name, record in records.items():
            if record is not None:
                sync_state[name] = _sync_entry(record, now)
        if stored_payload is not None:
            fresh_row.payload = stored_payload.to_canonical_dict()
            fresh_row.license_id = stored_payload.license_id
            fresh_row.customer_name = stored_payload.customer
            fresh_row.hwid = stored_payload.hwid
        persisted_high_water = fresh_row.high_water_utc
        await session.commit()
        # Only after the commit: the durable file follows committed state, and it
        # never moves backwards, so a restore that rolls the row back leaves the
        # file where it was.
        highwater.record_signed(_highwater_dir(), persisted_high_water, resolved_key)

        # --- chain events (incidents always; boot_seen throttled; P4 §1) ------
        if verification.ok:
            if chain_mod.high_water_advanced_since_last_event(
                verification.head_high_water_utc, high_water or now
            ):
                await _append(
                    session_factory,
                    resolved_key,
                    "boot_seen",
                    "boot",
                    now,
                    high_water or now,
                    "",
                    anomaly_count,
                )
            for event_type, ref in incidents:
                if event_type == "rollback_detected":
                    continue  # hard incidents were recorded before the row commit
                await _append(
                    session_factory,
                    resolved_key,
                    event_type,
                    "boot",
                    now,
                    high_water or now,
                    ref,
                    anomaly_count,
                )
            if previous_status is not None and previous_status != status:
                await _append(
                    session_factory,
                    resolved_key,
                    "state_changed",
                    "boot",
                    now,
                    high_water or now,
                    status,
                    anomaly_count,
                )

    # --- seed/resync ABSENT stores from the POST-APPEND head ------------------
    # (after the events above, a fresh install's boot_seen IS the anchor —
    # boot #2 sees a consistent world). Wiped stores are NOT rewritten: the
    # tamper evidence stays. Stale-present stores are rewritten without
    # penalty.
    resynced: list[str] = []
    if not tamper_flag and verification.ok:
        async with session_factory() as read_session:
            post_head = await chain_mod.current_head(read_session)
            # ITS OWN NAME, BECAUSE IT IS A DIFFERENT READ. This re-read of the row inside a
            # separate session was assigned to `fresh_row`, the row the evaluation persisted - so
            # mypy widened `fresh_row` back to LicenseState | None and reported the `fresh_row.kid`
            # the runtime state needs as a union-attr, a thousand lines after the None was ruled
            # out. The value read here is used for one thing, the anchor the external stores are
            # resynced against.
            post_head_row = (
                await read_session.execute(select(LicenseState).limit(1))
            ).scalar_one_or_none()
            current_verified_from = post_head_row.verified_from_seq if post_head_row else None
        for provider in external_providers:
            record = records[provider.name]
            if record is not None:
                # stale-present: behind the DB head → rewrite without penalty
                ext_head = _record_head(record)
                if (
                    ext_head is None
                    or db_head_seq is None
                    or ext_head[0] >= db_head_seq
                    or post_head is None
                ):
                    continue
                fresh = _canonical_record(
                    head_seq=post_head[0],
                    head_hash=post_head[1],
                    high_water=high_water or post_head[2] or now,
                    last_activation_rank=verification.last_activation_rank,
                    verified_from_seq=current_verified_from,
                    synced_at=now,
                    device_mismatch_since=mismatch_since,
                    device_mismatch_license_id=(
                        stored_payload.license_id if stored_payload is not None else None
                    ),
                )
                write_store(provider, resolved_ext_key, fresh)
                sync_state[provider.name] = _sync_entry(fresh, now)
                resynced.append(provider.name)
                continue
            if provider.name in sync_state:
                continue  # wiped — evidence, never rewritten
            if post_head is None:
                continue  # initialization: nothing to anchor yet
            seed = _canonical_record(
                head_seq=post_head[0],
                head_hash=post_head[1],
                high_water=high_water or post_head[2] or now,
                last_activation_rank=verification.last_activation_rank,
                verified_from_seq=current_verified_from,
                synced_at=now,
                device_mismatch_since=mismatch_since,
                device_mismatch_license_id=(
                    stored_payload.license_id if stored_payload is not None else None
                ),
            )
            write_store(provider, resolved_ext_key, seed)
            sync_state[provider.name] = _sync_entry(seed, now)
            resynced.append(provider.name)
        # --- the anchor the database cannot keep ------------------------------
        # A store seeded before the first sighting carries no anchor, so the anchor is written
        # into every store that does not already hold it. It is never written over a store that
        # is AHEAD of the database: that is the restore's own evidence, and the acceptance act
        # (POST /license/tamper/accept-restored-history) is the only thing allowed to reseal it.
        anchor_licence = stored_payload.license_id if stored_payload is not None else None
        if mismatch_since is not None and anchor_licence is not None:
            for provider in external_providers:
                record = records[provider.name]
                if record is None:
                    continue
                if provider.name in resynced:
                    # Already written this boot by the resync above, from the POST-APPEND head.
                    # Rewriting it from the pre-boot snapshot would put the old head back and
                    # undo the resync.
                    continue
                ext_head = _record_head(record)
                if ext_head is not None and db_head_seq is not None and ext_head[0] > db_head_seq:
                    continue
                held_licence, held_since = _record_first_sighting(record)
                if (
                    held_licence == anchor_licence
                    and held_since is not None
                    and held_since <= mismatch_since
                ):
                    continue
                anchored = dict(record)
                anchored["device_mismatch_since"] = iso_z(mismatch_since)
                anchored["device_mismatch_license_id"] = anchor_licence
                write_store(provider, resolved_ext_key, anchored)
                sync_state[provider.name] = _sync_entry(anchored, now)
                resynced.append(provider.name)
        # the row's high-water must also reflect the POST-APPEND head (the
        # boot_seen event carries it; a virgin boot's row would otherwise stay
        # NULL until the next boot)
        if post_head is not None:
            candidates = [value for value in (high_water, post_head[2]) if value is not None]
            if candidates:
                high_water = max(candidates)
        if resynced or post_head is not None:
            async with session_factory() as persist_session, persist_session.begin():
                persist_row = (
                    await persist_session.execute(select(LicenseState).limit(1))
                ).scalar_one_or_none()
                if persist_row is not None:
                    persist_row.external_sync_state = sync_state
                    persist_row.high_water_utc = high_water
    # ONE EXPRESSION PER REASON, built as a value rather than as a nested conditional. The
    # nested form is how the clock_ahead branch once ended up gated on the device-binding
    # window: a parenthesis in the wrong place reads as a measurement and is not one.
    if chain_schema_unknown is not None:
        diagnostic = f"chain_schema:{chain_schema_unknown}"
    elif binding_window is not None and binding_window.expired:
        diagnostic = DIAGNOSTIC_DEVICE_MISMATCH
    elif clock_ahead_observed_at is not None:
        diagnostic = (
            f"clock_ahead:clock:{clock_ahead_behind}"
            if clock_ahead_behind is not None
            else "clock_ahead"
        )
    elif hard_incidents:
        diagnostic = "tamper:" + "; ".join(f"{kind}:{ref}" for kind, ref in hard_incidents)
    elif any(kind == "restore_detected" for kind, _ in incidents):
        diagnostic = "restore:" + "; ".join(
            ref for kind, ref in incidents if kind == "restore_detected"
        )
    else:
        diagnostic = None
    runtime = build_runtime_state(
        status=status,
        payload=stored_payload,
        now_utc=now,
        high_water_utc=high_water,
        hwid=hwid,
        # The row this evaluation just loaded (or created): `kid` is written by activation and is
        # the only record of which key signed the licence that is running.
        signing_kid=fresh_row.kid,
        tamper_flag=tamper_flag,
        device_mismatch=binding_window is not None,
        device_mismatch_deadline=binding_window.deadline if binding_window is not None else None,
        # The screen shows the deadline, so a strip can say when selling stops again.
        clock_correction_until=correction_until,
        # A VERDICT THAT CANNOT NAME ITS CHECK IS A GUESS WEARING ONE. A tamper carries the
        # failing check and the two values it compared, on the status surface, not only in the
        # process log: `diagnostic: null` beside `status: tamper` tells an owner and a support
        # engineer nothing, and a verdict nobody can interrogate cannot be appealed.
        diagnostic=diagnostic,
    )
    set_state(runtime)
    return EvaluationOutcome(
        status=status,
        runtime=runtime,
        high_water_utc=high_water,
        tamper_flag=tamper_flag,
        anomaly_count=anomaly_count,
        key_lost=False,
        incidents=tuple(incidents),
        resynced=tuple(resynced),
    )


async def _key_lost_outcome(
    session: AsyncSession,
    *,
    now: datetime,
    hwid: str | None,
    keys: LicenseKeyRing | None = None,
    public_key: Any | None = None,
) -> EvaluationOutcome:
    """Missing keystore key WITH existing state ⇒ key_lost (E-LIC-008). The
    chain reference (last row's high_water_utc) stays readable for the
    re-activation acceptance rule; NOTHING is regenerated here (P4 §3). The
    stored payload's SIGNATURE is vendor-key material — verification still
    works, so the screen can show who the license belongs to."""
    row = (await session.execute(select(LicenseState).limit(1))).scalar_one_or_none()
    payload: LicensePayloadV1 | None = None
    if row is not None and row.signature:
        try:
            payload = verify_stored_payload(
                dict(row.payload), row.signature, kid=row.kid, keys=keys, public_key=public_key
            )
        except LicensingError:
            payload = None
    # THE MOST SEVERE CONDITION WINS. A device can be flagged AND keyless: the flag is
    # a persisted fact about the licence chain, the missing key is a fact about this
    # machine's keystore, and a missing key does not make a detected rollback go away.
    # Reporting key_lost alone dropped the flag, and with it the only screen that can
    # clear it - the recovery exists for exactly this person.
    tampered = bool(row.tamper_flag) if row is not None else False
    runtime = build_runtime_state(
        status=STATUS_TAMPER if tampered else STATUS_KEY_LOST,
        payload=payload,
        now_utc=now,
        high_water_utc=None,
        hwid=hwid,
        signing_kid=row.kid if row is not None else None,
        tamper_flag=tampered,
        diagnostic=DIAGNOSTIC_KEY_LOST if tampered else None,
    )
    set_state(runtime)
    return EvaluationOutcome(
        status=STATUS_TAMPER if tampered else STATUS_KEY_LOST,
        runtime=runtime,
        high_water_utc=None,
        tamper_flag=tampered,
        anomaly_count=0,
        key_lost=True,
        incidents=(("rollback_detected", "persisted_tamper_flag"),) if tampered else (),
        resynced=(),
    )


def _terminal_outcome(
    *,
    status: str,
    payload: LicensePayloadV1 | None,
    now: datetime,
    high_water: datetime | None,
    hwid: str | None,
    tamper_flag: bool,
    anomaly_count: int,
    incidents: tuple[tuple[str, str], ...],
    resynced: tuple[str, ...],
) -> EvaluationOutcome:
    runtime = build_runtime_state(
        status=status,
        payload=payload,
        now_utc=now,
        high_water_utc=high_water,
        hwid=hwid,
        tamper_flag=tamper_flag,
    )
    set_state(runtime)
    return EvaluationOutcome(
        status=status,
        runtime=runtime,
        high_water_utc=high_water,
        tamper_flag=tamper_flag,
        anomaly_count=anomaly_count,
        key_lost=False,
        incidents=incidents,
        resynced=resynced,
    )


async def _append(
    session_factory: async_sessionmaker[AsyncSession],
    clock_key: bytes,
    event_type: str,
    origin: str,
    observed_at: datetime,
    high_water: datetime,
    ref: str,
    anomaly_count: int,
    *,
    strict: bool = False,
) -> None:
    try:
        await chain_mod.append_clock_event(
            None,  # the chain-writer role; see activation.py
            clock_key=clock_key,
            event=LicenseClockEventV1(
                event_type=event_type,  # type: ignore[arg-type]
                origin=origin,  # type: ignore[arg-type]
                observed_at=observed_at,
                high_water_utc=high_water,
                ref=ref,
                anomaly_count=anomaly_count,
            ),
        )
    except Exception:
        # A ROUTINE event (boot_seen, state_changed) never blocks boot, but it is loud.
        # An event that EXPLAINS a flag is strict: the caller must know it was not
        # written, because a flag without its reason is a lockout nobody can diagnose.
        logger.exception("licensing: failed to append %s event", event_type)
        if strict:
            raise


async def _record_hard_incidents(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    clock_key: bytes,
    hard_incidents: list[tuple[str, str]],
    *,
    previously_flagged: bool,
    cleared_at: datetime | None,
    now: datetime,
    high_water: datetime,
    anomaly_count: int,
) -> None:
    """Write each hard incident once per episode, whether or not the chain verifies.

    A failed verification IS an incident; gating its record on verification passing
    discarded the reason in exactly the case it mattered. To keep a standing flag
    from writing an event on every boot and every 900-second evaluation: write on the
    false->true transition, and again only for a (type, ref) not yet recorded since
    the last clearance. `persisted_tamper_flag` is the row restating itself, never a
    new cause, so it is never written.
    """
    causes = [(k, r) for k, r in hard_incidents if r != "persisted_tamper_flag"]
    if previously_flagged:
        rows = await session.execute(
            text(
                "SELECT event_type, ref FROM license_clock_events "
                "WHERE event_type = 'rollback_detected' "
                "AND (CAST(:since AS timestamptz) IS NULL OR observed_at >= :since)"
            ),
            {"since": cleared_at},
        )
        recorded = {(r[0], r[1]) for r in rows.all()}
        causes = [c for c in causes if c not in recorded]
    for event_type, ref in causes:
        await _append(
            session_factory,
            clock_key,
            event_type,
            "boot",
            now,
            high_water,
            ref,
            anomaly_count,
            strict=True,
        )


def _canonical_record(
    *,
    head_seq: int | None,
    head_hash: str | None,
    high_water: datetime | None,
    last_activation_rank: tuple[datetime, int, int] | None,
    verified_from_seq: int | None,
    synced_at: datetime,
    device_mismatch_since: datetime | None = None,
    device_mismatch_license_id: str | None = None,
) -> dict[str, Any]:
    issued_at, license_id = (
        (last_activation_rank[0], license_id_str(*last_activation_rank[1:]))
        if last_activation_rank is not None
        else (None, None)
    )
    return {
        "high_water": iso_z(high_water) if high_water is not None else None,
        "head_seq": head_seq,
        "head_hash": head_hash,
        "last_activation_issued_at": iso_z(issued_at) if issued_at is not None else None,
        "last_activation_license_id": license_id,
        "verified_from_seq": verified_from_seq,
        "last_successful_sync_utc": iso_z(synced_at),
        # THE DEVICE-MISMATCH ANCHOR, OUTSIDE THE DATABASE (2026-12-29). The seven-day window
        # is anchored on the first sighting, and the row and the chain that carry it are both
        # inside the backup: restoring a backup taken before the first sighting rolled both
        # back, the next boot read a clean world, and the window started again - a copy that
        # keeps an old backup had a window that never ended. These stores live outside the
        # database (ProgramData + HKCU, or the POSIX state file), so a database restore keeps
        # them. It rides WITH the licence id because a window belongs to one licence on one
        # machine; an anchor left by a licence this device no longer runs must not be read as
        # this licence's first sighting.
        "device_mismatch_since": (
            iso_z(device_mismatch_since) if device_mismatch_since is not None else None
        ),
        "device_mismatch_license_id": device_mismatch_license_id,
    }


def _sync_entry(record: dict[str, Any], now: datetime) -> dict[str, Any]:
    return {
        "high_water": (
            record.get("high_water") if isinstance(record.get("high_water"), str) else None
        ),
        "head_seq": record.get("head_seq") if isinstance(record.get("head_seq"), int) else None,
        "synced_at": iso_z(now),
    }
