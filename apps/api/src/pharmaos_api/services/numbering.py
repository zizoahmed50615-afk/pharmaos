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
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.timeutil import pharmacy_today

INVOICE = "invoice"
RETURN = "return"
PURCHASE_ORDER = "purchase_order"

# kind -> (prefix, table, number column). A closed map, not an f-string built
# from a caller's value: the SQL below interpolates the table and column names.
_SOURCES: dict[str, tuple[str, str, str]] = {
    INVOICE: ("INV", "invoices", "invoice_number"),
    RETURN: ("RET", "returns", "return_number"),
    PURCHASE_ORDER: ("PO", "purchase_orders", "po_number"),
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
    value = (
        await session.execute(
            text(_ALLOCATE_SQL[doc_type]),
            {
                "branch_id": branch_id,
                "doc_type": doc_type,
                "local_day": local_day,
                "prefix_like": f"{prefix}-{local_day:%Y%m%d}-%",
            },
        )
    ).scalar_one()
    return format_number(doc_type, local_day, int(value))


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
