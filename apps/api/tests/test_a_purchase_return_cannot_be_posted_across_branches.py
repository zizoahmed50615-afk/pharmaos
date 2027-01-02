"""A branch manager cannot post another branch's purchase return.

THE DEFECT THIS PINS, measured on 27 Dec 2026. A branch_manager who is a member of branch A only
posted branch B's purchase return: HTTP 200, B's lot 10 -> 0 units, B's payable 50.00 -> 0.00, while
the same user got 403 on GET /inventory?branch_id=B. The guard had a name: ENTITY_PATH_PARAMS mapped
"return_id" to `returns`, the CUSTOMER returns table, and the three purchase-return routes passed a
PURCHASE return id in a parameter of that name. Nothing resolved, the guard left the id to the
handler, and the handler used the document's own branch and never asked who was calling.

This is the scenario, driven over HTTP, with the document created for real in B and the attacker
seeded as a real member of A. The cause was fixed in the commit before this test; this is the test
that would have caught it on the day it was written.
"""

import uuid
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.services import purchase_return_service
from pharmaos_api.timeutil import pharmacy_today
from tests.test_pos_api import _login, _seed_role_user
from tests.test_purchase_returns import _batch_quantity, _payable, _stock
from tests.test_receivables_w2 import Env, _env, actor, branch  # noqa: F401
from tests.test_supplier_payment_drawer import _supplier_owed


async def _other_branch(db_session: AsyncSession) -> Branch:
    other = Branch(name=f"فرع آخر {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(other)
    await db_session.flush()
    await db_session.commit()
    return other


async def test_a_manager_of_another_branch_cannot_post_this_return(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    # Branch B: a distributor we owe, a lot of ten, and a return of all ten staged for real.
    other = await _other_branch(db_session)
    supplier = await _supplier_owed(db_session, other.id)
    _, batch_id = await _stock(db_session, actor, other, "10", "5.00", supplier.id)
    staged = await purchase_return_service.create_draft(
        db_session,
        actor=actor,
        branch_id=other.id,
        supplier_id=supplier.id,
        lines=[
            purchase_return_service.PurchaseReturnLine(batch_id=batch_id, quantity=Decimal("10"))
        ],
        return_date=pharmacy_today(),
    )
    return_id = staged["id"]
    payable_before = await _payable(db_session, supplier.id)

    # The attacker: a branch_manager with a REAL membership of branch A and nothing in B.
    username = await _seed_role_user(db_session, "branch_manager", branch.id)
    csrf = await _login(client, username)
    env = Env(csrf, {"branch_id": str(branch.id)}, None, None)  # type: ignore[arg-type]

    refused = await client.post(
        f"/api/v1/purchases/returns/{return_id}/post",
        headers={"X-CSRF-Token": env.csrf},
    )
    assert refused.status_code == 404, (
        "a branch manager posted another branch's purchase return: "
        f"{refused.status_code} {refused.text}"
    )

    # And nothing moved: the guard's refusal must be before the effect, not after it.
    assert await _batch_quantity(db_session, batch_id) == Decimal("10")
    assert await _payable(db_session, supplier.id) == payable_before


async def test_the_same_manager_cannot_read_or_cancel_it_either(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    other = await _other_branch(db_session)
    supplier = await _supplier_owed(db_session, other.id)
    _, batch_id = await _stock(db_session, actor, other, "10", "5.00", supplier.id)
    staged = await purchase_return_service.create_draft(
        db_session,
        actor=actor,
        branch_id=other.id,
        supplier_id=supplier.id,
        lines=[
            purchase_return_service.PurchaseReturnLine(batch_id=batch_id, quantity=Decimal("1"))
        ],
        return_date=pharmacy_today(),
    )
    return_id = staged["id"]

    username = await _seed_role_user(db_session, "branch_manager", branch.id)
    csrf = await _login(client, username)
    env = Env(csrf, {"branch_id": str(branch.id)}, None, None)  # type: ignore[arg-type]

    read = await client.get(f"/api/v1/purchases/returns/{return_id}")
    assert read.status_code == 404, read.text
    cancelled = await client.post(
        f"/api/v1/purchases/returns/{return_id}/cancel",
        headers={"X-CSRF-Token": env.csrf},
        json={"reason": "not mine"},
    )
    assert cancelled.status_code == 404, cancelled.text
