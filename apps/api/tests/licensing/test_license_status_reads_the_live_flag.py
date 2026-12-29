"""The gate and the tamper screen must agree about one fact.

The defect this pins, found on a real server: with tamper_flag written to the licence
row, GET /license/tamper answered tampered true while GET /license/status answered
active, because status is built from the in-memory snapshot (written at boot and on
activation only) and the tamper screen reads the row live. The shell gates on status,
so the recovery screen could never open - and a tampered licence kept reporting active
for the life of the process.

Three properties, each of which has to hold on its own:
  1. a flagged row turns a clean snapshot into tamper;
  2. nothing turns a tamper snapshot back into clean - clearing is a person's audited
     act, never a side effect of reading;
  3. a database that cannot be read leaves the snapshot exactly as it was, because a
     gate that fails closed on a connection blip takes a paying pharmacy offline.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.licensing import recovery, runtime
from pharmaos_api.models import LicenseState


def _snapshot(status: str = runtime.STATUS_ACTIVE) -> runtime.LicenseRuntimeState:
    return runtime.LicenseRuntimeState(status=status, hwid="PHAR-AAAA-BBBB-CCCC-DDDD")


async def _set_flag(session: AsyncSession, *, flagged: bool) -> None:
    """Set the persisted flag on the singleton licence row, creating it if absent."""
    row = (await session.execute(select(LicenseState).limit(1))).scalar_one_or_none()
    if row is None:
        row = LicenseState(id=uuid.uuid4(), status="active", tamper_flag=flagged)
        session.add(row)
    else:
        row.tamper_flag = flagged
    await session.commit()


async def test_a_flagged_row_makes_the_snapshot_say_tamper(db_session: AsyncSession) -> None:
    await _set_flag(db_session, flagged=True)
    view = await recovery.live_view(db_session, _snapshot())
    assert view.status == runtime.STATUS_TAMPER
    assert view.tamper_flag is True
    # Everything else the card shows survives the correction.
    assert view.hwid == "PHAR-AAAA-BBBB-CCCC-DDDD"


async def test_a_clean_row_leaves_the_snapshot_alone(db_session: AsyncSession) -> None:
    await _set_flag(db_session, flagged=False)
    view = await recovery.live_view(db_session, _snapshot())
    assert view.status == runtime.STATUS_ACTIVE
    assert view.tamper_flag is False


async def test_reading_never_clears_a_flag(db_session: AsyncSession) -> None:
    """One direction only: the row may flag, it may never unflag."""
    await _set_flag(db_session, flagged=False)
    tampered = _snapshot(runtime.STATUS_TAMPER)
    view = await recovery.live_view(db_session, tampered)
    assert view is tampered


async def test_an_unreadable_database_keeps_the_snapshot_as_it_was(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _boom(_session: object) -> None:
        raise RuntimeError("connection refused")

    monkeypatch.setattr(recovery, "_singleton", _boom)
    snapshot = _snapshot()
    view = await recovery.live_view(object(), snapshot)  # type: ignore[arg-type]
    assert view is snapshot
