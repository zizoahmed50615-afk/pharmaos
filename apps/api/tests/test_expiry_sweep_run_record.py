"""What the sweep's header line is allowed to claim.

`inventory.last_sweep` reads «آخر حجر تلقائي: {date}» - the last AUTOMATIC quarantine.
It was derived from the stock ledger: MAX(created_at) of the expiry_writeoff movements
reasoned 'expiry_sweep'. Two things were wrong with that, and both are the screen
telling a pharmacist something untrue:

  * the manual button calls the same service and writes the same reason, so a human
    pressing it moved a line that says "automatic";
  * a sweep that finds nothing writes no movement at all, so a shelf where nothing
    expires for a week read «last automatic sweep: 7 days ago» while the cadence ran
    every midnight. Silence read as failure.

A run is a fact about the job; a movement is a fact about a batch. The label needs the
first, so the sweep records one row per invocation (`maintenance_runs`), including the
invocations that quarantined nothing.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, User
from pharmaos_api.services import inventory_service
from pharmaos_api.timeutil import pharmacy_local, pharmacy_today


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _medication(db_session: AsyncSession) -> uuid.UUID:
    med = Medication(trade_name=f"SweepMed {uuid.uuid4().hex[:6]}", trade_name_ar="دواء الحجر")
    db_session.add(med)
    await db_session.commit()
    return med.id


async def _expired_batch(
    db_session: AsyncSession, actor: User, branch: Branch, medication_id: uuid.UUID
) -> uuid.UUID:
    """A batch received while fresh, then back-dated past its expiry."""
    batch = await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=medication_id,
        batch_number=f"SWEEP-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=30),
        quantity=Decimal(5),
        purchase_price=Decimal("2.00"),
    )
    await db_session.execute(
        text("UPDATE medication_batches SET expiry_date = :d WHERE id = :i").bindparams(
            d=pharmacy_today() - dt.timedelta(days=1), i=batch.id
        )
    )
    await db_session.commit()
    return batch.id


async def _runs(db_session: AsyncSession, newest: int) -> list[tuple[str, str]]:
    """The newest `newest` runs, newest first.

    Read by position rather than by a timestamp window: the suite shares one database and
    one table, and `ran_at` defaults to the TRANSACTION's start, which is earlier than any
    `now()` this test takes after the session opened - so a `ran_at >= since` filter
    silently drops the first row of the very run it is looking for.
    """
    rows = (
        await db_session.execute(
            text(
                "SELECT trigger, outcome->>'swept' FROM maintenance_runs "
                "WHERE job = 'expiry_sweep' ORDER BY ran_at DESC, id DESC LIMIT :n"
            ).bindparams(n=newest)
        )
    ).all()
    return [(r[0], r[1]) for r in rows]


async def _label(db_session: AsyncSession, branch: Branch) -> str | None:
    data = await inventory_service.expiry_alerts(db_session, branch_id=branch.id)
    return data["last_sweep_at"]


async def test_a_manual_run_does_not_move_the_automatic_label(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A person pressing the button must not make the line say the product did it."""
    await _expired_batch(db_session, actor, branch, await _medication(db_session))
    before = await _label(db_session, branch)

    out = await inventory_service.expiry_sweep(
        db_session, allowed_branch_ids=[branch.id], trigger="manual"
    )
    await db_session.commit()
    assert out["swept"] == 1

    assert (
        await _label(db_session, branch) == before
    ), "a manual sweep moved «آخر حجر تلقائي»: the label claims the cadence did what a person did"
    assert await _runs(db_session, 1) == [("manual", "1")], "the manual run was not recorded"


async def test_a_sweep_that_finds_nothing_still_records_the_run(
    db_session: AsyncSession, branch: Branch
) -> None:
    """Three sweeps over an empty shelf are three runs, not silence."""
    before = await _label(db_session, branch)
    for _ in range(3):
        # Scoped to this fresh branch, so "found nothing" is this test's own fact rather
        # than a claim about whatever else the shared database is holding.
        out = await inventory_service.expiry_sweep(
            db_session, allowed_branch_ids=[branch.id], trigger="auto"
        )
        await db_session.commit()
        assert out["swept"] == 0

    after = await _label(db_session, branch)
    assert after is not None and after != before, (
        "three automatic sweeps left the header where it was, so a shelf where nothing "
        "expires reads as a cadence that stopped"
    )
    assert await _runs(db_session, 3) == [("auto", "0")] * 3


async def test_an_automatic_run_that_quarantines_moves_the_label(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The good case the other two are not allowed to break."""
    await _expired_batch(db_session, actor, branch, await _medication(db_session))
    out = await inventory_service.expiry_sweep(
        db_session, allowed_branch_ids=[branch.id], trigger="auto"
    )
    await db_session.commit()
    assert out["swept"] == 1
    label = await _label(db_session, branch)
    assert label is not None
    # THE LABEL IS A UTC INSTANT; THE PHARMACY'S DAY IS NOT THE MACHINE'S. The stored value came
    # back as 2026-12-21T22:47:36+00:00 while Cairo was already on the 22nd, so comparing its date
    # with pharmacy_today() went red for the two hours a night when the two disagree - measured in
    # the certification run at 00:47 Cairo on 22 Dec. The day is asked for the way the product
    # defines it, in the device timezone, not the way the machine happens to be set.
    assert (
        pharmacy_local(dt.datetime.fromisoformat(label)).date() == pharmacy_today()
    ), f"the sweep label says {label} and the pharmacy's day is {pharmacy_today()}"
    assert await _runs(db_session, 1) == [("auto", "1")]
