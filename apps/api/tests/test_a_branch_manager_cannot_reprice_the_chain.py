"""A branch manager cannot change a price that applies to the whole pharmacy.

THE DEFECT THIS PINS, measured on 27 Dec 2026. PUT /medications/{id}/packaging needs inventory.edit,
which branch_manager holds, and the catalogue has no branch scope at all: a manager who is a member
of branch A only set a price of 300.00 through this route and branch B - which they cannot even read
- sold at 300.00. One branch's manager repricing every other branch's till is the same class as the
purchase-return escape: a role reaching outside the branches it belongs to.

The route now refuses a caller who is not global, with a sentence that says why, and the test's
second arm is the one that stops the fix from being a wall: the owner can still change a price.
"""

import uuid
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from tests.test_pos_api import _login, _seed_role_user
from tests.test_receivables_w2 import Env, _env, actor, branch  # noqa: F401


async def _a_unit_id(db_session: AsyncSession) -> uuid.UUID:
    return (await db_session.execute(text("SELECT id FROM units LIMIT 1"))).scalar_one()


def _body(unit_id: uuid.UUID, price: str) -> dict:
    return {
        "levels": [
            {
                "level": 1,
                "unit_id": str(unit_id),
                "name_ar": "علبة",
                "qty_in_parent": None,
                "selling_price": price,
                "is_sellable": True,
                "is_default_sale": True,
            }
        ],
        "price_source": "manual",
    }


async def test_a_branch_manager_cannot_set_a_chain_wide_price(
    client, db_session: AsyncSession, branch: Branch  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    unit_id = await _a_unit_id(db_session)
    username = await _seed_role_user(db_session, "branch_manager", branch.id)
    csrf = await _login(client, username)
    env = Env(csrf, {"branch_id": str(branch.id)}, None, None)  # type: ignore[arg-type]

    refused = await client.put(
        f"/api/v1/medications/{uuid.uuid4()}/packaging",
        headers={"X-CSRF-Token": env.csrf},
        json=_body(unit_id, "300.00"),
    )
    assert refused.status_code == 403, (
        "a branch manager set a price that applies to every branch: "
        f"{refused.status_code} {refused.text}"
    )
    assert "owner" in refused.json()["error"]["message"].lower()


async def test_the_owner_can_still_change_a_price(
    client, db_session: AsyncSession, branch: Branch  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """The negative arm: a refusal that also refuses the owner is not a fix."""
    unit_id = await _a_unit_id(db_session)
    username = await _seed_role_user(db_session, "super_admin", branch.id)
    csrf = await _login(client, username)
    env = Env(csrf, {"branch_id": str(branch.id)}, None, None)  # type: ignore[arg-type]

    answer = await client.put(
        f"/api/v1/medications/{uuid.uuid4()}/packaging",
        headers={"X-CSRF-Token": env.csrf},
        json=_body(unit_id, "300.00"),
    )
    assert answer.status_code != 403, answer.text
