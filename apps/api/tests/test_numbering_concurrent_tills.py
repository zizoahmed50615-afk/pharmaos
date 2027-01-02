"""Two tills, one database: the counter is what makes numbering safe, measured.

The allocation is a single INSERT ... ON CONFLICT DO UPDATE ... RETURNING whose
row lock is held until the transaction ends, so concurrent sales on one branch and
day should serialise and take distinct numbers. "By construction" is not evidence,
so this fires eight sales at once through the API and reads what the database got.
"""

import asyncio
import uuid

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.drawer_support import open_drawer_for_username
from tests.test_alerts_m6 import _login, _seed_role_user
from tests.test_pos_api import _make_pos_med, _stock_tablets, branch, cashier  # noqa: F401

_CONCURRENT_SALES = 8


async def test_concurrent_sales_take_distinct_numbers(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
    cashier,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture cashier (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    seller = await _seed_role_user(db_session, "cashier", branch.id)
    csrf = await _login(client, seller)
    await open_drawer_for_username(db_session, seller, branch.id)
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 100)
    body = {
        "branch_id": str(branch.id),
        "lines": [
            {"medication_id": ids["med_id"], "packaging_id": ids["tablet_id"], "quantity": "1"}
        ],
    }

    responses = await asyncio.gather(
        *(
            client.post(
                "/api/v1/pos/sale",
                headers={
                    "X-CSRF-Token": csrf,
                    # A distinct key per sale: this measures the NUMBERING under
                    # concurrency, not the replay path.
                    "Idempotency-Key": f"till-{uuid.uuid4().hex}",
                },
                json=body,
            )
            for _ in range(_CONCURRENT_SALES)
        )
    )
    codes = [r.status_code for r in responses]
    assert codes == [200] * _CONCURRENT_SALES, [r.text for r in responses if r.status_code != 200]

    numbers = [r.json()["data"]["invoice_number"] for r in responses]
    assert len(set(numbers)) == _CONCURRENT_SALES, f"duplicate numbers: {sorted(numbers)}"
    # The sequence is contiguous for this fresh branch: no gap, no repeat.
    suffixes = sorted(int(n.rsplit("-", 1)[1]) for n in numbers)
    assert suffixes == list(range(1, _CONCURRENT_SALES + 1)), suffixes

    rows = (
        await db_session.execute(
            text(
                "SELECT count(*), count(DISTINCT invoice_number) FROM invoices "
                "WHERE branch_id = :b"
            ),
            {"b": branch.id},
        )
    ).one()
    assert (rows[0], rows[1]) == (_CONCURRENT_SALES, _CONCURRENT_SALES)

    counter = (
        await db_session.execute(
            text(
                "SELECT last_value FROM document_number_counters "
                "WHERE branch_id = :b AND doc_type = 'invoice'"
            ),
            {"b": branch.id},
        )
    ).scalar_one()
    assert int(counter) == _CONCURRENT_SALES
