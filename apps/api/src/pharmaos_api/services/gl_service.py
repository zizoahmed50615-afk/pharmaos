"""Posting to the general ledger, and the refusals a person can read.

Plan rows FIN-B03 (the balance rule), FIN-B04 (the posting is atomic with its document), FIN-B05
(the document is the idempotency key) and FIN-B02 (a posted entry is corrected by a reversal).

WHAT THIS SERVICE IS FOR, GIVEN THE DATABASE ALREADY REFUSES THE SAME THINGS. The database refuses
an
unbalanced entry, a line on a heading, a second entry for one document and an edit to a posted
entry.
What it cannot do is say which of those happened in words a pharmacist or an accountant can act on,
or refuse before half a posting has been written. So this module validates, and then writes; the
database is the guarantee and this is the explanation. A test proves BOTH boundaries, because a rule
that lives in one place is a rule with a second way around it.

THE ORDER OF WRITES IS THE ORDER OF A DOCUMENT: the entry is written as a draft, its lines are
written, and it is promoted to posted - and the promotion is what the deferred balance check judges.
An entry inserted already posted would be judged at the same commit, so the two shapes agree; the
draft step exists because it is also the shape a person signs.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from sqlalchemy import Numeric, and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models.finance import AccountingPeriod
from pharmaos_api.models.gl import GlAccount, GlJournal, GlJournalEntry, GlJournalLine


class GlLine:
    """One side of an entry, as a caller states it: an account code and exactly one amount."""

    __slots__ = ("account_code", "debit", "credit", "description", "branch_id", "cost_center")

    def __init__(
        self,
        account_code: str,
        *,
        debit: Decimal | int | str = Decimal(0),
        credit: Decimal | int | str = Decimal(0),
        description: str | None = None,
        branch_id: uuid.UUID | None = None,
        cost_center: str | None = None,
    ) -> None:
        self.account_code = account_code
        self.debit = Decimal(debit)
        self.credit = Decimal(credit)
        self.description = description
        self.branch_id = branch_id
        self.cost_center = cost_center


def _refuse(message: str, code: str = ErrorCode.VALIDATION_FAILED) -> ApiError:
    return ApiError(code, 422, message=message)


def check_lines(lines: Sequence[GlLine]) -> tuple[Decimal, Decimal]:
    """The balance rule, stated once, so the service and its tests cannot disagree about it.

    Returns (total_debit, total_credit) and raises with the numbers in the sentence: "debit 100.0000
    <> credit 90.0000" tells an accountant what to fix; "unbalanced" does not.
    """
    if len(lines) < 2:
        raise _refuse(
            f"a journal entry needs at least two lines; {len(lines)} were given. One line is a "
            "transfer with nowhere to go, and the ledger refuses it rather than storing "
            "a half-entry"
        )
    total_debit = Decimal(0)
    total_credit = Decimal(0)
    for index, line in enumerate(lines, start=1):
        if line.debit < 0 or line.credit < 0:
            raise _refuse(
                f"line {index} ({line.account_code}) carries a negative amount; a side is always "
                "positive and the other side is the other line"
            )
        if (line.debit > 0) == (line.credit > 0):
            raise _refuse(
                f"line {index} ({line.account_code}) must carry exactly one of debit and credit; "
                f"it carries debit {line.debit} and credit {line.credit}"
            )
        total_debit += line.debit
        total_credit += line.credit
    if total_debit != total_credit:
        raise _refuse(
            f"the entry does not balance: debit {total_debit} <> credit {total_credit}. A posted "
            "entry must balance to the last piastre, and the difference is not rounded away here"
        )
    if total_debit == 0:
        raise _refuse("the entry carries no money; an entry with nothing in it is not an entry")
    return total_debit, total_credit


async def _journal(session: AsyncSession, code: str) -> GlJournal:
    journal = (
        await session.execute(
            select(GlJournal).where(GlJournal.code == code, GlJournal.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if journal is None:
        raise _refuse(f"no journal with code {code!r}", ErrorCode.NOT_FOUND)
    return journal


async def _accounts(session: AsyncSession, codes: Sequence[str]) -> dict[str, GlAccount]:
    rows = (
        (
            await session.execute(
                select(GlAccount).where(
                    GlAccount.code.in_(list(codes)), GlAccount.is_deleted.is_(False)
                )
            )
        )
        .scalars()
        .all()
    )
    by_code = {account.code: account for account in rows}
    missing = [code for code in codes if code not in by_code]
    if missing:
        raise _refuse(
            f"no account with code(s) {', '.join(sorted(set(missing)))}", ErrorCode.NOT_FOUND
        )
    for code, account in by_code.items():
        if not account.is_postable:
            raise _refuse(
                f"account {code} ({account.name_ar}) is a summary account; money lands on "
                "the leaves under it, not on the heading - the heading's figure is the sum "
                "of its children"
            )
        if not account.is_active:
            raise _refuse(f"account {code} is not active and cannot receive a posting")
    return by_code


async def _refuse_if_the_period_is_closed(
    session: AsyncSession, *, branch_id: uuid.UUID | None, entry_date: dt.date
) -> None:
    """A closed month takes no ordinary posting (FIN-D01); a reversal is how one moves."""
    if branch_id is None:
        return
    closed = (
        await session.execute(
            select(AccountingPeriod.id).where(
                AccountingPeriod.branch_id == branch_id,
                AccountingPeriod.status == "closed",
                AccountingPeriod.period_start <= entry_date,
                AccountingPeriod.period_end >= entry_date,
            )
        )
    ).scalar_one_or_none()
    if closed is not None:
        raise _refuse(
            f"{entry_date.isoformat()} falls in a closed accounting period for this branch. A "
            "month takes no new posting: post into the open month, or reverse the entry "
            "that is wrong so the correction and its reason are both on the record"
        )


async def post_entry(
    session: AsyncSession,
    *,
    journal_code: str,
    entry_date: dt.date,
    lines: Sequence[GlLine],
    branch_id: uuid.UUID | None = None,
    source_type: str | None = None,
    source_id: uuid.UUID | None = None,
    reversal_of_id: uuid.UUID | None = None,
    memo: str | None = None,
    actor_id: uuid.UUID | None = None,
) -> GlJournalEntry:
    """Post one balanced entry, atomically with whatever document it belongs to.

    THE CALLER OWNS THE TRANSACTION. This function flushes and never commits: a posting that commits
    on its own would let a sale land with its ledger entry while the invoice rolls back, or the
    other
    way round (FIN-B04). The caller that commits the document commits the entry with it.
    """
    total_debit, _ = check_lines(lines)
    journal = await _journal(session, journal_code)
    accounts = await _accounts(session, [line.account_code for line in lines])
    await _refuse_if_the_period_is_closed(session, branch_id=branch_id, entry_date=entry_date)

    if source_type is not None and source_id is not None:
        existing = (
            await session.execute(
                select(GlJournalEntry.id).where(
                    GlJournalEntry.source_type == source_type,
                    GlJournalEntry.source_id == source_id,
                    GlJournalEntry.is_deleted.is_(False),
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise _refuse(
                f"{source_type} {source_id} already has a journal entry ({existing}); a document "
                "posts once, and a retry is answered with the entry it already has rather than a "
                "second one"
            )

    entry = GlJournalEntry(
        journal_id=journal.id,
        entry_no=(await session.execute(text("SELECT nextval('gl_entry_no_seq')"))).scalar_one(),
        entry_date=entry_date,
        branch_id=branch_id,
        status="draft",
        source_type=source_type,
        source_id=source_id,
        # THE REVERSAL POINTER IS SET WHILE THE ENTRY IS A DRAFT, because a posted entry's
        # identifying columns are frozen (FIN-B02) - patching it after posting is refused by the
        # database, which is how the first version of this function failed its own test.
        reversal_of_id=reversal_of_id,
        memo=memo,
        created_by=actor_id,
    )
    session.add(entry)
    await session.flush()

    for index, line in enumerate(lines, start=1):
        session.add(
            GlJournalLine(
                entry_id=entry.id,
                line_no=index,
                account_id=accounts[line.account_code].id,
                debit=line.debit,
                credit=line.credit,
                branch_id=line.branch_id or branch_id,
                cost_center=line.cost_center,
                description=line.description,
                created_by=actor_id,
            )
        )
    await session.flush()

    entry.status = "posted"
    entry.posted_at = dt.datetime.now(dt.UTC)
    entry.posted_by = actor_id
    await session.flush()
    return entry


async def reverse_entry(
    session: AsyncSession,
    *,
    entry_id: uuid.UUID,
    memo: str,
    actor_id: uuid.UUID | None = None,
    entry_date: dt.date | None = None,
) -> GlJournalEntry:
    """The only way a posted entry moves: a mirror entry that points at it (FIN-B02).

    The reversal carries the original's own date by default, so the pair nets to zero in the month
    that is wrong; a correction that belongs in the open month is a separate posting, which is the
    asymmetry plan 3.7 decided for expenses and this row inherits.
    """
    original = (
        await session.execute(select(GlJournalEntry).where(GlJournalEntry.id == entry_id))
    ).scalar_one_or_none()
    if original is None:
        raise _refuse(f"no journal entry {entry_id}", ErrorCode.NOT_FOUND)
    if original.status != "posted":
        raise _refuse(
            f"entry {original.entry_no} is {original.status}; only a posted entry is reversed"
        )
    already = (
        await session.execute(
            select(GlJournalEntry.id).where(
                GlJournalEntry.reversal_of_id == entry_id,
                GlJournalEntry.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if already is not None:
        raise _refuse(f"entry {original.entry_no} is already reversed by {already}")

    lines = (
        (
            await session.execute(
                select(GlJournalLine)
                .where(GlJournalLine.entry_id == entry_id, GlJournalLine.is_deleted.is_(False))
                .order_by(GlJournalLine.line_no)
            )
        )
        .scalars()
        .all()
    )
    mirrored = [
        GlLine(
            (await session.get(GlAccount, line.account_id)).code,
            debit=line.credit,
            credit=line.debit,
            description=f"reversal of entry {original.entry_no}",
            branch_id=line.branch_id,
            cost_center=line.cost_center,
        )
        for line in lines
    ]
    journal = await session.get(GlJournal, original.journal_id)
    reversal = await post_entry(
        session,
        journal_code=journal.code,
        entry_date=entry_date or original.entry_date,
        lines=mirrored,
        branch_id=original.branch_id,
        source_type="reversal",
        source_id=original.id,
        reversal_of_id=original.id,
        memo=memo,
        actor_id=actor_id,
    )
    original.status = "reversed"
    await session.flush()
    return reversal


async def chart(session: AsyncSession) -> list[dict[str, Any]]:
    """The chart as a flat list in code order, each row carrying its parent's code.

    Flat rather than nested on purpose: the caller that prints a tree and the caller that fills a
    dropdown need the same rows, and a nested shape makes the dropdown walk something it does not
    want. `parent_code` is what a tree is built from.
    """
    rows = (
        (
            await session.execute(
                select(GlAccount).where(GlAccount.is_deleted.is_(False)).order_by(GlAccount.code)
            )
        )
        .scalars()
        .all()
    )
    by_id = {account.id: account for account in rows}
    return [
        {
            "code": account.code,
            "name_ar": account.name_ar,
            "name_en": account.name_en,
            "account_type": account.account_type,
            "normal_balance": account.normal_balance,
            "is_postable": account.is_postable,
            "is_active": account.is_active,
            "parent_code": by_id[account.parent_id].code if account.parent_id in by_id else None,
        }
        for account in rows
    ]


async def trial_balance(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID | None = None,
    start: dt.date | None = None,
    end: dt.date | None = None,
) -> list[dict[str, Any]]:
    """Every postable account with its opening, its movement and its closing (FIN-D02).

    A trial balance that sums to something other than zero is not a report with a rounding problem;
    it is a ledger that does not add up, so this returns the rows and lets its caller check the sum
    rather than hiding the check inside a formatting decision.

    THE PERIOD IS THE PLAN'S FOUR COLUMNS. FIN-D02 asks for an opening figure, a debit movement, a
    credit movement and a closing figure, and the opening is the part a single-sum query gets wrong:
    an account that was debited 500 in a month it carried 200 into must show 200 opening, 500
    movement and 700 closing, and a report that shows only the movement is a report an accountant
    cannot reconcile. So the same query sums the period and everything before it, and closing is
    opening plus movement by construction rather than by a second query that could disagree.

    `start` and `end` are inclusive dates. With neither, the whole ledger is the period and every
    opening is zero, which is what the earlier single-period callers already meant.
    """
    if start is not None and end is not None and start > end:
        raise _refuse(f"the period starts {start} and ends {end}, which is before it starts")

    # EVERY POSTABLE ACCOUNT IS A LINE OF A TRIAL BALANCE, zeros included. The first version joined
    # the lines and returned only the accounts that had any, so a chart account nobody had posted
    # to was a MISSING row rather than a zero one - and a report a reader has to reconcile against
    # the chart of accounts is not a trial balance. The joins are therefore OUTER, and every
    # predicate on a line or an entry lives in the join's ON clause: a predicate in WHERE would turn
    # the outer join back into an inner one and drop the zeros it was added for.
    entry_on = GlJournalEntry.id == GlJournalLine.entry_id
    entry_on = and_(entry_on, GlJournalEntry.status.in_(("posted", "reversed")))
    if branch_id is not None:
        entry_on = and_(
            entry_on,
            or_(GlJournalEntry.branch_id == branch_id, GlJournalLine.branch_id == branch_id),
        )
    # THE OPENING IS A FILTER ON THE SAME SUM, not a second pass: `SUM(...) FILTER (WHERE ...)` is
    # one scan of the same rows, so the opening and the movement cannot disagree about which entries
    # they counted.
    if start is None:
        opening_debit = func.cast(0, Numeric).label("opening_debit")
        opening_credit = func.cast(0, Numeric).label("opening_credit")
    else:
        opening_debit = func.coalesce(
            func.sum(GlJournalLine.debit).filter(GlJournalEntry.entry_date < start), 0
        ).label("opening_debit")
        opening_credit = func.coalesce(
            func.sum(GlJournalLine.credit).filter(GlJournalEntry.entry_date < start), 0
        ).label("opening_credit")
    period: list[Any] = []
    if start is not None:
        period.append(GlJournalEntry.entry_date >= start)
    if end is not None:
        period.append(GlJournalEntry.entry_date <= end)
    if period:
        debit_column = func.coalesce(func.sum(GlJournalLine.debit).filter(*period), 0).label(
            "debit"
        )
        credit_column = func.coalesce(func.sum(GlJournalLine.credit).filter(*period), 0).label(
            "credit"
        )
    else:
        debit_column = func.coalesce(func.sum(GlJournalLine.debit), 0).label("debit")
        credit_column = func.coalesce(func.sum(GlJournalLine.credit), 0).label("credit")
    rows = (
        await session.execute(
            select(
                GlAccount.code,
                GlAccount.name_ar,
                GlAccount.normal_balance,
                opening_debit,
                opening_credit,
                debit_column,
                credit_column,
            )
            .select_from(GlAccount)
            .outerjoin(
                GlJournalLine,
                and_(GlJournalLine.account_id == GlAccount.id, GlJournalLine.is_deleted.is_(False)),
            )
            .outerjoin(GlJournalEntry, entry_on)
            .where(GlAccount.is_postable.is_(True))
            .group_by(GlAccount.code, GlAccount.name_ar, GlAccount.normal_balance)
            .order_by(GlAccount.code)
        )
    ).all()
    out: list[dict[str, Any]] = []
    for row in rows:
        opening_signed = Decimal(row.opening_debit) - Decimal(row.opening_credit)
        movement_signed = Decimal(row.debit) - Decimal(row.credit)
        closing_signed = opening_signed + movement_signed
        out.append(
            {
                "code": row.code,
                "name_ar": row.name_ar,
                "normal_balance": row.normal_balance,
                # THE BALANCE IS ON THE ACCOUNT'S OWN SIDE, which is the figure an accountant reads
                # - and the signed columns are debit minus credit whatever the side, because a trial
                # balance closes when the signed column sums to zero. The first version returned
                # only the natural side, and its test "did not close" on a perfectly balanced
                # ledger: two accounts each showing +225.50 sum to 451, not 0.
                "opening": (opening_signed if row.normal_balance == "debit" else -opening_signed),
                "opening_signed": opening_signed,
                "debit": Decimal(row.debit),
                "credit": Decimal(row.credit),
                "closing": closing_signed if row.normal_balance == "debit" else -closing_signed,
                "closing_signed": closing_signed,
                # THE OLD NAMES ARE THE CLOSING FIGURES, because with no period the closing IS the
                # movement: nothing in this ledger had an opening before the first entry.
                "balance": closing_signed if row.normal_balance == "debit" else -closing_signed,
                "signed_balance": closing_signed,
            }
        )
    return out
