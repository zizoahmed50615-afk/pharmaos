"""The ledger's rules hold at BOTH boundaries: the service refuses them readably, the database
refuses them at all.

Plan rows FIN-A02, FIN-A03, FIN-B01, FIN-B02, FIN-B03 and FIN-B05. The point of testing both
boundaries is not thoroughness for its own sake: a rule that lives only in a service is a rule with
a
second way around it, and the second way is the one that will be taken at 2am by a fix in SQL. So
each
refusal below is proved twice - once through ``gl_service``, where a person gets a sentence, and
once
through raw SQL, where nothing but the database is watching.

THE DEFERRED RULE IS MADE IMMEDIATE IN THE RAW-SQL ARMS. The balance check is a CONSTRAINT TRIGGER
deferrable to COMMIT, which is what lets lines arrive after their entry; ``SET CONSTRAINTS ALL
IMMEDIATE`` fires it inside the test's transaction so the refusal is measured here rather than at a
commit the test would have to fake.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import GlAccount, GlJournalEntry
from pharmaos_api.services import gl_service
from pharmaos_api.services.gl_service import GlLine

CASH = "1101"
BANK = "1102"
SALES = "4101"
SUMMARY = "1100"  # النقدية وما في حكمها - a heading, not a leaf


async def _account(session: AsyncSession, code: str) -> GlAccount:
    return (await session.execute(select(GlAccount).where(GlAccount.code == code))).scalar_one()


async def test_the_chart_is_the_plan_s_range_and_a_rename_does_not_move_an_account(
    db_session: AsyncSession,
):
    """FIN-A02: 40 to 60 accounts, and the code is the identity while the name is not."""
    chart = await gl_service.chart(db_session)
    codes = [row["code"] for row in chart]
    assert 40 <= len(codes) <= 60, f"the chart holds {len(codes)} accounts, outside 40-60"
    assert len(set(codes)) == len(codes), "two accounts share a code"
    assert codes == sorted(codes), "the chart is not returned in code order"

    # THE HEADINGS EXIST AND ARE NOT POSTABLE, which is what makes the tree a tree.
    summary = await _account(db_session, SUMMARY)
    assert summary.is_postable is False
    assert any(row["parent_code"] == SUMMARY for row in chart), "the heading has no children"

    # A RENAME IS A NAME CHANGE. The code, the type and the side survive it.
    summary.name_ar = "نقدية وما يعادلها"
    await db_session.flush()
    again = await _account(db_session, SUMMARY)
    assert again.code == SUMMARY
    assert again.account_type == "asset" and again.normal_balance == "debit"
    assert again.name_ar == "نقدية وما يعادلها"


async def test_a_balanced_entry_posts_and_the_trial_balance_closes(db_session: AsyncSession):
    """FIN-B01/B03: the happy path, and the arithmetic that makes it a ledger."""
    before = await gl_service.trial_balance(db_session)
    entry = await gl_service.post_entry(
        db_session,
        journal_code="SALES",
        entry_date=dt.date(2027, 1, 1),
        lines=[
            GlLine(CASH, debit=Decimal("125.50")),
            GlLine(SALES, credit=Decimal("125.50")),
        ],
        memo="a cash sale",
    )
    await db_session.flush()
    assert entry.status == "posted" and entry.posted_at is not None
    assert entry.entry_no > 0

    after = await gl_service.trial_balance(db_session)
    # A TRIAL BALANCE CLOSES WHEN THE SIGNED COLUMN SUMS TO ZERO, which is the same statement as
    # "total debits equal total credits" - the natural-side figures of a balanced ledger do not sum
    # to zero and never did.
    assert sum(row["signed_balance"] for row in after) == 0, "the trial balance does not close"
    assert sum(row["debit"] for row in after) == sum(row["credit"] for row in after)
    assert len(after) >= len(before)
    # THE FIGURE IS WHAT THIS TEST ADDED, not the table's total: the QA database is reused, and a
    # test that asserts an absolute balance passes once and then fails for the next person - the
    # same
    # defect this repository fixed in the stock-movement coverage test an hour earlier.
    was = {row["code"]: row["debit"] for row in before}
    cash = next(row for row in after if row["code"] == CASH)
    assert cash["debit"] - was.get(CASH, Decimal(0)) == Decimal("125.5000")
    assert cash["balance"] == cash["signed_balance"], "a debit account's columns disagree"


async def test_an_unbalanced_entry_is_refused_by_the_service_and_by_the_database(
    db_session: AsyncSession,
):
    """FIN-B03, twice: a sentence through the service, a refusal through raw SQL."""
    with pytest.raises(ApiError) as service_side:
        await gl_service.post_entry(
            db_session,
            journal_code="SALES",
            entry_date=dt.date(2027, 1, 1),
            lines=[GlLine(CASH, debit=Decimal("100")), GlLine(SALES, credit=Decimal("90"))],
        )
    assert "debit 100" in str(service_side.value) and "credit 90" in str(service_side.value), str(
        service_side.value
    )

    # THE DATABASE ARM: written by hand, with nothing but the constraint watching.
    journal_id = (
        await db_session.execute(text("SELECT id FROM gl_journals WHERE code = 'GEN'"))
    ).scalar_one()
    entry_id = (
        await db_session.execute(
            text(
                "INSERT INTO gl_journal_entries (journal_id, entry_date, status, posted_at) "
                "VALUES (:j, DATE '2027-01-01', 'posted', NOW()) RETURNING id"
            ),
            {"j": journal_id},
        )
    ).scalar_one()
    for line_no, (code, debit, credit) in enumerate([(CASH, 100, 0), (SALES, 0, 90)], start=1):
        account_id = (await _account(db_session, code)).id
        await db_session.execute(
            text(
                "INSERT INTO gl_journal_lines (entry_id, line_no, account_id, debit, credit) "
                "VALUES (:e, :n, :a, :d, :c)"
            ),
            {"e": entry_id, "n": line_no, "a": account_id, "d": debit, "c": credit},
        )
    with pytest.raises(DBAPIError) as database_side:
        await db_session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    assert "must balance" in str(database_side.value), str(database_side.value)
    await db_session.rollback()


async def test_a_summary_account_refuses_a_posting_at_both_boundaries(db_session: AsyncSession):
    """FIN-A03: money lands on leaves. The heading's figure is the sum of its children."""
    with pytest.raises(ApiError) as service_side:
        await gl_service.post_entry(
            db_session,
            journal_code="GEN",
            entry_date=dt.date(2027, 1, 1),
            lines=[GlLine(SUMMARY, debit=Decimal("10")), GlLine(SALES, credit=Decimal("10"))],
        )
    assert "summary account" in str(service_side.value), str(service_side.value)

    journal_id = (
        await db_session.execute(text("SELECT id FROM gl_journals WHERE code = 'GEN'"))
    ).scalar_one()
    entry_id = (
        await db_session.execute(
            text(
                "INSERT INTO gl_journal_entries (journal_id, entry_date, status) "
                "VALUES (:j, DATE '2027-01-01', 'draft') RETURNING id"
            ),
            {"j": journal_id},
        )
    ).scalar_one()
    summary_id = (await _account(db_session, SUMMARY)).id
    with pytest.raises(DBAPIError) as database_side:
        await db_session.execute(
            text(
                "INSERT INTO gl_journal_lines (entry_id, line_no, account_id, debit, credit) "
                "VALUES (:e, 1, :a, 10, 0)"
            ),
            {"e": entry_id, "a": summary_id},
        )
    assert "summary account" in str(database_side.value), str(database_side.value)
    await db_session.rollback()


async def test_the_database_holds_the_key_the_foreign_key_and_the_line_checks(
    db_session: AsyncSession,
):
    """FIN-B01: uniqueness, the foreign keys and the CHECKs are the database's, not the service's.

    The service proves each of these with a sentence; this test proves the same rules with nothing
    but the schema watching. A rule that exists only in a service is a rule with a second way
    around it, and the second way is a fix in SQL at 2am.
    """
    journal_id = (
        await db_session.execute(text("SELECT id FROM gl_journals WHERE code = 'GEN'"))
    ).scalar_one()

    # ONE ENTRY PER DOCUMENT, refused by uq_gl_entries_source and not by a lookup that ran first.
    source = uuid.uuid4()
    await db_session.execute(
        text(
            "INSERT INTO gl_journal_entries (journal_id, entry_date, status, source_type, "
            "source_id) VALUES (:j, DATE '2027-01-01', 'draft', 'invoice', :s)"
        ),
        {"j": journal_id, "s": source},
    )
    with pytest.raises(DBAPIError) as duplicate:
        await db_session.execute(
            text(
                "INSERT INTO gl_journal_entries (journal_id, entry_date, status, source_type, "
                "source_id) VALUES (:j, DATE '2027-01-01', 'draft', 'invoice', :s)"
            ),
            {"j": journal_id, "s": source},
        )
    assert "uq_gl_entries_source" in str(duplicate.value), str(duplicate.value)
    await db_session.rollback()

    entry_id = (
        await db_session.execute(
            text(
                "INSERT INTO gl_journal_entries (journal_id, entry_date, status) "
                "VALUES (:j, DATE '2027-01-01', 'draft') RETURNING id"
            ),
            {"j": journal_id},
        )
    ).scalar_one()

    # A LINE POINTS AT A REAL ACCOUNT. Nothing in the schema lets it point at nothing.
    with pytest.raises(DBAPIError) as no_account:
        await db_session.execute(
            text(
                "INSERT INTO gl_journal_lines (entry_id, line_no, account_id, debit, credit) "
                "VALUES (:e, 1, :a, 10, 0)"
            ),
            {"e": entry_id, "a": uuid.uuid4()},
        )
    assert "account" in str(no_account.value) and "does not exist" in str(no_account.value), str(
        no_account.value
    )
    await db_session.rollback()

    entry_id = (
        await db_session.execute(
            text(
                "INSERT INTO gl_journal_entries (journal_id, entry_date, status) "
                "VALUES (:j, DATE '2027-01-01', 'draft') RETURNING id"
            ),
            {"j": journal_id},
        )
    ).scalar_one()
    cash_id = (await _account(db_session, CASH)).id

    # A LINE IS ONE SIDE, and it is never negative. Both are CHECKs on the row.
    with pytest.raises(DBAPIError) as two_sides:
        await db_session.execute(
            text(
                "INSERT INTO gl_journal_lines (entry_id, line_no, account_id, debit, credit) "
                "VALUES (:e, 1, :a, 10, 10)"
            ),
            {"e": entry_id, "a": cash_id},
        )
    assert "chk_gl_lines_one_side" in str(two_sides.value), str(two_sides.value)
    await db_session.rollback()

    entry_id = (
        await db_session.execute(
            text(
                "INSERT INTO gl_journal_entries (journal_id, entry_date, status) "
                "VALUES (:j, DATE '2027-01-01', 'draft') RETURNING id"
            ),
            {"j": journal_id},
        )
    ).scalar_one()
    with pytest.raises(DBAPIError) as negative:
        await db_session.execute(
            text(
                "INSERT INTO gl_journal_lines (entry_id, line_no, account_id, debit, credit) "
                "VALUES (:e, 1, :a, -10, 0)"
            ),
            {"e": entry_id, "a": cash_id},
        )
    assert "chk_gl_lines_non_negative" in str(negative.value), str(negative.value)
    await db_session.rollback()


async def test_one_document_posts_once(db_session: AsyncSession):
    """FIN-B05: the idempotency key is the document, not a string the caller invents."""
    source = uuid.uuid4()
    first = await gl_service.post_entry(
        db_session,
        journal_code="SALES",
        entry_date=dt.date(2027, 1, 1),
        lines=[GlLine(CASH, debit=Decimal("40")), GlLine(SALES, credit=Decimal("40"))],
        source_type="invoice",
        source_id=source,
    )
    await db_session.flush()
    assert first.source_id == source

    with pytest.raises(ApiError) as refusal:
        await gl_service.post_entry(
            db_session,
            journal_code="SALES",
            entry_date=dt.date(2027, 1, 1),
            lines=[GlLine(CASH, debit=Decimal("40")), GlLine(SALES, credit=Decimal("40"))],
            source_type="invoice",
            source_id=source,
        )
    assert "already has a journal entry" in str(refusal.value), str(refusal.value)


async def test_a_posted_entry_is_reversed_rather_than_edited(db_session: AsyncSession):
    """FIN-B02: the correction is a document with a reference, not an edit nobody can see."""
    entry = await gl_service.post_entry(
        db_session,
        journal_code="SALES",
        entry_date=dt.date(2027, 1, 1),
        lines=[GlLine(CASH, debit=Decimal("75")), GlLine(SALES, credit=Decimal("75"))],
        memo="a sale that will be reversed",
    )
    await db_session.flush()

    reversal = await gl_service.reverse_entry(
        db_session, entry_id=entry.id, memo="the sale was entered twice"
    )
    await db_session.flush()

    assert reversal.reversal_of_id == entry.id
    assert reversal.status == "posted"
    original = (
        await db_session.execute(select(GlJournalEntry).where(GlJournalEntry.id == entry.id))
    ).scalar_one()
    assert original.status == "reversed"

    # THE PAIR NETS TO ZERO IN THE MONTH THAT WAS WRONG, so the trial balance is clean again.
    after = await gl_service.trial_balance(db_session)
    assert sum(row["signed_balance"] for row in after) == 0

    # AND THE DATABASE REFUSES AN EDIT TO THE POSTED ENTRY ITSELF, not just the service.
    with pytest.raises(DBAPIError) as refusal:
        await db_session.execute(
            text("UPDATE gl_journal_entries SET entry_date = DATE '2027-03-01' WHERE id = :e"),
            {"e": entry.id},
        )
    assert "posted" in str(refusal.value), str(refusal.value)
    await db_session.rollback()
