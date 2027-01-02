"""The customer timeline: one read that says what happened, in the shared contract's shape.

Four claims, each its own failure:

* THE RECORDS ARE THE SOURCE. A sale, a collection and the creation of the record all appear,
  newest first, each naming who did it, when, which document it touched and how much money
  moved. The timeline is not a new table written beside the records; it is a read of them, so
  it cannot drift from what the pharmacy actually did.
* THE DIRECTION IS NAMED, NOT LEFT TO THE SIGN. A credit sale and a collection are the same
  magnitude with opposite meanings, and the ledger's sign convention is not the reader's: the
  entry carries `amount_direction` so a screen cannot print a payment as a debt.
* THE WINDOW AND THE FILTERS ARE THE DATABASE'S, NOT THE PAGE'S. `total` counts what the
  filters match, so a screen can say "3 of 47" instead of guessing from the page it got.
* THE HISTORY IS HEALTH DATA. A cashier holds customers.view and not customers.history.view,
  and an erased person's timeline is refused rather than served empty - "we hold nothing" and
  "they asked us to hold nothing" are different facts.
"""

import uuid

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from tests.test_customer_profile import _h, _user_with_role
from tests.test_receivables_w2 import _env, branch  # noqa: F401  (fixtures + POS environment)


async def _customer(client: httpx.AsyncClient, csrf: str) -> dict:
    response = await client.post(
        "/api/v1/customers",
        json={
            "name": f"عميل السجل {uuid.uuid4().hex[:6]}",
            "phone": f"017{uuid.uuid4().int % 10_000_000:08d}",
        },
        headers=_h(csrf),
    )
    assert response.status_code in (200, 201), response.text
    return response.json()["data"]


async def _sale(
    client: httpx.AsyncClient,
    env,
    branch_id: uuid.UUID,
    customer_id: str,
    method: str = "cash",
) -> dict:
    response = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": f"tl-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch_id),
            "lines": [
                {
                    "medication_id": env.ids["med_id"],
                    "packaging_id": env.ids["strip_id"],
                    "quantity": "1",
                }
            ],
            "payments": [{"method": method, "amount": "30.00"}],
            "customer_id": customer_id,
        },
    )
    assert response.status_code in (200, 201), response.text
    return response.json()["data"]


async def test_the_timeline_reads_the_records_that_exist(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    customer = await _customer(client, env.csrf)
    # A CREDIT SALE, because a collection needs a debt to settle: money can be taken against
    # an account, never invented on one.
    limit = await client.put(
        f"/api/v1/customers/{customer['id']}/credit-limit",
        json={"credit_limit": "500.00"},
        headers=_h(env.csrf),
    )
    assert limit.status_code in (200, 204), limit.text
    sale = await _sale(client, env, branch.id, customer["id"], method="credit")

    # Money arriving on account: a collection is its own event, in the other direction.
    collected = await client.post(
        f"/api/v1/customers/{customer['id']}/collections",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": f"col-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "amount": "10.00",
            "method": "cash",
            "note": "دفعة على الحساب",
        },
    )
    assert collected.status_code in (200, 201), collected.text

    response = await client.get(f"/api/v1/customers/{customer['id']}/timeline")
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    entries = body["entries"]
    assert body["entity"] == {"type": "customer", "id": customer["id"]}
    assert body["total"] == len(entries)

    by_action = {}
    for entry in entries:
        by_action.setdefault(entry["action"], []).append(entry)

    sale_events = by_action["invoice.created"]
    assert len(sale_events) == 1
    sale_event = sale_events[0]
    assert sale_event["entity"]["reference"] == sale["invoice_number"]
    assert sale_event["entity"]["type"] == "invoice"
    assert sale_event["family"] == "sales"
    assert sale_event["role"] == "counterparty"
    assert sale_event["actor"] is not None and sale_event["actor"]["username"]
    assert sale_event["amount"] == "30.00"
    assert sale_event["currency_code"] == "EGP"
    assert sale_event["amount_direction"] == "charge"
    assert sale_event["branch"]["id"] == str(branch.id)

    collection_events = by_action["receivable.collected"]
    assert len(collection_events) == 1
    collection = collection_events[0]
    assert collection["amount"] == "-10.00"
    assert collection["amount_direction"] == "relief", "a payment must not read as a debt"
    assert collection["reason"] == "دفعة على الحساب"
    assert collection["entity"]["type"] == "customer_ledger_entry"

    # The record's own creation is on the trail, from the audit ledger, because it has no
    # document of its own.
    assert "customer.created" in by_action

    # Newest first, and the sale happened before the collection.
    stamps = [entry["at"] for entry in entries]
    assert stamps == sorted(stamps, reverse=True)
    assert entries.index(collection) < entries.index(sale_event)


async def test_the_window_and_the_action_filter_belong_to_the_database(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    customer = await _customer(client, env.csrf)
    await _sale(client, env, branch.id, customer["id"])

    only_sales = await client.get(
        f"/api/v1/customers/{customer['id']}/timeline",
        params={"actions": ["invoice.created"]},
    )
    assert only_sales.status_code == 200, only_sales.text
    body = only_sales.json()["data"]
    assert body["total"] == 1
    assert [e["action"] for e in body["entries"]] == ["invoice.created"]

    # A window that ends before anything happened returns nothing and says so with total 0,
    # rather than an empty page that a client cannot tell from a failed read.
    past = await client.get(
        f"/api/v1/customers/{customer['id']}/timeline", params={"until": "2020-01-01"}
    )
    assert past.status_code == 200, past.text
    assert past.json()["data"]["total"] == 0
    assert past.json()["data"]["entries"] == []


async def test_a_cashier_cannot_read_the_timeline(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    customer = await _customer(client, env.csrf)
    username, password = await _user_with_role(db_session, "cashier")
    login = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert login.status_code == 200, login.text
    response = await client.get(
        f"/api/v1/customers/{customer['id']}/timeline",
        headers={"X-CSRF-Token": login.json()["data"]["csrf_token"]},
    )
    assert response.status_code == 403, response.text


async def test_an_erased_person_has_no_timeline(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Refused, not emptied: the erasure promise is that the history stops being readable."""
    env = await _env(client, db_session, branch)
    customer = await _customer(client, env.csrf)
    await _sale(client, env, branch.id, customer["id"])
    erased = await client.post(
        f"/api/v1/subjects/{customer['subject_id']}/erasure",
        json={"channel": "in_person"},
        headers=_h(env.csrf),
    )
    assert erased.status_code == 200, erased.text
    response = await client.get(f"/api/v1/customers/{customer['id']}/timeline")
    assert response.status_code == 409, response.text
