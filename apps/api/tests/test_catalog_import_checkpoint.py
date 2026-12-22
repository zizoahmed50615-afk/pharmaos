"""An import that can be resumed, because the real one is 33,374 rows in one transaction.

Staging, normalizing and releasing all used to happen inside one transaction that ended when the
whole file had landed. A laptop that sleeps, a process that is killed, a machine that reboots: the
pharmacy started its first-day import again from zero. `is_interrupted` could already tell the
screen the import had died; the only action it could offer was "start again".

These tests kill an import partway and resume it, and they hold the three things that make that
safe:

  * the rows written before the kill are STILL THERE and are not written a second time (their ids
    are the same after the resume - a re-write would be a new id, and the unique index on
    (batch_id, row_number) would refuse it anyway);
  * the finished import holds exactly the expected number of rows, with no duplicates;
  * resuming an import that already finished does NOTHING - not "imports again", not "stages a
    second batch for the same file".

Everything runs against a real database and a real workbook, because the thing being tested is
what survives a process death, and a stub survives everything.
"""

from __future__ import annotations

import datetime as dt
import io
import uuid
from typing import Any

import pytest
from openpyxl import Workbook
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.catalog_workbook_import import import_workbook
from pharmaos_api.models import User

pytestmark = pytest.mark.asyncio

COLUMNS = (
    "internal_code",
    "trade_name_en",
    "trade_name_ar",
    "scientific_name",
    "manufacturer",
    "drug_class",
    "route",
    "gtin",
    "price_egp",
    "branch",
    "batch_number",
    "expiry_date",
    "quantity",
    "purchase_price",
    "reorder_point",
    "min_stock_level",
    "max_stock_level",
    "shelf_location",
)


class KilledError(Exception):
    """The process died. Nothing catches it inside the import, which is the point."""


def _workbook(path: Any, rows: int) -> Any:
    """A workbook of `rows` importable rows, each a distinct product."""
    nonce = uuid.uuid4().hex[:6].upper()
    book = Workbook()
    sheet = book.active
    sheet.title = "Inventory_Import"
    sheet.append(list(COLUMNS))
    for index in range(rows):
        sheet.append(
            [
                f"CHK-{nonce}-{index}",
                f"CHECKPOINT{nonce} {index} 500 MG 20 TAB",
                f"شيك بوينت {nonce} {index}",
                "Checkpointine",
                "Sample Manufacturing Co",
                "Analgesic (sample)",
                "oral",
                "",
                12.5,
                "SAMPLE BRANCH",
                f"CHK-B{index}",
                dt.datetime(2030, 1, 1),
                150,
                9,
                5,
                5,
                50,
                "SAMPLE-A1",
            ]
        )
    buffer = io.BytesIO()
    book.save(buffer)
    path.write_bytes(buffer.getvalue())
    return path


def _kill_at(staged_rows: int) -> Any:
    """A checkpoint that kills the run the moment `staged_rows` rows are durable.

    The kill lands where the real one does: after the chunk committed and before the run moved
    on. That is the state a resume has to cope with, and it is the state a counter written by the
    job would be missing (the rows are on disk, the progress record is not).
    """

    async def _checkpoint(batch_id: uuid.UUID, staged: int) -> None:
        if staged >= staged_rows:
            raise KilledError(f"killed with {staged} rows durable")

    return _checkpoint


async def _rows(db_session: AsyncSession, batch_id: uuid.UUID) -> list[tuple[Any, int]]:
    return [
        (row_id, row_number)
        for row_id, row_number in (
            await db_session.execute(
                text(
                    "SELECT id, row_number FROM catalog_batch_rows"
                    " WHERE batch_id = :b ORDER BY row_number"
                ).bindparams(b=batch_id)
            )
        ).all()
    ]


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict[str, str]) -> User:
    from sqlalchemy import select

    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


async def test_a_killed_import_resumes_where_it_stopped(
    db_session: AsyncSession, actor: User, tmp_path: Any
) -> None:
    """Kill after three chunks, resume, and the file lands exactly once.

    The rows written before the kill keep their ids, so the resume demonstrably continued rather
    than re-staged; the batch holds exactly the number of rows the file has, with no duplicates;
    and it released.
    """
    rows = 600
    chunk = 100
    path = _workbook(tmp_path / "checkpoint.xlsx", rows)

    with pytest.raises(KilledError):
        await import_workbook(
            db_session,
            actor=actor,
            path=path,
            checkpoint=_kill_at(3 * chunk),
            resume=True,
            chunk_rows=chunk,
        )
    await db_session.rollback()

    # What survived: three committed chunks, and nothing else.
    first = (
        await db_session.execute(
            text(
                "SELECT id, source_checksum FROM catalog_batches"
                " WHERE NOT is_deleted ORDER BY created_at DESC, id DESC LIMIT 1"
            )
        )
    ).one()
    batch_id, checksum = first.id, first.source_checksum
    staged_before = await _rows(db_session, batch_id)
    assert len(staged_before) == 3 * chunk
    assert [number for _, number in staged_before] == list(range(1, 3 * chunk + 1))

    # The resume continues that batch from where it stopped.
    seen: list[int] = []

    async def _record(_batch: uuid.UUID, staged: int) -> None:
        seen.append(staged)

    counts = await import_workbook(
        db_session,
        actor=actor,
        path=path,
        checkpoint=_record,
        resume=True,
        chunk_rows=chunk,
    )

    assert counts.resumed is True
    assert counts.accepted == rows
    assert seen and seen[-1] == rows, "the last checkpoint should be the whole file"

    after = await _rows(db_session, batch_id)
    assert len(after) == rows, "exactly one row per row of the file"
    assert len({number for _, number in after}) == rows, "no duplicated row numbers"
    assert [number for _, number in after] == list(range(1, rows + 1))
    # The same rows, not re-written: ids of the first chunks are unchanged.
    assert [row_id for row_id, _ in after[: 3 * chunk]] == [
        row_id for row_id, _ in staged_before
    ]

    released = (
        await db_session.execute(
            text("SELECT status, row_count FROM catalog_batches WHERE id = :b").bindparams(
                b=batch_id
            )
        )
    ).one()
    assert released.status == "released"
    assert released.row_count == rows

    # One batch for this file, not one per attempt.
    batches = (
        await db_session.execute(
            text(
                "SELECT count(*) FROM catalog_batches WHERE source_checksum = :c"
                " AND NOT is_deleted"
            ).bindparams(c=checksum)
        )
    ).scalar_one()
    assert batches == 1


async def test_resuming_a_finished_import_does_nothing(
    db_session: AsyncSession, actor: User, tmp_path: Any
) -> None:
    """A finished import answered again is the same import, not a second one."""
    path = _workbook(tmp_path / "finished.xlsx", 120)

    first = await import_workbook(
        db_session, actor=actor, path=path, resume=True, chunk_rows=50
    )
    assert first.already_imported is False
    assert first.accepted == 120

    row = (
        await db_session.execute(
            text(
                "SELECT id, source_checksum FROM catalog_batches"
                " WHERE NOT is_deleted ORDER BY created_at DESC, id DESC LIMIT 1"
            )
        )
    ).one()

    second = await import_workbook(
        db_session, actor=actor, path=path, resume=True, chunk_rows=50
    )
    assert second.already_imported is True
    assert second.batches == [first.batches[0]]

    assert len(await _rows(db_session, row.id)) == 120
    batches = (
        await db_session.execute(
            text(
                "SELECT count(*) FROM catalog_batches WHERE source_checksum = :c"
                " AND NOT is_deleted"
            ).bindparams(c=row.source_checksum)
        )
    ).scalar_one()
    assert batches == 1, "a finished import must not be staged a second time"


async def test_a_resume_starts_after_the_last_row_written_even_if_the_chunk_was_partial(
    db_session: AsyncSession, actor: User, tmp_path: Any
) -> None:
    """The high-water mark is the ROWS, not a counter the job wrote down.

    A checkpoint is written after the rows commit, so a kill between the two leaves rows on disk
    and no progress record. The resume must still continue after them - which it does, because it
    asks the rows where the batch ends rather than trusting the job.
    """
    path = _workbook(tmp_path / "partial.xlsx", 300)

    with pytest.raises(KilledError):
        await import_workbook(
            db_session,
            actor=actor,
            path=path,
            checkpoint=_kill_at(100),
            resume=True,
            chunk_rows=100,
        )
    await db_session.rollback()

    row = (
        await db_session.execute(
            text(
                "SELECT id FROM catalog_batches WHERE NOT is_deleted"
                " ORDER BY created_at DESC, id DESC LIMIT 1"
            )
        )
    ).one()
    assert len(await _rows(db_session, row.id)) == 100

    counts = await import_workbook(
        db_session, actor=actor, path=path, resume=True, chunk_rows=100
    )
    assert counts.resumed is True
    assert len(await _rows(db_session, row.id)) == 300
