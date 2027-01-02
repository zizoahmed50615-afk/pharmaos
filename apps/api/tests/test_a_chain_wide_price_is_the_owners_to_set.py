"""A chain-wide price is the owner's to set; the manager's attempt leaves it alone.

THE DEFECT THIS PINS, measured on 27 Dec 2026. PUT /medications/{id}/packaging needs inventory.edit,
which branch_manager holds, and the catalogue has no branch scope: a manager who is a member of
branch A only set 300.00 through this route and branch B - which they cannot even read - sold at
300.00. One branch's manager repricing every other branch's till.

The test that pins the refusal is only half of it: this one drives a REAL product with a REAL price,
so the assertion is not "the request was refused" but "the price is still 10.00 afterwards". A guard
that answers 403 after the write would pass the other test and fail this one.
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


def _level(unit_id: uuid.UUID, price: str) -> dict:
    return {
        "level": 1,
        "unit_id": str(unit_id),
        "name_ar": "علبة",
        "qty_in_parent": None,
        "selling_price": price,
        "is_sellable": True,
        "is_default_sale": True,
    }


async def _price_of(client, medication_id: str) -> Decimal:  # type: ignore[no-untyped-def]
    """The price the till would charge, read from the product the way the editor reads it."""
    answer = await client.get(f"/api/v1/medications/{medication_id}")
    assert answer.status_code == 200, answer.text
    levels = answer.json()["data"]["packaging"]
    return Decimal(str(levels[0]["selling_price"]))


async def test_the_managers_price_does_not_land_and_the_owners_does(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    unit_id = await _a_unit_id(db_session)

    owner = await _seed_role_user(db_session, "super_admin", branch.id)
    owner_csrf = await _login(client, owner)
    owner_env = Env(owner_csrf, {"branch_id": str(branch.id)}, None, None)  # type: ignore[arg-type]

    created = await client.post(
        "/api/v1/medications",
        headers={"X-CSRF-Token": owner_env.csrf},
        json={"trade_name": f"دوا {uuid.uuid4().hex[:6]}", "packaging": _level(unit_id, "10.00")},
    )
    assert created.status_code == 200, created.text
    medication_id = created.json()["data"]["id"]
    assert await _price_of(client, medication_id) == Decimal("10.00")

    # The manager of one branch tries to reprice the whole pharmacy.
    manager = await _seed_role_user(db_session, "branch_manager", branch.id)
    manager_csrf = await _login(client, manager)
    manager_env = Env(manager_csrf, {"branch_id": str(branch.id)}, None, None)  # type: ignore[arg-type]
    refused = await client.put(
        f"/api/v1/medications/{medication_id}/packaging",
        headers={"X-CSRF-Token": manager_env.csrf},
        json={"levels": [_level(unit_id, "300.00")], "price_source": "manual"},
    )
    assert refused.status_code == 403, refused.text
    assert await _price_of(client, medication_id) == Decimal(
        "10.00"
    ), "the manager's price landed even though the request was refused"

    # And the owner can still correct a price - a refusal that also refuses the owner is not a fix.
    # A fresh login, because the session cookie and its CSRF token moved when the manager signed in.
    owner_csrf = await _login(client, owner)
    owner_env = Env(owner_csrf, {"branch_id": str(branch.id)}, None, None)  # type: ignore[arg-type]
    changed = await client.put(
        f"/api/v1/medications/{medication_id}/packaging",
        headers={"X-CSRF-Token": owner_env.csrf},
        json={"levels": [_level(unit_id, "300.00")], "price_source": "manual"},
    )
    assert changed.status_code == 200, changed.text
    assert await _price_of(client, medication_id) == Decimal("300.00")
