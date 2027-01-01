"""The sweep's lock is bounded to one chunk, measured from a second connection.

`expiry_sweep` marks past-expiry ACTIVE batches 'expired'. It used to select every matching
batch with `with_for_update()` and hold all of them until its transaction ended - and the
tills sell from the same rows. At the measured 1.55 ms per swept lot, a 7,000-lot switchover
blocked selling for about eleven seconds in the busiest moment a pharmacy has.

The fix commits per chunk, so the lock covers a bounded set at a time. What follows is the
proof, and it is a measurement rather than a reading of the code: while the sweep is paused
in the middle of its first chunk - its locks taken and not yet committed - a second
connection takes the row lock a sale takes on a batch the sweep has NOT reached, and it must
get it. Then the sweep finishes and the batches it has passed are free as well.

The chunk size is monkeypatched down so the test stays cheap; the mechanism is the loop, and
`EXPIRY_SWEEP_CHUNK`'s own value is asserted separately with the reason written beside it.
"""

import asyncio
import datetime as dt
import time
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, User
from pharmaos_api.services import inventory_service
from pharmaos_api.timeutil import pharmacy_today

LOTS = 12
CHUNK = 5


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


async def _expired_lots(
    db_session: AsyncSession, actor: User, branch: Branch, count: int
) -> list[uuid.UUID]:
    """`count` lots received fresh, then back-dated past their expiry, all on one branch."""
    med = Medication(trade_name=f"LockMed {uuid.uuid4().hex[:6]}", trade_name_ar="دواء القفل")
    db_session.add(med)
    await db_session.commit()
    ids: list[uuid.UUID] = []
    for i in range(count):
        batch = await inventory_service.receive_stock(
            db_session,
            actor=actor,
            branch_id=branch.id,
            medication_id=med.id,
            batch_number=f"LOCK-{i}-{uuid.uuid4().hex[:6]}",
            expiry_date=pharmacy_today() + dt.timedelta(days=30),
            quantity=Decimal(10),
            purchase_price=Decimal("2.00"),
        )
        ids.append(batch.id)
    await db_session.execute(
        text("UPDATE medication_batches SET expiry_date = :d WHERE id = ANY(:ids)").bindparams(
            d=pharmacy_today() - dt.timedelta(days=1), ids=ids
        )
    )
    await db_session.commit()
    return ids


async def _sale_takes_the_row(conn: AsyncSession, batch_id: uuid.UUID) -> float:
    """The row lock a sale takes to take stock, timed.

    `SELECT ... FOR UPDATE` then the decrement is the shape the sale path uses to hold a
    batch while it sells from it; what this measures is whether that lock is free.
    """
    started = time.monotonic()
    await conn.execute(
        text("SELECT id FROM medication_batches WHERE id = :i FOR UPDATE").bindparams(i=batch_id)
    )
    await conn.execute(
        text("UPDATE medication_batches SET quantity = quantity - 1 WHERE id = :i").bindparams(
            i=batch_id
        )
    )
    await conn.commit()
    return time.monotonic() - started


async def test_a_lot_the_sweep_has_not_reached_is_sellable_while_the_sweep_runs(
    db_session: AsyncSession,
    owner_session: AsyncSession,
    actor: User,
    branch: Branch,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The measurement the row exists for.

    The sweep is paused at the START OF ITS SECOND CHUNK: the first chunk is committed (its lots
    are expired and their locks are gone) and the second chunk's rows are locked and uncommitted.
    That is the middle of a sweep, and it is where the old shape held every remaining lot.

    From a second connection, which sees only committed state, the probe asks for an ACTIVE lot
    nobody is holding - `FOR UPDATE SKIP LOCKED` returns one only if one is free - and then takes
    the sale's row lock on it. Under the old shape this returns nothing at all, because one
    `SELECT ... FOR UPDATE` had locked every matching row for the sweep's whole duration.
    """
    monkeypatch.setattr(inventory_service, "EXPIRY_SWEEP_CHUNK", CHUNK)
    ids = await _expired_lots(db_session, actor, branch, LOTS)

    at_second_chunk = asyncio.Event()
    released = asyncio.Event()
    real_recompute = inventory_service.recompute_cached_quantity
    calls = {"n": 0}

    async def paused_recompute(session: object, branch_id: object, medication_id: object) -> None:
        calls["n"] += 1
        if calls["n"] == CHUNK + 1:
            # Chunk one is committed and chunk two's rows are locked. This is the window the tills
            # used to wait behind for the whole sweep.
            at_second_chunk.set()
            await released.wait()
        await real_recompute(session, branch_id, medication_id)  # type: ignore[arg-type]

    monkeypatch.setattr(inventory_service, "recompute_cached_quantity", paused_recompute)

    sweep = asyncio.create_task(
        inventory_service.expiry_sweep(db_session, allowed_branch_ids=[branch.id], trigger="manual")
    )
    try:
        await asyncio.wait_for(at_second_chunk.wait(), timeout=30)
        await owner_session.execute(text("SET LOCAL lock_timeout = '3s'"))
        # A LOT NOBODY HOLDS, ASKED OF THE DATABASE. SKIP LOCKED is the question "is there an
        # active lot free right now", and the answer has to be a row.
        free = (
            await owner_session.execute(
                text(
                    "SELECT id FROM medication_batches"
                    " WHERE id = ANY(:ids) AND status = 'active'"
                    " FOR UPDATE SKIP LOCKED LIMIT 1"
                ).bindparams(ids=ids)
            )
        ).scalar_one_or_none()
        assert free is not None, (
            "no active lot was free while the sweep was mid-way: the sweep is holding every "
            "matching row, which is the defect this row exists for"
        )
        await owner_session.commit()
        elapsed = await _sale_takes_the_row(owner_session, free)
        print(f"measured: a sale on an unreached lot took {elapsed * 1000:.0f}ms mid-sweep")
        assert elapsed < 1.0, (
            f"a sale on a lot the sweep had not reached waited {elapsed:.2f}s behind the sweep: "
            "the lock is not bounded to the chunk"
        )
    finally:
        released.set()
        out = await asyncio.wait_for(sweep, timeout=60)

    assert out["swept"] == LOTS, f"the sweep reported {out['swept']} of {LOTS} lot(s)"
    # AND THE LOTS IT PASSED ARE FREE TOO: their locks went with the commit that ended their chunk.
    swept = (
        (
            await db_session.execute(
                text(
                    "SELECT id FROM medication_batches WHERE id = ANY(:ids) AND status = 'expired'"
                ).bindparams(ids=ids)
            )
        )
        .scalars()
        .all()
    )
    assert len(swept) == LOTS
    await owner_session.execute(text("SET LOCAL lock_timeout = '3s'"))
    after = await _sale_takes_the_row(owner_session, swept[0])
    print(f"measured: a sale on an already-swept lot took {after * 1000:.0f}ms")
    assert after < 1.0, f"a lot the sweep had already passed stayed locked for {after:.2f}s"


def test_the_chunk_is_a_lock_bound_and_says_so() -> None:
    """The constant is small because it is a ceiling on how long a till can wait, not a batch size.

    At the measured 1.55 ms per swept lot, 200 lots is about a third of a second - and the
    number is asserted here so that raising it is a decision someone makes in a diff rather
    than a value that drifts.
    """
    assert inventory_service.EXPIRY_SWEEP_CHUNK == 200
