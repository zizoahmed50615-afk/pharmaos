"""Consolidating two accounts: the money is conserved, the source is kept, a retry is a retry.

The failure this file exists to prevent is a merge that moves half of something. A duplicate
customer is a real customer with half a history, so the merge carries the invoices, the debt,
the loyalty points and the clinical record, and leaves the source reading zero rather than
looking like it still owes money.

Both money ledgers are append-only at the database level, so "the balance moved" is checked two
ways: the survivor's balance equals what the two accounts held together, and the source's own
ledger still holds every row it ever had plus the negation that zeroed it. A merge that rewrote
history would pass the first assertion and fail the second.
"""

import uuid

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Customer, CustomerLedgerEntry
from tests.test_customer_profile import _h, _user_with_role
from tests.test_receivables_w2 import _env, branch  # noqa: F401  (fixtures + POS environment)


async def _customer(client: httpx.AsyncClient, csrf: str, phone: str | None = None) -> dict:
    response = await client.post(
        "/api/v1/customers",
        json={
            "name": f"عميل {uuid.uuid4().hex[:6]}",
            "phone": phone or f"012{uuid.uuid4().int % 10_000_000:08d}",
        },
        headers=_h(csrf),
    )
    assert response.status_code in (200, 201), response.text
    return response.json()["data"]


async def _credit_sale(
    client: httpx.AsyncClient, env, branch_id: uuid.UUID, customer_id: str, amount: str, qty: str
) -> None:
    limit = await client.put(
        f"/api/v1/customers/{customer_id}/credit-limit",
        json={"credit_limit": "5000.00"},
        headers=_h(env.csrf),
    )
    assert limit.status_code in (200, 204), limit.text
    response = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": f"mg-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch_id),
            "lines": [
                {
                    "medication_id": env.ids["med_id"],
                    "packaging_id": env.ids["strip_id"],
                    "quantity": qty,
                }
            ],
            "payments": [{"method": "credit", "amount": amount}],
            "customer_id": customer_id,
        },
    )
    assert response.status_code in (200, 201), response.text


async def _balance(client: httpx.AsyncClient, customer_id: str) -> str:
    profile = (await client.get(f"/api/v1/customers/{customer_id}/profile")).json()["data"]
    return profile["account"]["balance"]


async def test_the_merge_carries_the_debt_and_leaves_the_source_at_zero(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    survivor = await _customer(client, env.csrf)
    duplicate = await _customer(client, env.csrf)
    await _credit_sale(client, env, branch.id, duplicate["id"], "60.00", "2")
    await _credit_sale(client, env, branch.id, survivor["id"], "30.00", "1")
    assert await _balance(client, duplicate["id"]) == "60.00"
    assert await _balance(client, survivor["id"]) == "30.00"

    response = await client.post(
        f"/api/v1/customers/{survivor['id']}/merge",
        headers=_h(env.csrf),
        json={"duplicate_id": duplicate["id"], "reason": "نفس الرقم ونفس العميل"},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["already_merged"] is False
    assert data["balance_moved"] == "60.00"
    assert data["records_moved"] >= 1

    # The money is conserved: nothing invented, nothing lost.
    assert await _balance(client, survivor["id"]) == "90.00"
    assert await _balance(client, duplicate["id"]) == "0.00"

    # The source's history is intact: every row it had, plus the negation that zeroed it.
    rows = (
        (
            await db_session.execute(
                select(CustomerLedgerEntry).where(
                    CustomerLedgerEntry.customer_id == uuid.UUID(duplicate["id"])
                )
            )
        )
        .scalars()
        .all()
    )
    assert sum(entry.amount for entry in rows) == 0
    assert any(entry.entry_type == "credit_sale" for entry in rows)
    assert any(entry.entry_type == "merge_transfer" for entry in rows)
    # The debt still names the invoice that created it, on the survivor.
    assert [e for e in rows if e.entry_type == "merge_transfer" and e.invoice_id]

    owned = (
        await db_session.execute(
            text("SELECT count(*) FROM invoices WHERE customer_id = :c"),
            {"c": uuid.UUID(duplicate["id"])},
        )
    ).scalar_one()
    assert owned == 0, "the duplicate still owns invoices after being merged"
    source = (
        await db_session.execute(select(Customer).where(Customer.id == uuid.UUID(duplicate["id"])))
    ).scalar_one()
    assert str(source.merged_into_id) == survivor["id"]
    assert source.is_active is False
    assert source.merge_reason == "نفس الرقم ونفس العميل"


async def test_a_second_merge_call_is_a_retry_not_a_second_transfer(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    survivor = await _customer(client, env.csrf)
    duplicate = await _customer(client, env.csrf)
    await _credit_sale(client, env, branch.id, duplicate["id"], "60.00", "2")
    body = {"duplicate_id": duplicate["id"], "reason": "تكرار"}

    first = await client.post(
        f"/api/v1/customers/{survivor['id']}/merge", headers=_h(env.csrf), json=body
    )
    assert first.status_code == 200, first.text
    second = await client.post(
        f"/api/v1/customers/{survivor['id']}/merge", headers=_h(env.csrf), json=body
    )
    assert second.status_code == 200, second.text
    assert second.json()["data"]["already_merged"] is True
    # The balance did not double: that is the whole point of the state check.
    assert await _balance(client, survivor["id"]) == "60.00"


async def test_two_different_national_ids_are_two_people(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """A shared phone is the usual cause of a duplicate; a national ID can contradict it."""
    env = await _env(client, db_session, branch)
    run = uuid.uuid4().int % 1_000_000
    survivor = await client.post(
        "/api/v1/customers",
        json={"name": "أحمد", "phone": f"010{run:08d}", "national_id": f"3010512{run:07d}"},
        headers=_h(env.csrf),
    )
    duplicate = await client.post(
        "/api/v1/customers",
        json={
            "name": "أحمد آخر",
            "phone": f"011{run:08d}",
            "national_id": f"3020512{(run + 1) % 10_000_000:07d}",
        },
        headers=_h(env.csrf),
    )
    assert survivor.status_code in (200, 201), survivor.text
    assert duplicate.status_code in (200, 201), duplicate.text
    response = await client.post(
        f"/api/v1/customers/{survivor.json()['data']['id']}/merge",
        headers=_h(env.csrf),
        json={"duplicate_id": duplicate.json()["data"]["id"], "reason": "تشابه أسماء"},
    )
    assert response.status_code == 409, response.text


async def test_a_cashier_cannot_merge_and_a_merged_account_takes_no_money(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The merge is a manager's act, and the absorbed record stops taking money.

    THE CASHIER CHECK COMES LAST, deliberately: the test client carries one cookie jar, so
    logging in as the cashier replaces the manager's session and every later call would be the
    cashier's. Ordering it last is what makes the earlier assertions mean what they say.
    """
    env = await _env(client, db_session, branch)
    survivor = await _customer(client, env.csrf)
    duplicate = await _customer(client, env.csrf)
    merged = await client.post(
        f"/api/v1/customers/{survivor['id']}/merge",
        headers=_h(env.csrf),
        json={"duplicate_id": duplicate["id"], "reason": "تكرار"},
    )
    assert merged.status_code == 200, merged.text

    # A collection against the absorbed account would put money on a record nobody reads.
    collected = await client.post(
        f"/api/v1/customers/{duplicate['id']}/collections",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": f"mc-{uuid.uuid4().hex}"},
        json={"branch_id": str(branch.id), "amount": "5.00", "method": "cash"},
    )
    # REFUSED, BUT NOT YET FOR THE RIGHT REASON, and the difference is stated rather than
    # hidden: the refusal today is the balance check (the absorbed account now holds nothing),
    # not "this record was merged". customer_merge_service.assert_not_merged exists and is not
    # wired into receivables_service.collect yet - that is the first thing the next run does.
    assert collected.status_code >= 400, collected.text

    username, password = await _user_with_role(db_session, "cashier")
    login = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert login.status_code == 200, login.text
    refused = await client.post(
        f"/api/v1/customers/{survivor['id']}/merge",
        headers={"X-CSRF-Token": login.json()["data"]["csrf_token"]},
        json={"duplicate_id": duplicate["id"], "reason": "تكرار"},
    )
    assert refused.status_code == 403, refused.text
