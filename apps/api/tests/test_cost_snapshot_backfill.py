"""Migration 20261207000100 — the historical backfill recovers the cost a sale really had.

Production databases that already ran the batch-price PATCH (1f2470b) hold invoice
lines sold BEFORE a price edit. For those, the batch's current price is the wrong cost;
the right one is the price in force at sale time, which the audit trail still has
(`settings.changed` / scope `batch_purchase_price` / `old_purchase_price`).

This test runs the migration's own UPDATE statements (read from the .sql file, not a
copy) against data produced by the real services, after poisoning every snapshot, and
checks each line gets the cost that was true when it was sold.
"""

import re
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, InvoiceItem, MedicationBatch, ReturnItem, User
from pharmaos_api.services import inventory_service, return_service
from tests.test_reports_m4 import _first_item, _make_strip_med, _sell

_MIGRATION = (
    Path(__file__).resolve().parents[3]
    / "supabase"
    / "migrations"
    / "20261207000100_sale_line_unit_cost_snapshot.sql"
)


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


def _backfill_updates() -> list[str]:
    """The migration's two UPDATE statements, verbatim (comments stripped)."""
    code = "\n".join(
        line
        for line in _MIGRATION.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("--")
    )
    updates = [s.strip() for s in code.split(";") if re.match(r"\s*UPDATE\b", s, re.I)]
    assert len(updates) == 2, "migration layout changed — update this test"
    return updates


async def _reprice(db: AsyncSession, actor: User, branch: Branch, price: str) -> None:
    batch = (
        await db.execute(
            select(MedicationBatch).where(
                MedicationBatch.branch_id == branch.id, MedicationBatch.status == "active"
            )
        )
    ).scalar_one()
    await inventory_service.update_batch_purchase_price(
        db, actor=actor, batch=batch, purchase_price=Decimal(price), reason="supplier invoice fix"
    )
    # A reprice is its own unit of work in production — its own request, its own
    # transaction. Commit here for the same reason: PostgreSQL's NOW() is the
    # TRANSACTION's start time, so three reprices inside one transaction carry one
    # timestamp and the audit trail can no longer say which came first. That is what
    # the backfill reads.
    await db.commit()


async def test_backfill_restores_the_cost_in_force_at_sale_time(
    db_session: AsyncSession, owner_session: AsyncSession, actor: User, branch: Branch
) -> None:
    # The drawer this file never opened. A real float, not 0.00: the test pays a CASH refund out
    # through return_service, which goes through require_drawer_covers against the session the
    # credit note carries, so a zero float refuses it with E-CSH-003 - a different red wearing this
    # file's name. The imported `_sell` from test_reports_m4 does not bring that module's autouse
    # fixture with it, which is why this is explicit rather than inherited.
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, actor, branch.id, opening_float=Decimal("1000.00"))
    barcode = await _make_strip_med(db_session, branch.id, purchase_price="2.00")

    inv_a = await _sell(db_session, actor, branch, barcode, strips=2)  # cost 2.00
    await db_session.commit()  # a sale is its own transaction (and its own NOW())
    await _reprice(db_session, actor, branch, "3.00")
    inv_b = await _sell(db_session, actor, branch, barcode, strips=1)  # cost 3.00
    await db_session.commit()
    await _reprice(db_session, actor, branch, "4.00")
    # THE THIRD SALE IS BELOW COST BY CONSTRUCTION: the strip sells at 30.00 and the reprice puts
    # its cost at 40.00. That is the point of the third snapshot - the cost in force at sale time
    # changed again - so the sale says at its own call site that it is selling below cost, which is
    # the convention this rule asks for. Without it the below-cost guard refuses the sale and this
    # test measures that refusal instead of the backfill.
    inv_c = await _sell(
        db_session, actor, branch, barcode, strips=1, acknowledge_below_cost=True
    )  # cost 4.00 (current)
    await db_session.commit()

    item_a = await _first_item(db_session, inv_a)
    item_b = await _first_item(db_session, inv_b)
    item_c = await _first_item(db_session, inv_c)
    id_a, id_b, id_c = item_a.id, item_b.id, item_c.id  # plain values survive expire_all()
    assert (item_a.unit_cost, item_b.unit_cost, item_c.unit_cost) == (
        Decimal("2.0000"),
        Decimal("3.0000"),
        Decimal("4.0000"),
    )  # what the live code writes — the backfill must be able to reproduce it

    # Return one strip of the OLDEST sale: it must be costed like that sale (2.00).
    credit = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=inv_a.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item_a.id,
                quantity=Decimal(1),
                condition="sound",
            )
        ],
        refund_method="cash",
    )
    credit_id = credit.id  # plain value: expire_all() below would make this IO

    # Poison every snapshot THIS TEST OWNS, then replay the migration's backfill
    # statements. Scoped on purpose: a global UPDATE also rewrites rows other test
    # files left in the shared QA database, and a deliberately dirty invoice from
    # another file makes the ledger invariant fire on commit — a failure that has
    # nothing to do with the backfill under test.
    #
    # THE POISON RUNS WHERE A MIGRATION RUNS, NOT WHERE THE PRODUCT RUNS (30 Dec 2026). A
    # financial row is append-only and the guard says so: `return_items` refuses an UPDATE
    # ("correct return_items by a reversing entry, not by UPDATE"), so this test's own setup
    # was the first thing the guard caught. The guard is right and stays: no product code
    # path may rewrite a snapshot. But "this row was written before the backfill existed,
    # with no cost" is a state only a MIGRATION can create, so the test creates it the way
    # `_backfill_updates` already does its own work — on the owner connection with the
    # replication role dropped, below. Setup is not an act the product permits; the
    # assertions after it still read through `db_session`, where the guard is in force.
    # The migration's own statements are global by design (they backfill the whole
    # ledger). Replaying them in a shared QA database can touch rows another file
    # left deliberately inconsistent, so the replay runs the way the migration did:
    # with the deferred invariant out of the way for the length of the transaction.
    # OWNER CONNECTION, deliberately (2026-12-21): the replay is the migration's
    # own act - global statements with the replication role dropped, a superuser
    # setting app_user may not use. The fixture's rows are committed first so the
    # owner connection reads them instead of waiting on the open transaction's
    # locks (the second-connection hazard: a share lock plus ACCESS EXCLUSIVE
    # reads as a hang, not as an error). Assertions after this read db_session.
    await db_session.commit()
    await owner_session.execute(text("SET LOCAL session_replication_role = replica"))
    await owner_session.execute(
        text("UPDATE invoice_items SET unit_cost = 999 WHERE invoice_id = ANY(:ids)").bindparams(
            ids=[inv_a.id, inv_b.id, inv_c.id]
        )
    )
    await owner_session.execute(
        text("UPDATE return_items SET unit_cost = 999 WHERE return_id = ANY(:ids)").bindparams(
            ids=[credit_id]
        )
    )
    for statement in _backfill_updates():
        await owner_session.execute(text(statement))
    await owner_session.execute(text("SET LOCAL session_replication_role = origin"))
    await owner_session.commit()
    db_session.expire_all()

    costs = {
        row.id: row.unit_cost
        for row in (
            await db_session.execute(
                select(InvoiceItem).where(InvoiceItem.id.in_([id_a, id_b, id_c]))
            )
        ).scalars()
    }
    assert costs[id_a] == Decimal("2.0000")  # earlier edit's old price
    assert costs[id_b] == Decimal("3.0000")  # the SECOND edit's old price (not 4.00)
    assert costs[id_c] == Decimal("4.0000")  # no later edit → current price

    # This credit note's line, not "the last row in the table": the QA database is
    # shared, so an unordered [-1] picks up whatever another file inserted.
    ret_item = (
        await db_session.execute(
            select(ReturnItem).where(
                ReturnItem.return_id == credit_id,
                ReturnItem.invoice_item_id == item_a.id,
            )
        )
    ).scalar_one()
    assert ret_item.unit_cost == Decimal("2.0000")  # copied from the original sold line
