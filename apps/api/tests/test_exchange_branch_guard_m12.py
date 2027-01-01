"""An exchange never crosses branches.

The guard lives two lines from the "invoice must be completed" guard in
exchange_service._load_invoice, which is exactly the kind of check a refactor
deletes by accident. This test makes deleting it a decision: an invoice from
branch A, exchanged against branch B, is refused before anything moves.
"""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import Branch
from pharmaos_api.services import exchange_service, return_service, sales_service
from tests.test_receivables_w2 import (  # noqa: F811 - re-exported fixtures; a local fixture of the same name is defined below
    Env,  # noqa: F401 - imported so pytest can resolve the fixture by name
    _env,
    _post,
    _sale,
    actor,  # noqa: F401 - imported so pytest can resolve the fixture by name
    branch,  # noqa: F401 - imported so pytest can resolve the fixture by name
)


async def test_an_invoice_from_another_branch_cannot_be_exchanged(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    env = await _env(client, db_session, branch)
    sale = await _post(client, env, _sale(branch, env, [{"method": "cash"}]))
    assert sale.status_code == 200, sale.text
    invoice = sale.json()["data"]
    item_id = (
        await db_session.execute(
            text("SELECT id FROM invoice_items WHERE invoice_id = :i"),
            {"i": uuid.UUID(invoice["invoice_id"])},
        )
    ).scalar_one()

    other = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(other)
    await db_session.commit()

    with pytest.raises(ApiError) as refused:
        await exchange_service.create_exchange(
            db_session,
            actor=env.seller,
            branch_id=other.id,  # the OTHER branch asks for this invoice's goods back
            original_invoice_id=uuid.UUID(invoice["invoice_id"]),
            return_lines=[
                return_service.ReturnLine(invoice_item_id=item_id, quantity=1, condition="sound")
            ],
            new_lines=[
                sales_service.SaleLine(
                    medication_id=uuid.UUID(env.ids["med_id"]),
                    packaging_id=uuid.UUID(env.ids["strip_id"]),
                    quantity=1,
                )
            ],
            payments=[],
            refund_method="cash",
            idempotency_key=f"xchg-{uuid.uuid4().hex[:10]}",
        )
    assert (
        "forbidden" in str(refused.value).lower() or "permission" in str(refused.value).lower()
    ), refused.value
