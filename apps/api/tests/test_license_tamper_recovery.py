"""Clearing a tamper flag: deliberate, with a password, a reason, and a clock that agrees.

Why the flag cannot clear itself: `test_tamper_then_new_file_heals_reseal` proves that
clearing it as a side effect of re-activating the device's own licence lets a device
that rolled its clock back launder the rollback. A person can tell the difference; the
code at that point cannot.

So these tests pin the three conditions, and each one fails closed:
  - the caller's own password, re-verified rather than trusted from the session;
  - a written reason, which lands on the row and in the audit log with their name;
  - a clock at or past the high-water mark, because clearing while the clock is behind
    erases the evidence the flag exists to keep.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.licensing import recovery
from pharmaos_api.models import LicenseState, User


@pytest.fixture(autouse=True)
def _no_cause_standing(monkeypatch: pytest.MonkeyPatch) -> None:
    """This file is about the password, the reason, the clock and the record. Whether a
    cause still stands (chain, stores, key) is covered in tests/licensing/
    test_clear_looks_at_the_cause.py against a real chain; the shared scratch DB here
    holds other tests' chain rows, signed with other keys."""
    from pharmaos_api.licensing.chain import ChainVerification

    ok = ChainVerification(True, 0, None, None, None, None, None, None)

    async def _look(*_a: object, **_k: object):  # type: ignore[no-untyped-def]
        return ok, [], [], []

    monkeypatch.setattr(recovery, "_look", _look)


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def tampered(db_session: AsyncSession, owner_session: AsyncSession) -> LicenseState:
    """The device as it looks after a tamper detection: flagged, anomalies counted.

    The wipe runs on the OWNER connection (2026-12-21): app_user holds no DELETE on
    license_state by design - the licence row is exactly what a tampered device must
    not be able to rewrite. Setting up "a device that has already been flagged"
    therefore takes the owner's rights; the recovery path under test stays on
    db_session, which is the serving role.
    """
    await owner_session.execute(text("DELETE FROM license_state"))
    await owner_session.commit()
    # The audit log is append-only by design, so a previous run of this file leaves
    # rows behind and cannot be cleaned up. Each test discriminates by its own reason
    # string instead of counting all rows.
    row = LicenseState(
        license_id="LIC-TEST",
        hwid="HW-TEST",
        status="tamper",
        payload={},
        signature="",
        tamper_flag=True,
        anomaly_count=3,
        high_water_utc=dt.datetime.now(dt.UTC) - dt.timedelta(days=1),
    )
    db_session.add(row)
    await db_session.commit()
    return row


async def _reload(db_session: AsyncSession) -> LicenseState:
    return (
        await db_session.execute(
            select(LicenseState).execution_options(populate_existing=True).limit(1)
        )
    ).scalar_one()


async def test_a_password_and_a_reason_clear_it_and_the_record_says_who_and_why(
    db_session: AsyncSession, actor: User, tampered: LicenseState
) -> None:
    reason = f"clock was reset by the ISP {uuid.uuid4().hex[:8]}"
    result = await recovery.clear_tamper(
        db_session, actor=actor, password="Sup3r@dmin!", reason=reason
    )
    assert result["cleared"] is True
    assert result["reason"] == reason

    row = await _reload(db_session)
    assert row.tamper_flag is False
    assert row.status == "active"
    # The counter that produced the flag is reset with it, or the next evaluation
    # re-raises the flag and the clearance looks like it did nothing.
    assert row.anomaly_count == 0
    assert row.tamper_cleared_by == actor.id
    assert row.tamper_cleared_at is not None
    assert row.tamper_clear_reason == reason

    audit = (
        (
            await db_session.execute(
                text(
                    "SELECT actor_user_id, metadata FROM audit_logs"
                    " WHERE action = 'license.tamper_cleared'"
                    "   AND metadata->>'reason' = :r"
                ).bindparams(r=reason)
            )
        )
        .mappings()
        .all()
    )
    assert len(audit) == 1, "one clearance, one audit row"
    assert audit[0]["actor_user_id"] == actor.id
    assert audit[0]["metadata"]["reason"] == reason
    assert audit[0]["metadata"]["previous_status"] == "tamper"


async def test_a_wrong_password_changes_nothing(
    db_session: AsyncSession, actor: User, tampered: LicenseState
) -> None:
    with pytest.raises(ApiError) as exc:
        await recovery.clear_tamper(
            db_session, actor=actor, password="not-my-password", reason="let me in"
        )
    assert exc.value.code == ErrorCode.PERMISSION_DENIED
    row = await _reload(db_session)
    assert row.tamper_flag is True and row.status == "tamper"
    assert row.tamper_cleared_at is None


async def test_a_blank_reason_is_refused(
    db_session: AsyncSession, actor: User, tampered: LicenseState
) -> None:
    with pytest.raises(ApiError) as exc:
        await recovery.clear_tamper(db_session, actor=actor, password="Sup3r@dmin!", reason="   ")
    assert exc.value.code == ErrorCode.VALIDATION_FAILED
    assert (await _reload(db_session)).tamper_flag is True


async def test_a_clock_behind_the_high_water_is_refused_and_says_what_it_waits_for(
    db_session: AsyncSession, actor: User, tampered: LicenseState
) -> None:
    """Clearing while the clock is behind would erase the evidence the flag keeps."""
    ahead = dt.datetime.now(dt.UTC) + dt.timedelta(hours=6)
    await db_session.execute(
        text("UPDATE license_state SET high_water_utc = :t").bindparams(t=ahead)
    )
    await db_session.commit()

    state = await recovery.tamper_state(db_session)
    assert state["tampered"] is True
    assert state["waiting_until"] is not None, "the screen has to be able to say what it waits for"

    with pytest.raises(ApiError) as exc:
        await recovery.clear_tamper(
            db_session, actor=actor, password="Sup3r@dmin!", reason="trying anyway"
        )
    assert exc.value.code == ErrorCode.VALIDATION_FAILED
    assert exc.value.details["waiting_until"] == ahead.isoformat()
    row = await _reload(db_session)
    assert row.tamper_flag is True and row.tamper_cleared_at is None


async def test_a_device_that_is_not_flagged_has_nothing_to_clear(
    db_session: AsyncSession, actor: User, tampered: LicenseState
) -> None:
    await db_session.execute(
        text("UPDATE license_state SET tamper_flag = FALSE, status = 'active'")
    )
    await db_session.commit()
    with pytest.raises(ApiError) as exc:
        await recovery.clear_tamper(
            db_session, actor=actor, password="Sup3r@dmin!", reason="nothing wrong"
        )
    assert exc.value.code == ErrorCode.VALIDATION_FAILED
    assert "not flagged" in exc.value.message


async def test_the_clearance_is_visible_to_whoever_could_approve_it(
    db_session: AsyncSession, actor: User, tampered: LicenseState
) -> None:
    """A row nobody can see is not a record in the sense that mattered."""
    reason = f"ISP reset the clock {uuid.uuid4().hex[:8]}"
    await recovery.clear_tamper(db_session, actor=actor, password="Sup3r@dmin!", reason=reason)
    history = await recovery.clearance_history(db_session)
    # The machine is named: the question is "was THIS device cleared, by whom".
    assert history["hwid"] == "HW-TEST"
    first = next(row for row in history["clearances"] if row["reason"] == reason)
    assert first["by_username"] == actor.username
    assert first["by_user_id"] == str(actor.id)
    assert first["previous_status"] == "tamper"
    assert first["at"]
