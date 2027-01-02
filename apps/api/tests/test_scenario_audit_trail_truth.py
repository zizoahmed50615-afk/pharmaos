"""The audit trail's own correctness: it must not claim what did not happen, and it
must not count one sale twice.

Both are claims the product makes in comments rather than in code:

* `sales_service` says "If the commit fails, the audit entry rolls back with the
  sale" next to `audit_service.record(...)`. That is only true while the call is
  `record` and not `record_independent`, and nothing proved it.
* A double press is one sale (the idempotency key says so). The trail is what a
  reviewer counts at the end of the day, so a replayed sale that leaves a second
  `invoice.created` entry makes the day look like two sales.

Neither is about the hash chain noticing a forgery - `test_audit_hash_chain.py`
holds that half. These are about the trail telling the truth in the first place.
"""

import contextlib
import uuid

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session_factory
from tests.drawer_support import open_drawer_for_username
from tests.test_alerts_m6 import _login, _seed_role_user
from tests.test_pos_api import _make_pos_med, _stock_tablets
from tests.test_sale_idempotency_required import _body, branch, sale_ready  # noqa: F401


@contextlib.asynccontextmanager
async def _client_that_reports_500():
    """A client that turns an unhandled exception into the 500 the device sees.

    httpx's ASGITransport re-raises an app exception by default, which would hide
    the very thing this test asserts: that the request FAILED and left no entry
    claiming it succeeded.
    """
    from pharmaos_api.main import create_app

    app = create_app(license_scheduler=False)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


async def _entries_for_invoice(invoice_id: str) -> list[tuple]:
    async with get_session_factory()() as s:
        rows = (
            await s.execute(
                text(
                    "SELECT action, chain_seq, entity_id, metadata FROM audit_logs "
                    "WHERE entity_id = CAST(:i AS uuid) AND entity_type = 'invoice' "
                    "ORDER BY chain_seq"
                ).bindparams(i=invoice_id)
            )
        ).all()
    return [tuple(r) for r in rows]


async def _entries_for_branch(branch_id: uuid.UUID, action: str = "invoice.created") -> int:
    async with get_session_factory()() as s:
        return (
            await s.execute(
                text(
                    "SELECT count(*) FROM audit_logs "
                    "WHERE action = :a AND branch_id = CAST(:b AS uuid)"
                ).bindparams(a=action, b=str(branch_id))
            )
        ).scalar_one()


async def test_a_failed_sale_leaves_no_entry_claiming_it_happened(
    db_session: AsyncSession,
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_sale_idempotency_required); the import is how pytest gets it, the name here is how the test asks for it
    monkeypatch: pytest.MonkeyPatch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_sale_idempotency_required); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The trail and the state commit together, or neither does.

    The failure is planted after every write in the sale path - the same place
    `test_transaction_boundary.py` plants it - and the assertion is on the TRAIL:
    no entry may say an invoice was created for a sale that answered 500.

    The positive control is in the same test and on purpose: without it, a sale
    path that never audits at all would pass the first half.
    """
    from pharmaos_api.services import receipt_service

    seller = await _seed_role_user(db_session, "cashier", branch.id)
    await open_drawer_for_username(db_session, seller, branch.id)
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 100)

    original = receipt_service.load_payment_lines

    async def boom(*_a: object, **_k: object) -> list[object]:
        raise RuntimeError("planted failure after the sale's writes")

    async with _client_that_reports_500() as client:
        csrf = await _login(client, seller)
        before = await _entries_for_branch(branch.id)

        monkeypatch.setattr(receipt_service, "load_payment_lines", boom)
        failed = await client.post(
            "/api/v1/pos/sale",
            headers={"X-CSRF-Token": csrf, "Idempotency-Key": f"trail-{uuid.uuid4().hex}"},
            json={
                "branch_id": str(branch.id),
                "lines": [
                    {
                        "medication_id": ids["med_id"],
                        "packaging_id": ids["tablet_id"],
                        "quantity": "2",
                    }
                ],
            },
        )
        assert failed.status_code >= 500, failed.text
        assert (
            await _entries_for_branch(branch.id) == before
        ), "a sale that answered 500 left an audit entry claiming an invoice was created"

        # The positive control: the same route, the same fixture, no planted failure.
        monkeypatch.setattr(receipt_service, "load_payment_lines", original)
        succeeded = await client.post(
            "/api/v1/pos/sale",
            headers={"X-CSRF-Token": csrf, "Idempotency-Key": f"trail-{uuid.uuid4().hex}"},
            json={
                "branch_id": str(branch.id),
                "lines": [
                    {
                        "medication_id": ids["med_id"],
                        "packaging_id": ids["tablet_id"],
                        "quantity": "2",
                    }
                ],
            },
        )
        assert succeeded.status_code == 200, succeeded.text

    invoice_id = succeeded.json()["data"]["invoice_id"]
    assert await _entries_for_branch(branch.id) == before + 1
    entries = await _entries_for_invoice(invoice_id)
    assert [row[0] for row in entries] == ["invoice.created"], entries
    assert entries[0][2] == uuid.UUID(invoice_id)
    # The entry names the sale it is about, so a reader does not have to re-derive it.
    assert str(entries[0][3]["invoice_number"]) == str(succeeded.json()["data"]["invoice_number"])


async def test_a_double_press_leaves_one_entry_in_the_trail(
    client: httpx.AsyncClient,
    sale_ready,  # noqa: F811 - parameter shadows the pytest fixture sale_ready (from tests.test_sale_idempotency_required); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """A replayed sale is one sale in the trail, not two.

    The invoice count and the stock are already pinned by C3's tests. This is the
    third surface: the trail is what a reviewer counts, and a replay that writes a
    second `invoice.created` entry makes the day read as two sales - with one
    invoice and one deduction to explain it.
    """
    key = f"trail-replay-{uuid.uuid4().hex}"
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

    entries = await _entries_for_invoice(first.json()["data"]["invoice_id"])
    assert [row[0] for row in entries] == ["invoice.created"], entries
