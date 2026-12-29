"""A sale must carry an Idempotency-Key (E-IDM-001).

A sale posts money and stock. Without a key, a retry after a timeout creates a
second invoice and deducts the stock twice, and nothing on the server can tell
the retry from a genuine second sale. The key is what makes the retry land on
the invoice it already created, so a sale without one is refused.

What these tests pin:
  * no key, or a blank one, is refused with its own code and no side effect;
  * a valid key still replays (same invoice back, one deduction);
  * a key that is too short keeps its existing 422 refusal;
  * two concurrent requests with the same key produce one invoice, not two.
"""

import asyncio
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import func, select, text

from pharmaos_api.db import get_session_factory
from pharmaos_api.models import Branch, Invoice
from tests.drawer_support import open_drawer
from tests.test_ddi_flow import _login, _seed_user
from tests.test_pos_api import _make_pos_med, _stock_tablets


@pytest.fixture
async def branch(db_session) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def sale_ready(client: httpx.AsyncClient, db_session, branch):
    """A pharmacist, a stocked medicine, and a CSRF token."""
    user, password = await _seed_user(db_session, "pharmacist", branch.id)
    csrf = await _login(client, user.username, password)
    # A sale belongs to an open drawer (17 Dec): the seller opens it before selling.
    await open_drawer(db_session, user, branch.id)
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 5)
    return {"csrf": csrf, "ids": ids, "branch_id": branch.id}


def _body(branch_id, ids, qty="1") -> dict[str, object]:
    return {
        "branch_id": str(branch_id),
        "lines": [{"barcode": ids["barcode"], "packaging_id": ids["tablet_id"], "quantity": qty}],
        "payment_method": "cash",
        "tendered": "1000",
    }


async def _stock(med_id: str) -> Decimal:
    async with get_session_factory()() as s:
        total = (
            await s.execute(
                text(
                    "SELECT COALESCE(SUM(quantity), 0) FROM medication_batches "
                    "WHERE medication_id = CAST(:m AS uuid)"
                ).bindparams(m=med_id)
            )
        ).scalar_one()
    return Decimal(total)


async def _invoices(key: str) -> int:
    async with get_session_factory()() as s:
        return (
            await s.execute(select(func.count(Invoice.id)).where(Invoice.idempotency_key == key))
        ).scalar_one()


async def test_a_sale_without_a_key_is_refused(client: httpx.AsyncClient, sale_ready) -> None:
    before = await _stock(sale_ready["ids"]["med_id"])
    r = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": sale_ready["csrf"]},
        json=_body(sale_ready["branch_id"], sale_ready["ids"]),
    )

    assert r.status_code == 400, r.text
    assert r.json()["error"]["code"] == "E-IDM-001"
    assert "Idempotency-Key" in r.json()["error"]["message"]
    # Nothing was written and no stock moved.
    assert await _stock(sale_ready["ids"]["med_id"]) == before


async def test_a_blank_key_is_refused_like_a_missing_one(
    client: httpx.AsyncClient, sale_ready
) -> None:
    r = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": sale_ready["csrf"], "Idempotency-Key": "   "},
        json=_body(sale_ready["branch_id"], sale_ready["ids"]),
    )
    assert r.status_code == 400, r.text
    assert r.json()["error"]["code"] == "E-IDM-001"


async def test_a_key_that_is_too_short_keeps_its_validation_error(
    client: httpx.AsyncClient, sale_ready
) -> None:
    r = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": sale_ready["csrf"], "Idempotency-Key": "short"},
        json=_body(sale_ready["branch_id"], sale_ready["ids"]),
    )
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "E-VAL-001"


async def test_the_same_key_replays_the_same_invoice(client: httpx.AsyncClient, sale_ready) -> None:
    key = f"replay-{uuid.uuid4().hex}"
    before = await _stock(sale_ready["ids"]["med_id"])
    first = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": sale_ready["csrf"], "Idempotency-Key": key},
        json=_body(sale_ready["branch_id"], sale_ready["ids"]),
    )
    second = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": sale_ready["csrf"], "Idempotency-Key": key},
        json=_body(sale_ready["branch_id"], sale_ready["ids"]),
    )

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json()["data"]["invoice_id"] == second.json()["data"]["invoice_id"]
    assert await _invoices(key) == 1
    assert await _stock(sale_ready["ids"]["med_id"]) == before - 1


async def test_a_concurrent_duplicate_produces_one_row(
    client: httpx.AsyncClient, sale_ready
) -> None:
    """The double click, and the retry that arrives while the first is still open."""
    key = f"double-{uuid.uuid4().hex}"
    before = await _stock(sale_ready["ids"]["med_id"])
    results = await asyncio.gather(
        *[
            client.post(
                "/api/v1/pos/sale",
                headers={"X-CSRF-Token": sale_ready["csrf"], "Idempotency-Key": key},
                json=_body(sale_ready["branch_id"], sale_ready["ids"]),
            )
            for _ in range(3)
        ]
    )

    assert [r.status_code for r in results] == [200, 200, 200], [r.text for r in results]
    assert len({r.json()["data"]["invoice_id"] for r in results}) == 1
    assert await _invoices(key) == 1
    assert await _stock(sale_ready["ids"]["med_id"]) == before - 1


async def test_a_reused_key_with_a_different_basket_is_a_conflict(
    client: httpx.AsyncClient, sale_ready
) -> None:
    """Replay is only safe when the retry is the same sale."""
    key = f"conflict-{uuid.uuid4().hex}"
    first = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": sale_ready["csrf"], "Idempotency-Key": key},
        json=_body(sale_ready["branch_id"], sale_ready["ids"], qty="1"),
    )
    assert first.status_code == 200, first.text
    second = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": sale_ready["csrf"], "Idempotency-Key": key},
        json=_body(sale_ready["branch_id"], sale_ready["ids"], qty="2"),
    )
    assert second.status_code == 409, second.text
    assert second.json()["error"]["code"] == "E-SYN-001"
    assert await _invoices(key) == 1


async def test_the_same_key_twice_is_one_invoice_and_a_new_key_is_a_second(
    client: httpx.AsyncClient, sale_ready
) -> None:
    """C3, the owner's case: the double press, then a genuinely new sale.

    The existing test fires three requests with ONE key and proves one invoice. That passes
    just as well if the server deduplicated every sale, so this proves the other side: the
    same basket under a DIFFERENT key is a second sale, with a second invoice and a second
    stock movement. If that second key produced one invoice, that would be a defect to pin,
    not a test to weaken."""
    ids = sale_ready["ids"]
    branch_id = sale_ready["branch_id"]
    csrf = sale_ready["csrf"]
    before = await _stock(ids["med_id"])

    key = f"press-{uuid.uuid4().hex}"
    first = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": key},
        json=_body(branch_id, ids),
    )
    second = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": key},
        json=_body(branch_id, ids),
    )
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json()["data"]["invoice_id"] == second.json()["data"]["invoice_id"]
    assert await _invoices(key) == 1
    assert await _stock(ids["med_id"]) == before - 1

    other_key = f"press-{uuid.uuid4().hex}"
    third = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": other_key},
        json=_body(branch_id, ids),
    )
    assert third.status_code == 200, third.text
    assert third.json()["data"]["invoice_id"] != first.json()["data"]["invoice_id"], (
        "a different idempotency key returned the FIRST invoice, so the key is not what"
        " separates a retry from a new sale"
    )
    assert await _invoices(other_key) == 1
    assert await _stock(ids["med_id"]) == before - 2
