"""What a person bought is health data, and the profile says who may see it.

Section 5.6 of the transformation spec: a medicine purchase history can reveal a diagnosis, so
it is shown only to the permissions that name it. Section 11 adds the rule that a permission
must be enforced where the data leaves the server, not by hiding a button.

The profile itself stays readable by every role that can find a customer - the counter needs a
name, a phone and what is owed. The LINES come out. The invoices stay, because a cashier taking
a payment has to see the numbers, and the clinical record stays, because an allergy is a safety
warning at the point of sale and hiding it from the person serving the queue trades one harm
for a worse one.

Asserted on the RESPONSE, not on a screen: a field the API still sends has been published to
anyone with a browser console.
"""

import uuid

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from tests.test_customer_profile import _h, _user_with_role
from tests.test_receivables_w2 import _env, branch  # noqa: F401  (fixtures + POS environment)


async def _customer_with_a_purchase(client: httpx.AsyncClient, env, branch_id: uuid.UUID) -> dict:
    created = await client.post(
        "/api/v1/customers",
        json={
            "name": f"عميل الخصوصية {uuid.uuid4().hex[:6]}",
            "phone": f"019{uuid.uuid4().int % 10_000_000:08d}",
        },
        headers=_h(env.csrf),
    )
    assert created.status_code in (200, 201), created.text
    customer = created.json()["data"]
    await client.post(
        f"/api/v1/customers/{customer['id']}/clinical",
        json={"kind": "allergy", "label": "البنسلين", "severity": "severe"},
        headers=_h(env.csrf),
    )
    sale = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": f"pv-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch_id),
            "lines": [
                {
                    "medication_id": env.ids["med_id"],
                    "packaging_id": env.ids["strip_id"],
                    "quantity": "1",
                }
            ],
            "payments": [{"method": "cash", "amount": "30.00"}],
            "customer_id": customer["id"],
        },
    )
    assert sale.status_code in (200, 201), sale.text
    return customer


async def _as(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    role: str,
    path: str,
    branch_id: uuid.UUID,
) -> dict:
    username, password = await _user_with_role(db_session, role)
    # THE USER MUST BELONG TO THE BRANCH THE SALE WAS RUNG IN. The profile filters invoices by
    # branch scope, and _user_with_role grants the first branch in the table - not the branch
    # this test creates. Without this the profile is legitimately empty and the assertion would
    # be measuring the fixture instead of the permission.
    await db_session.execute(
        text(
            "INSERT INTO user_branches (user_id, branch_id) "
            "SELECT id, :b FROM users WHERE username = :u ON CONFLICT DO NOTHING"
        ),
        {"b": branch_id, "u": username},
    )
    await db_session.commit()
    login = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert login.status_code == 200, login.text
    response = await client.get(path, headers={"X-CSRF-Token": login.json()["data"]["csrf_token"]})
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_a_cashier_sees_the_customer_and_the_debt_but_not_the_medicines(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    customer = await _customer_with_a_purchase(client, env, branch.id)

    profile = await _as(
        client, db_session, "cashier", f"/api/v1/customers/{customer['id']}/profile", branch.id
    )
    assert profile["history_withheld"] is True
    # The person and what they owe are still there: the counter cannot work without them.
    assert profile["customer"]["name"]
    assert profile["account"]["balance"] == "0.00"
    # The medicines are not.
    assert len(profile["invoices"]) == 1, "the invoice header must stay: a payment needs it"
    assert profile["invoices"][0]["lines"] == [], "a cashier was shown what the person bought"
    assert profile["prescriptions"] == []
    assert all(ret["lines"] == [] for ret in profile["returns"])
    # The allergy stays: it is a safety warning at the point of sale.
    assert [f["label"] for f in profile["clinical"]["allergies"]] == ["البنسلين"]


async def test_a_pharmacist_sees_the_medicines(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    customer = await _customer_with_a_purchase(client, env, branch.id)

    profile = await _as(
        client, db_session, "pharmacist", f"/api/v1/customers/{customer['id']}/profile", branch.id
    )
    assert profile["history_withheld"] is False
    assert len(profile["invoices"][0]["lines"]) == 1
    assert profile["invoices"][0]["lines"][0]["quantity"] == "1.000"
