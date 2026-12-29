"""The one place that decides what number a document gets.

An invoice, a credit note and a purchase order are all numbered the same way:
per branch, per local day, `PREFIX-YYYYMMDD-NNNN`, gap-free enough to be read
aloud and unique enough to be a key. The rule was written three times (sales,
returns, purchases), each copy counting rows for itself, and the copies agreed
with each other only by accident.

WHY A COUNTER TABLE AND NOT count(*)+1
--------------------------------------
`count(*)` measures the table, not what has been issued. Delete one invoice —
a hard delete, a restore that drops the tail of a day, a support fix — and the
next sale counts one row fewer and computes a number that already exists. The
UNIQUE(branch_id, invoice_number) index refuses it, the sale answers 409 and
tells the till to retry, and the retry computes the same count again: a 409 loop
for the rest of the day, on a till that cannot sell.

`document_number_counters` holds the last value issued per (branch, kind, day).
Allocation is a single INSERT ... ON CONFLICT DO UPDATE ... RETURNING:

* the row lock serialises concurrent tills on the same branch and day, so two
  sales cannot take the same number;
* the value only ever increases, so nothing a delete does can hand out a number
  twice;
* the first allocation of a day seeds itself from the highest number the table
  already holds, so an existing device does not restart at 0001 on the upgrade.

The UNIQUE index stays as the backstop it always was. If it does fire, the
caller's recovery is `resync` — move the counter past whatever the table
actually contains — and one more attempt. That is the difference between a
recovery path and an instruction to the till to try again.
"""

import datetime
import json
import logging
import os
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.config import session_server_settings
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.timeutil import pharmacy_today

logger = logging.getLogger(__name__)

INVOICE = "invoice"
RETURN = "return"
PURCHASE_ORDER = "purchase_order"
# A prescription is a document the pharmacy issues and a person quotes, so it is numbered by the
# same rule as the money documents. It is also what a cashier types to attach a prescription-only
# box to the prescription it was written against (services/prescription_service.resolve_for_till).
PRESCRIPTION = "prescription"
# A branch transfer is a document two branches sign: the sending one hands goods over, the
# receiving one takes them, and the number is what both quote when the counts disagree.
TRANSFER = "transfer"
# A goods-in is a document the pharmacy and the distributor both quote. The pharmacist writes this
# number on the paper the driver hands over, and a dispute about a delivery starts with it
# (20261226000100). It is numbered per branch and per the day the goods ARRIVED, which is why
# next_number takes the day as an argument.
PURCHASE_RECEIPT = "purchase_receipt"
# An expense is money that left the pharmacy, and the owner asks "which expense?" on a paper the
# accountant reads. Until 20261229000800 it had no number at all, so two expenses on one day were
# told apart by their amount and their note.
EXPENSE = "expense"
# A drawer movement is money that went into or out of a till outside a sale, and the owner asks
# "which movement?" when the count and the report disagree. Like the expense, it had no number.
CASH_MOVEMENT = "cash_movement"
# A payment to a distributor is the third document row 5.2 names: money left the pharmacy and the
# supplier's statement quotes it. The ledger row is written in raw SQL (services/pilot_import.py),
# which is why this kind is allocated by the caller and passed into the insert.
SUPPLIER_PAYMENT = "supplier_payment"
# A settlement is the document that names how a day that was already announced changed (plan
# ٣.٤/٣.٥). It is a document for the same reason the others are: the owner quotes its number when
# the accountant asks why yesterday's total is not the one printed at the close.
SETTLEMENT = "settlement"

# kind -> (prefix, table, number column). A closed map, not an f-string built
# from a caller's value: the SQL below interpolates the table and column names.
_SOURCES: dict[str, tuple[str, str, str]] = {
    INVOICE: ("INV", "invoices", "invoice_number"),
    RETURN: ("RET", "returns", "return_number"),
    PURCHASE_ORDER: ("PO", "purchase_orders", "po_number"),
    PRESCRIPTION: ("RX", "prescriptions", "reference"),
    TRANSFER: ("TRF", "branch_transfers", "transfer_number"),
    PURCHASE_RECEIPT: ("RCP", "purchase_receipts", "receipt_number"),
    EXPENSE: ("EXP", "expenses", "expense_number"),
    CASH_MOVEMENT: ("CM", "cash_movements", "movement_number"),
    SUPPLIER_PAYMENT: ("SP", "supplier_ledger_entries", "entry_number"),
    SETTLEMENT: ("CXL", "invoice_cancellations", "settlement_number"),
}

# The highest sequence number the table already holds for that branch and day.
# `split_part(x, '-', 3)` reads the NNNN out of PREFIX-YYYYMMDD-NNNN, and the
# regex guard keeps a hand-edited number from failing the cast.
_MAX_EXISTING = """
SELECT COALESCE(
           MAX(
               CASE
                   WHEN {column} ~ '^[A-Z]+-[0-9]{{8}}-[0-9]+$'
                   THEN split_part({column}, '-', 3)::int
               END
           ),
           0
       ) AS last_value
FROM {table}
WHERE branch_id = :branch_id
  AND {column} LIKE :prefix_like
"""

_ALLOCATE = (
    """
WITH existing AS (
"""
    + _MAX_EXISTING
    + """
)
INSERT INTO document_number_counters (branch_id, doc_type, local_day, last_value)
SELECT :branch_id, :doc_type, :local_day, existing.last_value + 1
FROM existing
ON CONFLICT (branch_id, doc_type, local_day)
DO UPDATE SET last_value = document_number_counters.last_value + 1,
              updated_at = NOW()
RETURNING last_value
"""
)

_RESYNC = (
    """
WITH existing AS (
"""
    + _MAX_EXISTING
    + """
)
INSERT INTO document_number_counters (branch_id, doc_type, local_day, last_value)
SELECT :branch_id, :doc_type, :local_day, existing.last_value
FROM existing
ON CONFLICT (branch_id, doc_type, local_day)
DO UPDATE SET last_value = GREATEST(document_number_counters.last_value, EXCLUDED.last_value),
              updated_at = NOW()
"""
)

# COMPOSED ONCE, AT IMPORT, from the closed map above - never from a caller's
# value. `text()` must receive a finished string: a statement assembled inside the
# call is the shape test_hardening_m8 forbids, because that is the shape an
# injection takes. Here the only thing that can reach the template is a key of
# _SOURCES, and _source() raises for anything else.
_ALLOCATE_SQL = {
    kind: _ALLOCATE.format(table=table, column=column)
    for kind, (_prefix, table, column) in _SOURCES.items()
}
_RESYNC_SQL = {
    kind: _RESYNC.format(table=table, column=column)
    for kind, (_prefix, table, column) in _SOURCES.items()
}


def _source(doc_type: str) -> tuple[str, str, str]:
    try:
        return _SOURCES[doc_type]
    except KeyError:  # pragma: no cover - a programming error, not a user input
        raise ValueError(f"unknown document type: {doc_type!r}") from None


# ---------------------------------------------------------------------------
# The durable mark: what this device has already issued, kept OUTSIDE the database
# ---------------------------------------------------------------------------
#
# The counter table is the working value and its row lock is what makes two tills
# safe. It is not restore-safe: the counter is a row, so a restore puts it back to
# the snapshot's value and the next allocation returns a number the pharmacy has
# already printed. The UNIQUE index cannot stop that - the restored snapshot does
# not contain the row that carried the number.
#
# So the highest value issued per (kind, branch, day) is mirrored to a JSON file
# in pgdata, exactly like the licence high-water mark, and the cluster restore
# carries it across the swap (``backup_service._durable_state_files``). After a
# restore, ``reconcile_after_restore`` raises every counter to its mark.
#
# A gap is the accepted cost: numbering skips ahead to the mark instead of
# repeating a number. A duplicate document is a tax problem; a gap with a reason
# is a note in the audit trail.

MARK_FILE_NAME = ".document-number-mark.json"

_RAISE_TO_MARK = """
UPDATE document_number_counters
SET last_value = :mark + 1, updated_at = NOW()
WHERE branch_id = :branch_id AND doc_type = :doc_type AND local_day = :local_day
RETURNING last_value
"""


def default_pgdata() -> Path:
    from pharmaos_api.config import default_data_dir

    return default_data_dir() / "pgdata"


def mark_path(pgdata_dir: Path) -> Path:
    return pgdata_dir / MARK_FILE_NAME


def _read_marks(pgdata_dir: Path) -> dict[str, dict[str, object]]:
    try:
        raw = mark_path(pgdata_dir).read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        logger.warning("document numbering mark unreadable; counter table alone")
        return {}
    if not isinstance(parsed, dict):
        return {}
    marks: dict[str, dict[str, object]] = {}
    for key, value in parsed.items():
        if isinstance(value, dict) and "day" in value and "value" in value:
            marks[str(key)] = {"day": str(value["day"]), "value": int(value["value"])}
    return marks


def _write_marks(pgdata_dir: Path, marks: dict[str, dict[str, object]]) -> None:
    target = mark_path(pgdata_dir)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(f".{os.getpid()}.tmp")
        temporary.write_text(json.dumps(marks, sort_keys=True), encoding="utf-8")
        os.replace(temporary, target)
    except OSError:
        # Never stop a sale for this: the counter table still numbers the
        # document, only the restore protection is missing for this value.
        logger.warning("could not persist the document numbering mark")


def _mark_key(doc_type: str, branch_id: uuid.UUID) -> str:
    return f"{doc_type}:{branch_id}"


def marked_value(
    pgdata_dir: Path, *, doc_type: str, branch_id: uuid.UUID, day: datetime.date
) -> int:
    """The highest value this device issued for that kind, branch and day."""
    entry = _read_marks(pgdata_dir).get(_mark_key(doc_type, branch_id))
    if entry is None or str(entry["day"]) != day.isoformat():
        return 0
    return int(entry["value"])  # type: ignore[arg-type]


def record_mark(
    pgdata_dir: Path,
    *,
    doc_type: str,
    branch_id: uuid.UUID,
    day: datetime.date,
    value: int,
) -> None:
    """Advance the mark. Never lowered; its day never moves backwards."""
    marks = _read_marks(pgdata_dir)
    key = _mark_key(doc_type, branch_id)
    entry = marks.get(key)
    if entry is not None:
        if str(entry["day"]) > day.isoformat():
            return
        if str(entry["day"]) == day.isoformat() and int(entry["value"]) >= value:
            return
    marks[key] = {"day": day.isoformat(), "value": value}
    _write_marks(pgdata_dir, marks)


async def reconcile_after_restore(dsn: str, pgdata_dir: Path) -> int:
    """Raise every counter to its durable mark after a restore.

    The mark is what the device issued; the restored database is what it still
    holds. The counter takes the later of the two, so the next allocation is past
    every number already printed. Returns how many counters were touched.
    """
    import asyncpg

    marks = _read_marks(pgdata_dir)
    if not marks:
        return 0
    touched = 0
    conn = await asyncpg.connect(dsn, server_settings=session_server_settings())
    try:
        for key, entry in marks.items():
            doc_type, _, branch_id = key.partition(":")
            if doc_type not in _SOURCES:
                continue
            await conn.execute(
                """
                INSERT INTO document_number_counters
                    (branch_id, doc_type, local_day, last_value)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (branch_id, doc_type, local_day)
                DO UPDATE SET
                    last_value = GREATEST(document_number_counters.last_value,
                                          EXCLUDED.last_value),
                    updated_at = NOW()
                """,
                uuid.UUID(branch_id),
                doc_type,
                datetime.date.fromisoformat(str(entry["day"])),
                int(entry["value"]),  # type: ignore[arg-type]
            )
            touched += 1
    finally:
        await conn.close()
    return touched


def format_number(doc_type: str, day: datetime.date, value: int) -> str:
    """PREFIX-YYYYMMDD-NNNN. Four digits, more when a day needs more."""
    prefix, _, _ = _source(doc_type)
    return f"{prefix}-{day:%Y%m%d}-{value:04d}"


async def next_number(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    doc_type: str,
    day: datetime.date | None = None,
) -> str:
    """Allocate the next number for this branch and local day.

    The row lock this takes is held until the caller's transaction ends, which is
    the point: two tills on one branch and day are serialised by the same row the
    number comes from, not by a lock key somebody had to remember to take.
    """
    prefix, _, _ = _source(doc_type)
    local_day = day if day is not None else pharmacy_today()
    params = {
        "branch_id": branch_id,
        "doc_type": doc_type,
        "local_day": local_day,
        "prefix_like": f"{prefix}-{local_day:%Y%m%d}-%",
    }
    value = int((await session.execute(text(_ALLOCATE_SQL[doc_type]), params)).scalar_one())
    pgdata = default_pgdata()
    mark = marked_value(pgdata, doc_type=doc_type, branch_id=branch_id, day=local_day)
    if value <= mark:
        # The database is behind the numbers this device printed (a restore).
        # Skip past the mark rather than reissue one of them.
        logger.warning(
            "document numbering jumped past %s to %s for %s on %s (restore?)",
            value,
            mark + 1,
            doc_type,
            local_day,
        )
        value = int(
            (
                await session.execute(
                    text(_RAISE_TO_MARK),
                    {**params, "mark": mark},
                )
            ).scalar_one()
        )
    record_mark(pgdata, doc_type=doc_type, branch_id=branch_id, day=local_day, value=value)
    return format_number(doc_type, local_day, value)


async def resync(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    doc_type: str,
    day: datetime.date | None = None,
) -> None:
    """Move the counter to the highest number the table actually holds.

    Called when the UNIQUE index fires anyway — which means the counter is behind
    the rows: a restored backup, a number written by an older build, a day whose
    counter row was lost. After this the next allocation is one past the highest
    row, so the retry cannot collide with the same number again.
    """
    prefix, _, _ = _source(doc_type)
    local_day = day if day is not None else pharmacy_today()
    await session.execute(
        text(_RESYNC_SQL[doc_type]),
        {
            "branch_id": branch_id,
            "doc_type": doc_type,
            "local_day": local_day,
            "prefix_like": f"{prefix}-{local_day:%Y%m%d}-%",
        },
    )


def is_collision(exc: IntegrityError, constraint: str) -> bool:
    """True when the error is this document's number index, not another constraint.

    One flush can violate more than one constraint (a sale also carries an
    idempotency key), and they need different answers: a number collision is
    recoverable by moving the counter, a duplicate retry key is not.
    """
    orig = getattr(exc, "orig", None)
    name = getattr(orig, "constraint_name", None) or ""
    if name:
        return name == constraint
    return constraint in str(exc)


async def insert_numbered(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    doc_type: str,
    constraint: str,
    allocate: Callable[[], Awaitable[str]],
    build: Callable[[str], Any],
    conflict_message: str,
) -> Any:
    """Insert a numbered document, recovering ONCE from a number collision.

    A collision means the counter is behind the rows: a restored backup, a day
    whose counter row was lost, a number written by an older build. The old answer
    was 409 plus "retry the sale", but the retry recomputed count+1 from the same
    rows and produced the same number, so it only ever succeeded if whatever extra
    row broke the count disappeared — a 409 loop for the rest of the day.

    Here the insert runs inside a savepoint, so a failure discards only this row and
    never the work before it; the counter is then moved past whatever the table
    actually holds and the insert is tried once more. A second collision is a real
    conflict and is reported as one.
    """
    last_error: IntegrityError | None = None
    for attempt in (1, 2):
        row = build(await allocate())
        try:
            async with session.begin_nested():
                session.add(row)
                await session.flush()
        except IntegrityError as exc:
            last_error = exc
            if not is_collision(exc, constraint) or attempt == 2:
                break
            await resync(session, branch_id=branch_id, doc_type=doc_type)
            continue
        return row
    # Only a real collision on THIS constraint is retryable. Any other integrity
    # refusal (a CHECK such as chk_invoice_amounts, a foreign key, a NOT NULL) used
    # to reach the client as "invoice number collision - retry the sale", which the
    # till honours by resending the same impossible payload forever.
    if last_error is not None and not is_collision(last_error, constraint):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="The document was refused by the database and retrying it will not help.",
        ) from last_error
    raise ApiError(ErrorCode.SYNC_CONFLICT, 409, message=conflict_message) from last_error
