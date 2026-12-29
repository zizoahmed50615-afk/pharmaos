"""Device binding after activation: the rules, without a database.

The gap these pin down: activation compared the licence hwid to the machine's,
boot evaluation did not, so a copied install presented a licence that verified on
different hardware. The decision is pure on purpose — every branch that matters
is asserted here, including the one that must NOT refuse: a machine whose
identity cannot be read is `unknown`, never a mismatch, because a till that stops
selling because our collector failed is worse than a copy that runs a few more
days.
"""

from datetime import UTC, datetime, timedelta

import pytest

from pharmaos_api.licensing.device_binding import (
    DEVICE_MISMATCH_WINDOW,
    STATE_MATCH,
    STATE_MISMATCH,
    STATE_UNKNOWN,
    evaluate_binding,
    mismatch_window,
)
from pharmaos_api.licensing.hwid import HwidCollectionError, hwid_from_sources, legacy_fingerprints

NOW = datetime(2026, 12, 17, 21, 0, 0, tzinfo=UTC)

# A machine: board + cpu decide the current identity; disk and guid are accepted
# but not hashed (that is why a disk swap or a Windows reinstall keeps a file).
SOURCES = ("BOARD-SN-1", "CPU-1", "DISK-1", "GUID-1")
OTHER_SOURCES = ("BOARD-SN-2", "CPU-2", "DISK-2", "GUID-2")


def _current(sources: tuple[str, str, str, str] = SOURCES) -> str:
    return hwid_from_sources(*sources)


def _collector(sources: tuple[str, str, str, str]):
    return lambda: sources


def _failing_collector(reason: str = HwidCollectionError.INTERPRETER_MISSING):
    def _raise():
        raise HwidCollectionError(reason, ("baseboard", "processor"))

    return _raise


def test_a_licence_for_this_machine_matches() -> None:
    verdict = evaluate_binding(licence_hwid=_current(), machine_hwid=_current(), sources=SOURCES)
    assert verdict.state == STATE_MATCH
    assert verdict.tier == 1
    assert verdict.is_mismatch is False


def test_a_licence_for_another_machine_is_a_mismatch() -> None:
    verdict = evaluate_binding(
        licence_hwid=_current(OTHER_SOURCES),
        machine_hwid=_current(),
        sources=SOURCES,
        sources_provider=_collector(SOURCES),
    )
    assert verdict.state == STATE_MISMATCH
    assert verdict.is_mismatch is True


def test_a_legacy_file_still_matches_because_activation_accepts_it() -> None:
    """Every licence issued before 2026-12-14 was hashed from an older identity.
    Flagging those at boot would punish a paying pharmacy for a hash WE changed."""
    legacy = legacy_fingerprints(*SOURCES)
    assert legacy, "the legacy identity must be reproducible from these sources"
    label, legacy_hwid = legacy[0]
    verdict = evaluate_binding(licence_hwid=legacy_hwid, machine_hwid=_current(), sources=SOURCES)
    assert verdict.state == STATE_MATCH
    assert verdict.tier == 3
    assert verdict.label == label


def test_the_collector_is_only_consulted_when_the_identity_does_not_match() -> None:
    calls: list[int] = []

    def _counted():
        calls.append(1)
        return SOURCES

    evaluate_binding(licence_hwid=_current(), machine_hwid=_current(), sources_provider=_counted)
    assert calls == [], "the happy path must not pay for a PowerShell round trip"

    evaluate_binding(
        licence_hwid=_current(OTHER_SOURCES), machine_hwid=_current(), sources_provider=_counted
    )
    assert calls == [1]


def test_a_machine_that_cannot_be_read_is_unknown_and_never_a_mismatch() -> None:
    """The delicate case: no PowerShell, a placeholder serial, a locked-down box.
    Refusing here would accuse the customer of something we cannot see, and the
    e-receipt chain reads the same value."""
    verdict = evaluate_binding(
        licence_hwid=_current(OTHER_SOURCES),
        machine_hwid=None,
        sources_provider=_failing_collector(),
    )
    assert verdict.state == STATE_UNKNOWN
    assert verdict.is_mismatch is False
    assert verdict.reason == HwidCollectionError.INTERPRETER_MISSING


def test_no_licence_is_unknown_not_a_mismatch() -> None:
    verdict = evaluate_binding(licence_hwid=None, machine_hwid=_current(), sources=SOURCES)
    assert verdict.state == STATE_UNKNOWN
    assert verdict.reason == "no_licence_hwid"


def test_an_incomplete_collector_answer_is_unknown_not_a_mismatch() -> None:
    """`match_licence_hwid` raises when a serial is missing or a placeholder. A
    half-read machine is not evidence of a different one."""
    verdict = evaluate_binding(
        licence_hwid=_current(OTHER_SOURCES),
        machine_hwid=None,
        sources=("", "", "", ""),
    )
    assert verdict.state == STATE_UNKNOWN


def test_the_window_runs_seven_days_from_the_first_sighting() -> None:
    window = mismatch_window(NOW, NOW)
    assert window.deadline == NOW + DEVICE_MISMATCH_WINDOW
    assert window.expired is False
    assert window.days_left == 7


def test_the_window_still_allows_selling_the_day_before_it_ends() -> None:
    window = mismatch_window(NOW, NOW + timedelta(days=6, hours=23))
    assert window.expired is False
    assert window.days_left == 1


def test_the_window_blocks_the_day_after_it_ends() -> None:
    window = mismatch_window(NOW, NOW + timedelta(days=7, seconds=1))
    assert window.expired is True
    assert window.days_left == 0


def test_the_window_is_anchored_so_copying_the_install_again_does_not_restart_it() -> None:
    """A copy carries the anchor with it: the second copy's window started when
    the first one did, so copying the folder is not a way to buy more time."""
    first_sighting = NOW - timedelta(days=10)
    window = mismatch_window(first_sighting, NOW)
    assert window.expired is True
    assert window.since == first_sighting


@pytest.mark.parametrize("days", [0, 1, 6, 7, 8, 30])
def test_expiry_is_decided_by_the_deadline_not_by_the_day_count(days: int) -> None:
    window = mismatch_window(NOW, NOW + timedelta(days=days))
    assert window.expired is (days >= 7)


def test_the_clock_chain_accepts_the_new_event_type() -> None:
    """The chain event is the only record of the first sighting that a copy cannot
    quietly drop, so the event type has to exist in BOTH places: the closed
    pydantic schema and the database CHECK. They drifted once in review; this
    test and the next keep them together."""
    from pharmaos_api.licensing.event import EVENT_TYPES, LicenseClockEventV1

    assert "device_mismatch" in EVENT_TYPES
    event = LicenseClockEventV1(
        event_type="device_mismatch",
        observed_at=NOW,
        high_water_utc=NOW,
        origin="boot",
        ref="LIC-2026-000001",
    )
    assert event.event_type == "device_mismatch"


def test_the_migration_check_lists_every_event_type_the_schema_allows() -> None:
    """Read the migration and assert every type the pydantic schema accepts is also
    allowed by the DB CHECK. A type missing there fails at INSERT, at boot, on the
    customer's machine - not here."""
    from pathlib import Path

    from pharmaos_api.licensing.event import EVENT_TYPES

    # THE NEWEST MIGRATION THAT DEFINES THE CHECK, not one hard-coded file. The type list moved on
    # 2026-12-27 (clock_correction) and this test kept reading the December 17 file, so a type the
    # schema accepts and the CHECK refuses would have shipped green: the guard has to read the
    # constraint that is actually installed, which is the last migration to redefine it.
    migrations = sorted(
        (Path(__file__).resolve().parents[4] / "supabase" / "migrations").glob("*.sql")
    )
    defining = [
        m for m in migrations if "chk_license_clock_event_type" in m.read_text(encoding="utf-8")
    ]
    assert defining, "no migration defines chk_license_clock_event_type"
    migration = defining[-1]
    sql = migration.read_text(encoding="utf-8")
    check_block = sql.split("chk_license_clock_event_type CHECK (", 1)[1]
    for event_type in EVENT_TYPES:
        assert (
            f"'{event_type}'" in check_block
        ), f"{event_type} is allowed by the schema but not by the CHECK"


def test_the_state_module_resolves_every_status_constant_it_uses() -> None:
    """A status constant used in a branch no test reaches is a NameError waiting
    for the one boot that hits it — and the broad except around the evaluation
    would turn that into STATUS_ERROR, which looks like tamper. This walks the
    module's source and asserts every STATUS_* name it references is actually
    importable from it. Found this way: `status = STATUS_READ_ONLY` was added for
    the expired-mismatch branch while only STATUS_ERROR and STATUS_KEY_LOST were
    imported."""
    import ast
    from pathlib import Path

    from pharmaos_api.licensing import state as state_mod

    source = Path(state_mod.__file__).read_text(encoding="utf-8")
    referenced = {
        node.id
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Name) and node.id.startswith("STATUS_")
    }
    assert referenced, "the scan must find the constants, or it proves nothing"
    missing = sorted(name for name in referenced if not hasattr(state_mod, name))
    assert missing == [], f"used but not importable: {missing}"
