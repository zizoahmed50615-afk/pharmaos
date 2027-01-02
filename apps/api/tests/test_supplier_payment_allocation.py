"""A payment settles its own branch's debt, and the fact is recorded rather than re-derived.

THE DEFECT THIS PINS. A supplier payment was recorded against the SUPPLIER and nothing else: the
per-order "settled" figure was recomputed at read time by pooling every `supplier_payment` entry of
that supplier and applying it oldest-debt-first, with no branch predicate. An Egyptian chain buys
from one distributor on one account and receives into branches, so the pool spans the chain - and
money taken in branch A settled branch B's OLDER invoice while A's own order still read unpaid.
Nobody chose that; an ordering rule did, and neither screen said so.

WHAT CHANGES. The payment names the orders it settles, at the moment it is taken, within the branch
that paid (20261230005000). The balance stays the ledger's chain-wide sum - that was the owner's
decision and this table does not touch it - but a per-order figure is now a record a person can
point at rather than a rule re-run at read time. Rows written before the table keep the old answer:
no backfill was decided, so the pool still settles what nothing allocated.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Supplier
from pharmaos_api.services import pilot_import, purchase_service
from pharmaos_api.timeutil import pharmacy_today
from tests.test_receivables_w2 import Env, _env, actor, branch  # noqa: F401


async def _invoice(
    db: AsyncSession,
    branch_id: uuid.UUID,
    supplier_id: uuid.UUID,
    amount: str,
    days_ago: int,
    number: str,
) -> uuid.UUID:
    """A delivered order that posted a payable, dated so "oldest first" has something to sort."""
    po_id = (
        await db.execute(
            text(
                "INSERT INTO purchase_orders"
                " (branch_id, supplier_id, status, po_number, currency_code, order_date)"
                " VALUES (:b, :s, 'received', :n, 'EGP', CAST(:d AS date)) RETURNING id"
            ).bindparams(
                b=branch_id,
                s=supplier_id,
                n=number,
                d=pharmacy_today() - dt.timedelta(days=days_ago),
            )
        )
    ).scalar_one()
    await pilot_import.post_supplier_payable(
        db,
        actor=None,
        branch_id=branch_id,
        supplier_id=supplier_id,
        amount=Decimal(amount),
        purchase_order_id=po_id,
        note="delivery",
    )
    await db.commit()
    return po_id


async def _pay(
    client: httpx.AsyncClient,
    env: Env,
    branch_id: uuid.UUID,
    supplier_id: uuid.UUID,
    amount: str,
    reference: str,
) -> httpx.Response:
    return await client.post(
        f"/api/v1/purchases/suppliers/{supplier_id}/payments",
        headers={"X-CSRF-Token": env.csrf},
        json={
            "amount": amount,
            # A bank transfer: this test is about which order the money settles, not about the
            # drawer, and a cash payment would also have to fit in the shift's float.
            "method": "bank",
            "branch_id": str(branch_id),
            "note": "دفعة للمندوب",
            "reference": reference,
        },
    )


async def _settlement(db: AsyncSession, branch_id: uuid.UUID, supplier_id: uuid.UUID) -> dict:
    rows, _ = await purchase_service.list_purchase_orders(db, branch_id=branch_id)
    await purchase_service.attach_settlement(db, rows)
    row = next(r for r in rows if str(r["supplier_id"]) == str(supplier_id))
    return row["settlement"]  # type: ignore[return-value]


async def test_a_payment_settles_its_own_branch_not_the_older_debt_next_door(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Branch B's invoice is older, and the payment is taken in A: B must stay owed.

    THE ASSERTION ORDER IS DELIBERATE. The behaviour comes first - the branch next door still reads
    owed - because that is what the operator sees and what fails on the tip. The recorded allocation
    comes after it, as the reason the behaviour holds; a test that only checked the record would
    pass on a tree that writes allocations and then ignores them.
    """
    env = await _env(client, db_session, branch)  # branch A, super_admin, drawer open
    next_door = Branch(name=f"فرع ب {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(next_door)
    supplier = Supplier(name=f"مورد {uuid.uuid4().hex[:8]}", is_active=True)
    db_session.add(supplier)
    await db_session.commit()

    # The branch next door owes first, and it is the older debt: the pool rule would settle it.
    await _invoice(db_session, next_door.id, supplier.id, "250.00", days_ago=30, number="PO-B-1")
    mine = await _invoice(db_session, branch.id, supplier.id, "250.00", days_ago=1, number="PO-A-1")

    paid = await _pay(client, env, branch.id, supplier.id, "250.00", "RC-1")
    assert paid.status_code == 200, paid.text
    await db_session.commit()

    theirs = await _settlement(db_session, next_door.id, supplier.id)
    assert (
        theirs["state"] == "unpaid"
    ), "the payment taken in branch A settled the branch next door's older debt"
    assert theirs["settled"] == "0.00"
    assert theirs["outstanding"] == "250.00"

    ours = await _settlement(db_session, branch.id, supplier.id)
    assert ours["state"] == "paid", "the branch that paid still reads unpaid"
    assert ours["outstanding"] == "0.00"

    # AND THE REASON IS ON THE RECORD: one allocation, to this branch's order, by this branch.
    allocations = (
        await db_session.execute(
            text(
                "SELECT a.purchase_order_id, a.branch_id, a.settling_branch_id, a.amount"
                " FROM supplier_payment_allocations a"
                " JOIN supplier_ledger_entries e ON e.id = a.payment_entry_id"
                " WHERE NOT a.is_deleted AND e.supplier_id = :s"
            ).bindparams(s=supplier.id)
        )
    ).all()
    assert [str(row[0]) for row in allocations] == [
        str(mine)
    ], "the payment did not record which order it settles"
    assert str(allocations[0][1]) == str(branch.id)
    assert str(allocations[0][2]) == str(branch.id)
    assert Decimal(str(allocations[0][3])) == Decimal("250.00")
