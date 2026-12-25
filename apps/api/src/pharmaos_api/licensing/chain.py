"""Append-only clock-event chain (P4 §1 — LOCK-1/LOCK-1b).

Append protocol (the plan's binding order):
    BEGIN (READ COMMITTED, set explicitly — REPEATABLE READ snapshots before
    the lock is taken and would read a stale head)
    → pg_advisory_xact_lock(740029001)          # Python holds it BEFORE reading
    → SELECT last seq / entry_hash              # under the lock
    → build event → entry_hash = HMAC(...)      # over the just-read head
    → INSERT (NEW.seq = last+1, NEW.prev_hash = last_hash)
    → trigger re-acquires the same lock (no-op) and VALIDATES ONLY — it never
      rewrites NEW.seq / NEW.prev_hash
    → COMMIT

The trigger makes the ordering/linkage invariants un-bypassable (even via raw
SQL); hash AUTHENTICITY is enforced by re-computation in verify_chain — a
forged row with a well-linked but wrong hash is detected (E-LIC-006), and
crafting a chain that VERIFIES requires the keystore key.
"""

import hmac
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharmaos_api.licensing.event import (
    KNOWN_EVENT_TYPES,
    SCHEMA_VERSION,
    LicenseClockEventV1,
    chain_entry_hash,
)
from pharmaos_api.licensing.payload import license_id_parts

logger = logging.getLogger(__name__)

ADVISORY_LOCK_ID = 740029001
GENESIS_SEQ = 1

HeadRow = tuple[int, str, datetime | None]

_HEAD_QUERY = text(
    "SELECT seq, entry_hash, high_water_utc FROM license_clock_events ORDER BY seq DESC LIMIT 1"
)


async def current_head(session: AsyncSession) -> HeadRow | None:
    """(seq, entry_hash, high_water_utc) of the newest row, or None on genesis."""
    head = (await session.execute(_HEAD_QUERY)).first()
    if head is None:
        return None
    high_water = _aware(head.high_water_utc)
    return int(head.seq), str(head.entry_hash), high_water


async def append_clock_event(
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    *,
    clock_key: bytes,
    event: LicenseClockEventV1,
    schema_version: int = SCHEMA_VERSION,
) -> tuple[int, str]:
    """Append one event under the double lock; returns (seq, entry_hash) — the
    new head, so callers can anchor external-store records without re-reading."""
    if session_factory is None:
        from pharmaos_api.db import get_chain_writer_session_factory

        session_factory = get_chain_writer_session_factory()
    async with session_factory() as session, session.begin():
        await session.execute(text("SET TRANSACTION ISOLATION LEVEL READ COMMITTED"))
        await session.execute(
            text("SELECT pg_advisory_xact_lock(CAST(:lock_id AS BIGINT))"),
            {"lock_id": ADVISORY_LOCK_ID},
        )
        head = await current_head(session)
        if head is None:
            seq = GENESIS_SEQ
            prev_hash: str | None = None
            prev_hash_bytes = b""
        else:
            head_seq, head_hash, _ = head
            seq = head_seq + 1
            prev_hash = head_hash
            prev_hash_bytes = bytes.fromhex(head_hash)
        entry = chain_entry_hash(clock_key, seq, prev_hash_bytes, event)
        await session.execute(
            text(
                "INSERT INTO license_clock_events "
                "(seq, schema_version, event_type, origin, observed_at, high_water_utc, ref, "
                " anomaly_count, prev_hash, entry_hash) "
                "VALUES (:seq, :schema_version, :event_type, :origin, :observed_at, "
                ":high_water_utc, :ref, :anomaly_count, :prev_hash, :entry_hash)"
            ),
            {
                "seq": seq,
                "schema_version": schema_version,
                "event_type": event.event_type,
                "origin": event.origin,
                "observed_at": event.observed_at,
                "high_water_utc": event.high_water_utc,
                "ref": event.ref,
                "anomaly_count": event.anomaly_count,
                "prev_hash": prev_hash,
                "entry_hash": entry,
            },
        )
    return seq, entry


@dataclass(frozen=True, slots=True)
class ChainVerification:
    ok: bool
    rows_verified: int
    first_bad_seq: int | None
    head_seq: int | None
    head_hash: str | None
    head_high_water_utc: datetime | None
    last_activation_rank: tuple[datetime, int, int] | None
    db_high_water_utc: datetime | None
    #: THE CLOCK RULE'S OWN FLOOR, and it is not the table maximum. A boot at a forward clock
    #: writes a mark in the future, and `db_high_water_utc` keeps it for ever, so a corrected clock
    #: is accused for the rest of the installation's life (measured 25 Dec 2026: activate, boot 300
    #: days forward, boot at the correct clock - tamper - activate a new file - active - and the
    #: next boot tamper again). The floor is rebuilt from the last activation instead: WHEN it
    #: happened (`observed_at`, not the licence's `issued_at`, which is in the past and would LOWER
    #: the floor) and the marks written after it. An activation that itself happened at a forward
    #: clock is ignored until the clock comes back, so the cure cannot lock the device it is
    #: curing.
    last_activation_seq: int | None = None
    last_activation_observed_at: datetime | None = None
    post_activation_high_water_utc: datetime | None = None
    # WHY verification failed, in its own field (never parsed out of text): one of
    # anchor_missing, genesis_has_prev_hash, missing_prev_hash, linkage_broken,
    # unreadable_event, hash_mismatch. None when ok.
    failure: str | None = None
    #: THE CHAIN WAS WRITTEN BY A NEWER SCHEMA THAN THIS BUILD KNOWS. This is NOT a failure: the
    #: rows may be perfectly intact and simply describe event types this build has never heard of.
    #: It is not an accusation either - nobody forged anything - so it must never become a hard
    #: incident. The boot enters a named read-only state: reading, exporting and backup keep
    #: working, and the device stops selling because this build cannot honestly say what its own
    #: history means.
    unknown_schema_version: int | None = None


async def verify_chain(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    clock_key: bytes,
    verified_from_seq: int | None,
) -> ChainVerification:
    """Re-compute every row hash in the window (seq > anchor) and check the
    linkage between consecutive rows; the anchor row's own linkage to the
    pre-seal history is taken as given (that is what the seal means). With no
    anchor the window starts at the genesis row, which must have a NULL
    prev_hash. Head and last-activation reference rows are read regardless of
    the window (the key_lost rule reads the head; the new-vs-old baseline reads
    the last activation)."""
    async with session_factory() as session:
        head = await current_head(session)

        anchor_hash: str | None = None
        if verified_from_seq is not None:
            anchor = (
                await session.execute(
                    text("SELECT entry_hash FROM license_clock_events WHERE seq = :seq"),
                    {"seq": verified_from_seq},
                )
            ).first()
            anchor_hash = str(anchor.entry_hash) if anchor is not None else None

        rows = (
            await session.execute(
                text(
                    "SELECT seq, schema_version, event_type, origin, observed_at, "
                    "high_water_utc, ref, anomaly_count, prev_hash, entry_hash "
                    "FROM license_clock_events "
                    "WHERE (CAST(:anchor AS BIGINT) IS NULL AND seq >= :genesis) "
                    "OR (CAST(:anchor AS BIGINT) IS NOT NULL AND seq > CAST(:anchor AS BIGINT)) "
                    "ORDER BY seq ASC"
                ),
                {"anchor": verified_from_seq, "genesis": GENESIS_SEQ},
            )
        ).all()

        last_activation = (
            await session.execute(
                text(
                    "SELECT high_water_utc, ref, seq, observed_at FROM license_clock_events "
                    "WHERE event_type = 'activation' ORDER BY seq DESC LIMIT 1"
                )
            )
        ).first()

        db_high_water = (
            await session.execute(text("SELECT max(high_water_utc) FROM license_clock_events"))
        ).scalar_one_or_none()
        post_activation_high_water = (
            await session.execute(
                text("SELECT max(high_water_utc) FROM license_clock_events WHERE seq > :from_seq"),
                {
                    "from_seq": (
                        int(last_activation.seq) if last_activation is not None else GENESIS_SEQ - 1
                    )
                },
            )
        ).scalar_one_or_none()

    def _fail(bad_seq: int | None, why: str) -> ChainVerification:
        return ChainVerification(
            ok=False,
            rows_verified=0,
            first_bad_seq=bad_seq,
            head_seq=head[0] if head is not None else None,
            head_hash=head[1] if head is not None else None,
            head_high_water_utc=head[2] if head is not None else None,
            last_activation_rank=None,
            db_high_water_utc=_aware(db_high_water),
            last_activation_seq=int(last_activation.seq) if last_activation is not None else None,
            last_activation_observed_at=(
                _aware(last_activation.observed_at) if last_activation is not None else None
            ),
            post_activation_high_water_utc=_aware(post_activation_high_water),
            failure=why,
        )

    if verified_from_seq is not None and verified_from_seq > 0 and anchor_hash is None:
        return _fail(verified_from_seq, "anchor_missing")  # the anchor row itself vanished

    expected_prev = anchor_hash
    rows_verified = 0
    for row in rows:
        seq = int(row.seq)
        # AN UNKNOWN VERSION IS REFUSED BEFORE THE ROW IS INTERPRETED, so a newer chain can never
        # be read with this build's older rules and produce a shorter trusted window.
        version = int(getattr(row, "schema_version", 1) or 1)
        if version not in KNOWN_EVENT_TYPES:
            logger.warning(
                "licensing: chain row %s was written under schema version %s; this build knows %s "
                "and will not interpret it",
                seq,
                version,
                sorted(KNOWN_EVENT_TYPES),
            )
            return ChainVerification(
                ok=False,
                rows_verified=rows_verified,
                first_bad_seq=None,
                head_seq=head[0] if head is not None else None,
                head_hash=head[1] if head is not None else None,
                head_high_water_utc=head[2] if head is not None else None,
                last_activation_rank=None,
                db_high_water_utc=_aware(db_high_water),
                last_activation_seq=None,
                last_activation_observed_at=None,
                post_activation_high_water_utc=None,
                failure=None,
                unknown_schema_version=version,
            )
        if seq == GENESIS_SEQ:
            if row.prev_hash is not None:
                return _fail(seq, "genesis_has_prev_hash")
            prev_bytes = b""
        else:
            if row.prev_hash is None:
                return _fail(seq, "missing_prev_hash")
            prev_bytes = bytes.fromhex(str(row.prev_hash))
        if expected_prev is not None and str(row.prev_hash) != expected_prev:
            return _fail(seq, "linkage_broken")
        event = _event_from_row(row)
        if event is None:
            return _fail(seq, "unreadable_event")
        expected = chain_entry_hash(clock_key, seq, prev_bytes, event)
        if not hmac.compare_digest(expected, str(row.entry_hash)):
            return _fail(seq, "hash_mismatch")
        expected_prev = str(row.entry_hash)
        rows_verified += 1

    last_activation_rank: tuple[datetime, int, int] | None = None
    if last_activation is not None and last_activation.high_water_utc is not None:
        license_id = str(last_activation.ref)
        issued_at = _aware(last_activation.high_water_utc)
        if issued_at is not None:
            last_activation_rank = (issued_at, *license_id_parts(license_id))

    return ChainVerification(
        ok=True,
        rows_verified=rows_verified,
        first_bad_seq=None,
        head_seq=head[0] if head is not None else None,
        head_hash=head[1] if head is not None else None,
        head_high_water_utc=head[2] if head is not None else None,
        last_activation_rank=last_activation_rank,
        db_high_water_utc=_aware(db_high_water),
        last_activation_seq=int(last_activation.seq) if last_activation is not None else None,
        last_activation_observed_at=(
            _aware(last_activation.observed_at) if last_activation is not None else None
        ),
        post_activation_high_water_utc=_aware(post_activation_high_water),
    )


def _event_from_row(row: Any) -> LicenseClockEventV1 | None:
    from pharmaos_api.licensing.event import EVENT_TYPES, ORIGINS

    event_type, origin = str(row.event_type), str(row.origin)
    if event_type not in EVENT_TYPES or origin not in ORIGINS:
        return None
    observed = _aware(row.observed_at)
    high_water = _aware(row.high_water_utc)
    if observed is None or high_water is None:
        return None
    try:
        return LicenseClockEventV1(
            event_type=event_type,  # type: ignore[arg-type]  # membership-checked above
            origin=origin,  # type: ignore[arg-type]  # membership-checked above
            observed_at=observed,
            high_water_utc=high_water,
            ref=str(row.ref or ""),
            anomaly_count=int(row.anomaly_count),
        )
    except ValidationError:
        return None


def _aware(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def high_water_advanced_since_last_event(
    head_high_water_utc: datetime | None, new_high_water: datetime
) -> bool:
    """Growth policy (P4 §1): boot_seen rows are appended only when the
    high-water advanced ≥ 1 hour since the last event (~≤8,760 rows/year);
    incidents/activations/state changes always append."""
    if head_high_water_utc is None:
        return True
    return (new_high_water - head_high_water_utc) >= timedelta(hours=1)
