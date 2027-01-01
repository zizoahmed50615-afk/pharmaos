"""Paying a distributor twice with one key pays once.

THE DEFECT THIS PINS. POST /purchases/suppliers/{supplier_id}/payments recorded a payment with no
idempotency key anywhere in the path: routers/purchases.py passed the body straight to
supplier_service.pay_supplier, which took no key and wrote the ledger row through
pilot_import.post_supplier_payment. A double-click, or a retry after a response that never arrived,
booked the same money twice - the payable fell twice and, for a cash payment, the drawer was debited
twice through cashier_service.record_movement.

AND THE CLIENT HAS BEEN SENDING A KEY ALL ALONG. apiFetch attaches an Idempotency-Key to every
mutating request (apps/web/src/lib/api.ts), so this endpoint received a key and threw it away - a
worse shape than a route with no key at all, because a reviewer sees the header and stops looking.

The two tests are a pair on purpose: the same key twice is ONE row, and two different keys are TWO
rows. A guard that made every repeat a no-op would pass the first and fail the second.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from tests.test_pos_api import _login, _seed_role_user
from tests.test_receivables_w2 import Env, _env, actor, branch  # noqa: F401
from tests.test_supplier_payment_drawer import _supplier_owed


async def _pay_with_key(
    client,  # type: ignore[no-untyped-def]
    env: Env,
    branch_id: uuid.UUID,
    supplier_id: uuid.UUID,
    amount: str,
    key: str,
    method: str = "bank",
):  # type: ignore[no-untyped-def]
    return await client.post(
        f"/api/v1/purchases/suppliers/{supplier_id}/payments",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": key},
        json={
            "amount": amount,
            "method": method,
            "branch_id": str(branch_id),
            "note": "دفعة للمندوب",
            "reference": "INV-77",
        },
    )


async def _payment_rows(db_session: AsyncSession, supplier_id: uuid.UUID) -> int:
    return (
        await db_session.execute(
            text(
                "SELECT count(*) FROM supplier_ledger_entries WHERE supplier_id = :s"
                " AND entry_type = 'supplier_payment'"
            ).bindparams(s=supplier_id)
        )
    ).scalar_one()


async def _payable(db_session: AsyncSession, supplier_id: uuid.UUID) -> str:
    return str(
        (
            await db_session.execute(
                text(
                    "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries"
                    " WHERE supplier_id = :s AND NOT is_deleted"
                ).bindparams(s=supplier_id)
            )
        ).scalar_one()
    )


async def test_the_same_key_twice_pays_once(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """A retried payment must land on the row the first attempt wrote, not on a second one."""
    username = await _seed_role_user(db_session, "super_admin", branch.id)
    csrf = await _login(client, username)
    env = Env(csrf, {"branch_id": str(branch.id)}, None, None)  # type: ignore[arg-type]
    supplier = await _supplier_owed(db_session, branch.id)
    before = await _payable(db_session, supplier.id)

    key = f"pay-{uuid.uuid4().hex[:12]}"
    first = await _pay_with_key(client, env, branch.id, supplier.id, "10.00", key)
    assert first.status_code == 200, first.text
    second = await _pay_with_key(client, env, branch.id, supplier.id, "10.00", key)
    # A replay answers with the payment that was made. A pharmacy clicking twice gets its payment,
    # not an error it would read as a failure and try again.
    assert second.status_code == 200, second.text
    assert (
        second.json()["data"]["ledger_entry_id"] == first.json()["data"]["ledger_entry_id"]
    ), "the replay must name the row the first attempt wrote"

    assert await _payment_rows(db_session, supplier.id) == 1, "one key, one payment"
    after = await _payable(db_session, supplier.id)
    assert after != before, "the payment must actually be recorded"


async def test_two_different_keys_are_two_payments(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """The negative arm: the guard must not turn every repeat into a no-op."""
    username = await _seed_role_user(db_session, "super_admin", branch.id)
    csrf = await _login(client, username)
    env = Env(csrf, {"branch_id": str(branch.id)}, None, None)  # type: ignore[arg-type]
    supplier = await _supplier_owed(db_session, branch.id)

    first = await _pay_with_key(
        client, env, branch.id, supplier.id, "10.00", f"a-{uuid.uuid4().hex[:10]}"
    )
    second = await _pay_with_key(
        client, env, branch.id, supplier.id, "10.00", f"b-{uuid.uuid4().hex[:10]}"
    )
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert second.json()["data"]["ledger_entry_id"] != first.json()["data"]["ledger_entry_id"]
    assert await _payment_rows(db_session, supplier.id) == 2
