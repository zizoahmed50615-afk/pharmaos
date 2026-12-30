"""A branch nobody uses any more must not hold the whole device at "not ready".

THE DEFECT THIS IS WRITTEN FROM, found in verdict run 52647466943: the first-run readiness test
failed on a shared database with `open_blocking == ['pharmacy_identity']`, and the reason was a
settings row left behind by another branch. Looking at the check itself showed the half that is not
a test artefact: `_identity_check` counts EVERY `settings` row that is not itself deleted, but it
counts the branches it compares them with by `Branch.is_deleted = false`. So a branch that was
created, given settings, and then deleted keeps a row that the check still demands be complete -
and the screen the check offers (`set_pharmacy_identity`) lists live branches only, so there is
nothing to fix and no way to finish setup. A pharmacy that opens a second branch, decides against
it, and deletes it would be stuck at "not ready" on day one.

WHAT IS ASSERTED: two complete branches, one of them soft-deleted, is a device that is ready; a
live branch with incomplete settings is still not ready (so the fix narrows the rule to the
branches that exist without weakening it).
"""

from __future__ import annotations

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Settings
from pharmaos_api.services import first_run_readiness


def _check(report: dict, key: str) -> dict:
    return next(c for c in report["checks"] if c["key"] == key)


async def _branch_with_settings(db_session: AsyncSession, *, complete: bool = True) -> Branch:
    branch = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(branch)
    await db_session.flush()
    db_session.add(
        Settings(
            branch_id=branch.id,
            pharmacy_name="صيدلية النور",
            address="١٢ شارع الجمهورية، أسيوط" if complete else "",
            tax_registration_no="123456789" if complete else "",
        )
    )
    await db_session.commit()
    return branch


async def test_a_deleted_branch_does_not_hold_the_device_at_not_ready(
    db_session: AsyncSession,
) -> None:
    """The deleted branch's settings row is not the device's paper any more."""
    await db_session.execute(text("DELETE FROM settings"))
    await db_session.commit()

    live = await _branch_with_settings(db_session)
    # The branch that is deleted never got its identity: a branch created for a second counter that
    # the owner then decided against. That is the row that held the device at not_ready.
    gone = await _branch_with_settings(db_session, complete=False)
    await db_session.execute(
        text("UPDATE branches SET is_deleted = TRUE WHERE id = :b"), {"b": gone.id}
    )
    await db_session.commit()

    report = await first_run_readiness.build(db_session)
    identity = _check(report, "pharmacy_identity")

    assert identity["status"] == first_run_readiness.VERIFIED, (
        "a soft-deleted branch's settings row kept the device at not_ready: "
        f"{identity['facts']} - the screen it offers lists live branches only, "
        "so nothing can fix it"
    )
    assert first_run_readiness.CHECK_IDENTITY not in report["open_blocking"], report[
        "open_blocking"
    ]
    assert live.id is not None


async def test_a_live_branch_with_incomplete_settings_still_blocks(
    db_session: AsyncSession,
) -> None:
    """The narrowed rule is still the rule: every branch that exists must print its own name."""
    await db_session.execute(text("DELETE FROM settings"))
    await db_session.commit()

    await _branch_with_settings(db_session)
    await _branch_with_settings(db_session, complete=False)

    report = await first_run_readiness.build(db_session)
    identity = _check(report, "pharmacy_identity")

    assert identity["status"] == first_run_readiness.PENDING, identity
    assert first_run_readiness.CHECK_IDENTITY in report["open_blocking"], report["open_blocking"]
