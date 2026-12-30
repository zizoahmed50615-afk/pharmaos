"""The branch's opening balances as a workbook PharmaOS can read back.

WHY THIS EXISTS (plan ٥.١٤). The row's exit condition has three clauses: the balances are
recorded, their sum matches the operational balances, and they appear in the export. The first
two were built - `opening_balance_service` records cash, stock and capital beside the two party
sides and refuses a capital figure that disagrees with them - and the third had nowhere to
happen: this tree could READ a cutover workbook and had no writer at all, so a branch's own
figures could leave the building only as rows in a database dump.

WHAT IT WRITES, and why it is this small. Two sheets: `ExportInfo`, which is the provenance
every cutover file carries, and `OpeningBalances`, one row per side with its figure, its status
and the day it was signed. Not Items, Customers or Suppliers: those are the OLD system's lists,
and PharmaOS already holds them as live records - an export that re-derived them would be a
second copy of the truth, which is the class of defect this programme spends its nights
removing. What a handover actually needs from this side is the figure the branch opened on and
who signed it.

THE FORMAT IS THE READER'S FORMAT, NOT A SECOND ONE. `cutover_format.read_workbook` reads this
file back, and `tests/test_opening_balances_export.py` proves it by writing a branch out and
reading it in again. An export nothing can read is a document, not a handover.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import io
import uuid
from collections.abc import Mapping

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.services.cutover_format import (
    BALANCE_COLUMNS,
    INFO_COLUMNS,
    ITEM_COLUMNS,
    SHEET_BALANCES,
    SHEET_INFO,
    SHEET_ITEMS,
)

#: The order the five sides print in: the two party sides first, because they are the ones with
#: names behind them, then the branch's own three in the order the screen states them.
_SIDE_ORDER = ("customer", "supplier", "cash", "stock", "capital")

#: What the export says about itself. Read back as provenance and never acted on, except `System`
#: and `ExportedAt`, which are what makes a file traceable to a day.
SYSTEM_NAME = "PharmaOS"
SYSTEM_VERSION = "1.1.0"


def _header_row(columns: Mapping[str, tuple[str, ...]]) -> list[str]:
    """The canonical column names, in the order the mapping declares them."""
    return list(columns.keys())


async def build_opening_balances_workbook(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    exported_at: dt.datetime | None = None,
) -> bytes:
    """The branch's opening balances as .xlsx bytes.

    Rows are the LIVE opening balance per side - a draft is carried because a half-entered
    opening is still what the branch believes, and its `Status` says which it is. A superseded or
    deleted row is history and is left out: this is the branch's current position, not its audit
    trail.
    """
    from openpyxl import Workbook

    branch = (
        await session.execute(
            text(
                "SELECT name, currency_code FROM branches WHERE id = :b AND NOT is_deleted"
            ).bindparams(b=branch_id)
        )
    ).first()
    if branch is None:
        raise ValueError("no such branch")

    rows = (
        await session.execute(
            text(
                "SELECT side, status, total_amount, approved_at, note"
                " FROM opening_balances"
                " WHERE branch_id = :b AND NOT is_deleted"
                "   AND status IN ('draft', 'approved')"
                " ORDER BY side"
            ).bindparams(b=branch_id)
        )
    ).all()
    ordered = sorted(rows, key=lambda r: _SIDE_ORDER.index(r.side) if r.side in _SIDE_ORDER else 99)

    workbook = Workbook()
    # AN EMPTY `Items` SHEET, WITH ITS HEADERS AND NO ROWS. The cutover format refuses a workbook
    # without Items - "no row could be read" - and that rule is right for the file an old system
    # hands over. This export carries no stock lines, and saying so with a header row and nothing
    # under it is the difference between "this file has no items" and a file the reader refuses.
    items = workbook.active
    items.title = SHEET_ITEMS
    items.append(list(ITEM_COLUMNS.keys()))

    info = workbook.create_sheet(SHEET_INFO)
    info.append(_header_row(INFO_COLUMNS))
    stamp = (exported_at or dt.datetime.now(dt.UTC)).isoformat(timespec="seconds")
    for key, value in (
        ("System", SYSTEM_NAME),
        ("SystemVersion", SYSTEM_VERSION),
        ("ExportedAt", stamp),
        ("Branch", branch.name),
        ("Currency", branch.currency_code),
        ("RowCount", str(len(ordered))),
    ):
        info.append([key, value])

    sheet = workbook.create_sheet(SHEET_BALANCES)
    sheet.append(_header_row(BALANCE_COLUMNS))
    for row in ordered:
        sheet.append(
            [
                row.side,
                str(row.total_amount),
                row.status,
                row.approved_at.isoformat(timespec="seconds") if row.approved_at else "",
                row.note or "",
            ]
        )

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _write_bytes(path: str, payload: bytes) -> None:
    """The disk write, in a plain function: only a thread that may block is allowed to block."""
    with open(path, "wb") as handle:
        handle.write(payload)


async def write_opening_balances_workbook(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    path: str,
    exported_at: dt.datetime | None = None,
) -> str:
    """The same workbook on disk, for a CLI that hands a pharmacy a file."""
    payload = await build_opening_balances_workbook(
        session, branch_id=branch_id, exported_at=exported_at
    )
    # A BLOCKING WRITE IN AN ASYNC FUNCTION HOLDS THE EVENT LOOP for the length of the disk, and a
    # Path method here would be the same block wearing a different name. The write runs in a thread
    # that is allowed to block; the loop is not.
    await asyncio.to_thread(_write_bytes, path, payload)
    return path
