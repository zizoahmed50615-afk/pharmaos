"""Customer debt reproduces from the ledger, per customer and in total.

CORRECT FIGURES, stated before reading the report:
  debt(customer) = credit invoices charged to them
                 - collections received from them
                 - credit notes (returns that cancelled debt)
  and the debtors report's total_outstanding must equal the sum of the rows it
  prints, which must equal the sum of the per-customer balances.

Built through the product's own paths: a credit sale at the till, a collection,
and a return of the credit sale (which cancels debt before it pays cash).
"""

import uuid
from decimal import Decimal

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from pharmaos_api.services import receivables_service, return_service
from tests.customer_support import (
    new_customer,  # noqa: F401 - imported so pytest can resolve the fixture by name
)
from tests.test_receivables_w2 import (
    _customer,
    _env,
    _post,
    _sale,
    actor,  # noqa: F401 - imported so pytest can resolve the fixture by name
    branch,  # noqa: F401 - imported so pytest can resolve the fixture by name
)  # noqa: F401


async def test_customer_debt_reproduces_from_the_ledger(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    first = await _customer(db_session, branch, limit="500.00")
    second = await _customer(db_session, branch, limit="500.00")

    # A: 60.00 sold as 20.00 cash + 40.00 on credit, 10.00 collected, then one
    # strip (30.00) returned - which cancels debt before it pays anything out.
    sale = await _post(
        client,
        env,
        _sale(
            branch,
            env,
            [{"method": "cash", "amount": "20.00"}, {"method": "credit"}],
            customer_id=str(first.id),
        ),
    )
    assert sale.status_code == 200, sale.text
    invoice_id = sale.json()["data"]["invoice_id"]
    collected = await client.post(
        f"/api/v1/customers/{first.id}/collections",
        headers={"X-CSRF-Token": env.csrf},
        json={
            "branch_id": str(branch.id),
            "amount": "10.00",
            "method": "cash",
            "idempotency_key": f"col-{uuid.uuid4().hex[:10]}",
        },
    )
    assert collected.status_code == 200, collected.text

    item_id = (
        (
            await db_session.execute(
                text("SELECT id FROM invoice_items WHERE invoice_id = :i AND NOT is_deleted"),
                {"i": invoice_id},
            )
        )
        .scalars()
        .first()
    )
    await return_service.create_return(
        db_session,
        actor=env.seller,
        original_invoice_id=uuid.UUID(invoice_id),
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item_id, quantity=Decimal(1), condition="sound"
            )
        ],
        refund_method="cash",
    )
    await db_session.commit()

    # B: 60.00 on credit, nothing collected.
    other = await _post(
        client,
        env,
        _sale(branch, env, [{"method": "credit"}], customer_id=str(second.id)),
    )
    assert other.status_code == 200, other.text

    balances = {
        str(first.id): await receivables_service.balance(db_session, first.id),
        str(second.id): await receivables_service.balance(db_session, second.id),
    }
    report = await receivables_service.debtors(db_session, branch_id=branch.id, limit=500)
    rows = {r["customer_id"]: Decimal(r["balance"]) for r in report["debtors"]}
    total = Decimal(report["total_outstanding"])
    rows_sum = sum(rows.values(), Decimal("0"))

    assert balances == {str(first.id): Decimal("0.00"), str(second.id): Decimal("60.00")}, (
        f"debt per customer is wrong: {balances} (want 0.00 for the first - "
        f"40 credit - 10 collected - 30 credit note - and 60.00 for the second)"
    )
    # A customer who owes nothing is not a debtor: the report lists only positive
    # balances, so compare it with the ledger on exactly those customers.
    owing = {k: v for k, v in balances.items() if v > 0}
    assert {k: rows.get(k) for k in owing} == owing, (
        f"the debtors report disagrees with the per-customer balance: report {rows} "
        f"vs ledger {balances}"
    )
    assert set(rows) == set(
        owing
    ), f"the debtors report lists {sorted(rows)} but only {sorted(owing)} owe anything"
    assert total == rows_sum == Decimal("60.00"), (
        f"total outstanding {total} does not equal the rows {rows_sum} " f"(and should be 60.00)"
    )
