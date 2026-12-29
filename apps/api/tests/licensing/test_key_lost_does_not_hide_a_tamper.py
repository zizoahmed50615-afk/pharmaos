"""The most severe condition wins: a missing key does not erase a detected rollback.

Found on a real server: a device came up `key_lost` while its licence row still carried
tamper_flag. `_key_lost_outcome` built the runtime with status=key_lost and
tamper_flag=False without consulting the row, so the flag disappeared from the only
state the shell gates on - and with it the screen that can clear it.

The two facts are independent: the flag is a persisted statement about the licence
chain, the missing key is a statement about this machine's keystore. Reporting the
lesser one alone told the pharmacy the wrong story and removed its way out.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.licensing import runtime
from pharmaos_api.licensing.state import _key_lost_outcome
from pharmaos_api.models import LicenseState


async def _row(session: AsyncSession, *, flagged: bool) -> None:
    row = (
        await session.execute(__import__("sqlalchemy").select(LicenseState).limit(1))
    ).scalar_one_or_none()
    if row is None:
        session.add(LicenseState(id=uuid.uuid4(), status="active", tamper_flag=flagged))
    else:
        row.tamper_flag = flagged
    await session.commit()


async def test_a_flagged_device_reports_tamper_even_with_no_key(db_session: AsyncSession) -> None:
    await _row(db_session, flagged=True)
    outcome = await _key_lost_outcome(
        db_session,
        now=__import__("datetime").datetime.now(__import__("datetime").UTC),
        hwid="PHAR-AAAA-BBBB-CCCC-DDDD",
    )
    assert outcome.status == runtime.STATUS_TAMPER
    assert outcome.tamper_flag is True
    assert outcome.runtime.diagnostic == runtime.DIAGNOSTIC_KEY_LOST
    # It is still a key-lost device: the key is what has to be restored, and the
    # caller keeps that fact.
    assert outcome.key_lost is True


async def test_an_unflagged_device_still_reports_key_lost(db_session: AsyncSession) -> None:
    await _row(db_session, flagged=False)
    outcome = await _key_lost_outcome(
        db_session,
        now=__import__("datetime").datetime.now(__import__("datetime").UTC),
        hwid="PHAR-AAAA-BBBB-CCCC-DDDD",
    )
    assert outcome.status == runtime.STATUS_KEY_LOST
    assert outcome.tamper_flag is False
    assert outcome.runtime.diagnostic is None
