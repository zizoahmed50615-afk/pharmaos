"""
A BUILD THAT MEETS A NEWER CHAIN REFUSES TO INTERPRET IT.

The event type is a closed Literal, so every new event type meets a validation error in the field,
on restored backups and on downgraded installers, and that error reads as a broken chain - a tamper,
on a paying pharmacy's device, because the vendor shipped a newer build first.

Each row now records the schema version it was written under. A build that meets a version it does
not know enters a named read-only state: reading, exporting and backing up keep working, the device
stops selling because this build cannot honestly say what its own history means, and nothing is
called a tamper. The downgrade bypass this closes: a reader that treated an unknown row as
valid-but-ignored would compute a SHORTER trusted window from a newer chain, which is the
anti-rollback feature undone by an old installer.
"""

from __future__ import annotations

from datetime import UTC, datetime

from pharmaos_api.licensing.state import evaluate_license
from pharmaos_api.security.keystore import get_clock_hmac_key
from tests.licensing.helpers import make_license
from tests.licensing.test_license_activation import VENDOR, _activate
from tests.licensing.test_license_state import FakeStore


def _now() -> datetime:
    return datetime.now(UTC)


async def _boot(factory, store, now):  # type: ignore[no-untyped-def]
    return await evaluate_license(
        factory, public_key=VENDOR.public_key(), external_providers=[store], now_utc=now
    )


async def test_a_newer_chain_is_a_named_read_only_state_and_not_a_tamper(  # noqa: E501
    licensing_fresh, keystore_per_test
) -> None:  # type: ignore[no-untyped-def]
    factory = licensing_fresh
    now = _now()
    store = FakeStore()
    await _activate(
        factory, make_license(VENDOR, license_id="LIC-2026-000001", issued_at=now), now=now
    )
    healthy = await _boot(factory, store, now)
    assert healthy.status == "active", healthy.status

    # a newer build appended a row under a schema this build does not know. The chain is
    # append-only, so the row is appended through the chain-writer role the product itself uses -
    # an UPDATE is refused by the table, which is the right shape for a historical record.
    from pharmaos_api.db import get_chain_writer_session_factory
    from pharmaos_api.licensing.chain import append_clock_event
    from pharmaos_api.licensing.event import LicenseClockEventV1

    await append_clock_event(
        get_chain_writer_session_factory(),
        clock_key=get_clock_hmac_key(),
        event=LicenseClockEventV1(
            event_type="boot_seen",
            origin="boot",
            observed_at=now,
            high_water_utc=now,
            ref="v2",
        ),
        schema_version=2,
    )

    newer = await _boot(factory, store, now)
    assert newer.status == "read_only", f"a newer chain answered {newer.status}"
    assert newer.tamper_flag is False, "nobody forged anything; a newer schema is not a tamper"
    assert newer.runtime.diagnostic == "chain_schema:2", newer.runtime.diagnostic
    # and the trusted mark was not lowered by misreading the newer chain
    assert newer.high_water_utc is not None
    assert newer.high_water_utc >= healthy.high_water_utc
