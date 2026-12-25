"""Reading the audit trail — the read side of `audit_logs`.

The write side is `services/audit_service.py`; this module is what a person uses.
Until now the ledger was write-only from the product's point of view: every audited
operation appended a row, the alerts engine and the health screen read it, and no
screen let a pharmacist see who changed a price, who cancelled an invoice, who
cleared a tamper flag or who deleted a medicine. The records section of the shell
(السجلات) had one screen, and it was the tax one.

Two rules shape the answer:

* A row is read in the pharmacy's own day. The range is a half-open local-day
  window bound as dates, the same convention as the reports routes, so the audit
  screen and the report it is checked against describe the same days.
* A figure without its unit is not shown as a figure. Money is only returned as
  `amount` when a currency can be named (the row's own metadata, else its branch's),
  because a bare number on a money row is the defect this product has paid for
  twice. Everything else stays in `metadata`, labelled by the screen.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.timeutil import pharmacy_day_start

#: A window wider than a year is not an audit question, it is an export, and the
#: screen has no export. Bounded so a mistyped year cannot scan the whole ledger.
MAX_RANGE_DAYS = 366
#: The screen opens on the last week: long enough to see a shift's work, short
#: enough that the first page is the newest activity rather than the oldest.
DEFAULT_RANGE_DAYS = 7

#: The families the filter offers, and the action prefixes that make them. The
#: order is the order a person thinks in: what was sold, what moved money, what
#: moved stock, what was bought, what the tax authority saw, who was changed,
#: what the device's own settings are, who tried to get in, and sync.
FAMILIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("sales", ("invoice.", "return.", "exchange.", "parked_sale.", "pos_draft.")),
    (
        "money",
        (
            "receivable.",
            "store_credit.",
            "discount.",
            "cash_session.",
            "cash_drawer.",
            "expense.",
            "opening_balance.",
        ),
    ),
    (
        "inventory",
        (
            "stock.",
            "batch.",
            "medication.",
            "stocktake.",
            "shortage.",
            "catalog.",
            "controlled_substance.",
        ),
    ),
    ("purchases", ("purchase_order.", "purchase_return.", "supplier.")),
    ("compliance", ("ereceipt.", "tt_event.", "eta.")),
    ("people", ("user.", "role.", "customer.", "employee.")),
    (
        "settings",
        (
            "settings.",
            "config.",
            "branch.",
            "till.",
            "device.",
            "printer.",
            "backup.",
            "license.",
            "setup.",
            "tax_profile.",
            "runtime.",
            "alert.",
        ),
    ),
    ("security", ("auth.", "authz.")),
    ("sync", ("sync.",)),
)

#: Keys whose value is money. A row carrying one of these can show a figure, and
#: only with a currency. Ordered: the first present key is the row's figure, so a
#: row that carries both a total and a line count shows the total.
MONEY_KEYS: tuple[str, ...] = (
    "total",
    "amount",
    "refund_total",
    "refund_amount",
    "discount_amount",
    "discount",
    "price",
    "new_price",
    "old_price",
    "balance_after",
    "credit_limit",
    "cash_amount",
    "paid",
    "due",
)

#: Keys that name the thing acted on in a person's words. The screen shows the
#: first one it finds as the row's subject, so an auditor reads «فاتورة ١٠٢٤» and
#: not a UUID. The entity id stays available for the details block.
REFERENCE_KEYS: tuple[str, ...] = (
    "invoice_number",
    "po_number",
    "return_number",
    "exchange_number",
    "batch_code",
    "document_type",
    "name",
    "username",
    "target_username",
    "file_name",
    "session_type",
    "code",
)


def family_of(action: str) -> str:
    """The family a stored action code belongs to (the filter's unit)."""
    for key, prefixes in FAMILIES:
        if action.startswith(prefixes):
            return key
    return "other"


def _money(metadata: dict[str, Any]) -> tuple[str | None, str | None]:
    """(amount, currency) for a row, and (None, None) when either is unknown.

    The currency comes from the row's own metadata when the writer recorded it,
    else from the branch the row belongs to. When neither exists the figure is not
    returned at all: the screen must not print «1,200.00» with no unit.
    """
    for key in MONEY_KEYS:
        if key in metadata and metadata[key] is not None:
            raw = metadata[key]
            try:
                amount = f"{float(raw):.2f}"
            except (TypeError, ValueError):
                return None, None
            currency = metadata.get("currency_code")
            return amount, str(currency) if currency else None
    return None, None


def _reference(metadata: dict[str, Any]) -> str | None:
    for key in REFERENCE_KEYS:
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (int, float)):
            return str(value)
    return None


def _row(raw: Any) -> dict[str, object]:
    metadata = raw.metadata if isinstance(raw.metadata, dict) else {}
    amount, currency = _money(metadata)
    # The branch's currency fills in a row that recorded money without one; the
    # row keeps its own value when it has it, because a till in another country
    # writes its own code.
    if amount is not None and currency is None:
        currency = raw.branch_currency
    return {
        "id": str(raw.id),
        "chain_seq": int(raw.chain_seq) if raw.chain_seq is not None else None,
        "created_at": raw.created_at.isoformat() if raw.created_at is not None else None,
        "action": raw.action,
        "family": family_of(raw.action),
        "actor_username": raw.actor_username,
        "actor_full_name": raw.actor_full_name,
        "branch_id": str(raw.branch_id) if raw.branch_id is not None else None,
        "branch_name": raw.branch_name,
        "entity_type": raw.entity_type,
        "entity_id": str(raw.entity_id) if raw.entity_id is not None else None,
        "entity_reference": _reference(metadata),
        "amount": amount if currency else None,
        "currency_code": currency if amount is not None else None,
        # A money value whose currency nobody recorded is still a fact. It travels
        # in metadata, labelled by key, instead of posing as a formatted figure.
        "metadata": metadata,
        "ip_address": raw.ip_address,
    }


def _filters(
    *,
    date_from: dt.date,
    date_to: dt.date,
    branch_id: uuid.UUID | None,
    actor: str | None,
    family: str | None,
    search: str | None,
    seq: int | None = None,
    allowed: frozenset[uuid.UUID] | None = None,
) -> tuple[str, dict[str, object]]:
    """The WHERE clause shared by the page and its summary, and its bindings.

    `allowed` is the caller's branch scope (None = unrestricted). It is applied HERE,
    in the clause the query is built from, rather than trusted to the screen: a branch
    manager who asks for another branch is REFUSED, and a manager who asks for nothing
    gets their own branch rather than every branch. A filter a caller can remove is a
    suggestion, not a scope.
    """
    if date_from > date_to:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="date_from must be on or before date_to."
        )
    if (date_to - date_from).days >= MAX_RANGE_DAYS:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=f"Date range is too long (maximum {MAX_RANGE_DAYS} days).",
        )
    # THE WINDOW IS THE PHARMACY'S DAY, NOT THE DATABASE'S. These were bound as bare dates, so
    # Postgres cast each one to midnight in the SESSION's zone: a server running UTC searched a UTC
    # day, and between 22:00 and 24:00 UTC the pharmacy is already in tomorrow, so the trail
    # dropped the row it had written minutes earlier. The bounds are the pharmacy day's own midnight
    # instants,
    # which compare against a timestamptz the same way in every session zone.
    where = ["a.created_at >= :f", "a.created_at < :t_excl"]
    params: dict[str, object] = {
        "f": pharmacy_day_start(date_from),
        "t_excl": pharmacy_day_start(date_to + dt.timedelta(days=1)),
    }
    if branch_id is not None:
        if allowed is not None and branch_id not in allowed:
            raise ApiError(ErrorCode.PERMISSION_DENIED, 403)
        where.append("a.branch_id = :branch")
        params["branch"] = branch_id
    elif allowed is not None:
        # No branch asked for: the scope answers instead. A row with no branch (a
        # licence, a failed sign-in) belongs to no branch and is not the manager's.
        where.append("a.branch_id = ANY(:allowed)")
        params["allowed"] = list(allowed)
    if actor:
        where.append("a.actor_username = :actor")
        params["actor"] = actor
    if family:
        prefixes = dict(FAMILIES).get(family)
        if prefixes is None:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="unknown family")
        where.append("a.action LIKE ANY(:prefixes)")
        params["prefixes"] = [f"{p}%" for p in prefixes]
    if search:
        # One box, four places: the action code, the actor, the entity type and the
        # metadata (where the invoice number, the drug name and the reason live).
        where.append(
            "(a.action ILIKE :q OR a.actor_username ILIKE :q"
            " OR a.entity_type ILIKE :q OR a.metadata::text ILIKE :q)"
        )
        params["q"] = f"%{search}%"
    if seq is not None:
        # One entry, by its position in the chain. The chain card names the position of a
        # broken entry, and a reader who is told "entry 1,140" has to be able to open it
        # without paging back through the window six times with only a number to go by.
        where.append("a.chain_seq = :seq")
        params["seq"] = seq
    return " AND ".join(where), params


# SORTING IS A SERVER-SIDE ALLOWLIST, NOT A PAGE REORDER. A sheet that sorts the twelve
# rows the browser happens to hold tells a reader the newest twelve by amount are the
# twelve largest in the window. The map below is the whole of what a caller may sort by;
# anything else is refused rather than ignored, because an ignored sort prints a list in
# an order nobody asked for and looks sorted.
SORT_COLUMNS: dict[str, str] = {
    "seq": "a.chain_seq",
    "time": "a.created_at",
    "action": "a.action",
    "actor": "COALESCE(u.full_name, a.actor_username)",
    "branch": "b.name",
    # Money lives in metadata, and a metadata value is text a client wrote. A cast that
    # meets a non-numeric string raises and takes the whole list down with it, so the
    # guard is part of the sort key: rows that are not money sort as absent.
    "amount": (
        "(CASE WHEN (a.metadata->>'amount') ~ '^-?[0-9]+(\\.[0-9]+)?$' "
        "THEN (a.metadata->>'amount')::numeric "
        "WHEN (a.metadata->>'total') ~ '^-?[0-9]+(\\.[0-9]+)?$' "
        "THEN (a.metadata->>'total')::numeric END)"
    ),
}


def order_by(sort: str) -> tuple[str, bool]:
    """`-seq` means descending. Returns (expression, descending) or refuses the key."""
    descending = sort.startswith("-")
    key = sort[1:] if descending else sort
    expression = SORT_COLUMNS.get(key)
    if expression is None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=f"Cannot sort by {key!r}. Sortable: {', '.join(sorted(SORT_COLUMNS))}.",
        )
    return expression, descending


async def list_entries(
    session: AsyncSession,
    *,
    date_from: dt.date,
    date_to: dt.date,
    branch_id: uuid.UUID | None = None,
    actor: str | None = None,
    family: str | None = None,
    search: str | None = None,
    seq: int | None = None,
    sort: str = "-seq",
    cursor: int | None = None,
    limit: int = 50,
    allowed: frozenset[uuid.UUID] | None = None,
) -> dict[str, object]:
    """One page of the trail, newest first, with the totals for the whole window.

    Newest first and paged by `chain_seq` rather than by offset: the ledger only
    grows at the head, so a cursor keeps a reader's place while a new sale lands
    above them. An offset would shift every page by one and show a row twice.
    """
    where, params = _filters(
        date_from=date_from,
        date_to=date_to,
        branch_id=branch_id,
        actor=actor,
        family=family,
        search=search,
        seq=seq,
        allowed=allowed,
    )
    # THE WINDOW'S OWN COUNT, with none of the narrowing filters applied. A filtered list
    # that prints only its own total makes a sample look like the record: on a real stack the
    # screen showed three of seven entries because a branch filter was on by default, and the
    # only number on screen was 3. This is the denominator the screen prints beside it.
    window_where, window_params = _filters(
        date_from=date_from,
        date_to=date_to,
        branch_id=branch_id,
        actor=None,
        family=None,
        search=None,
        allowed=allowed,
    )
    expression, descending = order_by(sort)
    # THE DIRECTION IS A KEYWORD, NOT A VALUE. `DESC` and `ASC` are the only two things
    # this can be, and neither can travel as a bind parameter, so the pair is chosen here
    # from the boolean the allowlist already returned: what the query interpolates is a
    # name bound to one of two literals, never an expression evaluated at query time.
    order_clause = f"{expression} DESC NULLS LAST" if descending else f"{expression} ASC NULLS LAST"
    # THE CURSOR ONLY WORKS FOR THE ORDER IT WAS BUILT FOR. Paging a position-ordered list
    # by `chain_seq < cursor` is right; paging an amount-ordered list the same way would
    # drop rows and repeat others, so a sorted view pages by how many it has already shown.
    keyset = expression == SORT_COLUMNS["seq"] and not descending
    if keyset:
        page_where = where + (" AND a.chain_seq < :cursor" if cursor is not None else "")
        if cursor is not None:
            params["cursor"] = cursor
        page_offset = None
    else:
        page_where = where
        page_offset = cursor
    params["limit"] = limit
    # The offset is ALWAYS bound — 0 when this is the first page. A clause whose presence
    # depends on a runtime answer is a statement whose shape changes at runtime, and
    # `OFFSET 0` selects the same page as no OFFSET at all.
    params["offset"] = int(page_offset) if page_offset is not None else 0

    rows = (
        await session.execute(
            text(f"""
                SELECT a.id, a.chain_seq, a.created_at, a.action, a.actor_username,
                       u.full_name AS actor_full_name,
                       a.branch_id, b.name AS branch_name,
                       b.currency_code AS branch_currency,
                       a.entity_type, a.entity_id,
                       host(a.ip_address) AS ip_address,
                       a.metadata
                  FROM audit_logs a
                  LEFT JOIN users u ON u.id = a.actor_user_id
                  LEFT JOIN branches b ON b.id = a.branch_id
                 WHERE {page_where}
                 ORDER BY {order_clause}, a.chain_seq DESC
                 LIMIT :limit OFFSET :offset
                """),  # noqa: S608 - the WHERE clause is built from constants above
            params,
        )
    ).all()

    summary = (
        await session.execute(
            text(f"""
                SELECT count(*) AS entries,
                       count(DISTINCT a.actor_username) AS actors,
                       min(a.created_at) AS first_at,
                       max(a.created_at) AS last_at,
                       max(a.chain_seq) AS head_seq
                  FROM audit_logs a
                 WHERE {where}
                """),  # noqa: S608 - the WHERE clause is built from constants above
            params,
        )
    ).one()

    by_action = (
        await session.execute(
            text(f"""
                SELECT a.action, count(*) AS n
                  FROM audit_logs a
                 WHERE {where}
                 GROUP BY a.action
                """),  # noqa: S608 - the WHERE clause is built from constants above
            params,
        )
    ).all()
    family_counts: dict[str, int] = {}
    for action, n in by_action:
        family_counts[family_of(action)] = family_counts.get(family_of(action), 0) + int(n)

    window_entries = int(
        (
            await session.execute(
                text(f"SELECT count(*) FROM audit_logs a WHERE {window_where}"),  # noqa: S608
                window_params,
            )
        ).scalar_one()
    )

    entries = [_row(r) for r in rows]
    return {
        "rows": entries,
        "window": {"date_from": date_from.isoformat(), "date_to": date_to.isoformat()},
        "total": int(summary.entries),
        "next_cursor": (
            int(rows[-1].chain_seq)
            if keyset and len(rows) == limit and rows[-1].chain_seq
            else (int(page_offset or 0) + len(rows) if not keyset and len(rows) == limit else None)
        ),
        "sort": sort,
        "summary": {
            "entries": int(summary.entries),
            "window_entries": window_entries,
            "actors": int(summary.actors),
            "first_at": summary.first_at.isoformat() if summary.first_at else None,
            "last_at": summary.last_at.isoformat() if summary.last_at else None,
            "head_seq": int(summary.head_seq) if summary.head_seq is not None else None,
            "families": [
                {"family": key, "count": family_counts[key]}
                for key, _ in FAMILIES
                if family_counts.get(key)
            ]
            + (
                [{"family": "other", "count": family_counts["other"]}]
                if family_counts.get("other")
                else []
            ),
        },
    }


async def actors(
    session: AsyncSession,
    *,
    date_from: dt.date,
    date_to: dt.date,
    branch_id: uuid.UUID | None = None,
    allowed: frozenset[uuid.UUID] | None = None,
) -> list[dict[str, object]]:
    """Who appears in the window, for the actor filter.

    Read from the ledger rather than from the users table: a person who has since
    been deactivated still has rows, and a filter that cannot name them would hide
    exactly the history an audit is for.
    """
    where, params = _filters(
        date_from=date_from,
        date_to=date_to,
        branch_id=branch_id,
        actor=None,
        family=None,
        search=None,
        allowed=allowed,
    )
    rows = (
        await session.execute(
            text(f"""
                SELECT a.actor_username, max(u.full_name) AS full_name, count(*) AS n
                  FROM audit_logs a
                  LEFT JOIN users u ON u.id = a.actor_user_id
                 WHERE {where} AND a.actor_username IS NOT NULL
                 GROUP BY a.actor_username
                 ORDER BY n DESC, a.actor_username
                """),  # noqa: S608 - the WHERE clause is built from constants above
            params,
        )
    ).all()
    return [
        {"username": r.actor_username, "full_name": r.full_name, "count": int(r.n)} for r in rows
    ]


async def entry_position(session: AsyncSession, entry_id: uuid.UUID) -> int | None:
    """The position of one entry, read AFTER the transaction that wrote it has committed.

    The chain assigns `chain_seq` at commit, so this is the only moment the position exists. It
    is a read, and it is deliberately separate from the write: an export whose locator cannot be
    read still happened, and the screen delivers the file without the number rather than failing
    an export the ledger has already recorded.
    """
    found = (
        await session.execute(
            text("select chain_seq from audit_logs where id = :i"), {"i": entry_id}
        )
    ).scalar_one_or_none()
    return int(found) if found is not None else None
