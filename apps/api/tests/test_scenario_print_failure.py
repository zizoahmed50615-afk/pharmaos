"""F8 — what the till does after a failed print.

Printing is a second request after the sale has committed, so a printer that is off
cannot lose the sale. Nothing tested what happens next, and that is where a till goes
wrong: a sale reported as failed invites the cashier to ring it again.

The test walks the whole sequence over HTTP, which is the path the POS screen takes:
sell, print to a dead port, then reprint to a printer that answers.

  - the sale stands: one invoice, its line, its payment, stock moved exactly once;
  - the failure is named: 503 with E-PRN-002, which is the code the POS turns into the
    sentence on the done dialog (apps/web .../pos/page.tsx, printState 'failed');
  - the receipt is still there to reprint: GET /receipt answers with the same number;
  - the retry prints and does NOT issue the sale a second time: still one invoice, one
    payment, one stock movement.
"""

import asyncio
import uuid

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.drawer_support import open_drawer
from tests.scenario_support import (
    login,
    make_med,
    new_branch,
    sell,
    stock,
    thermal_settings,
    user_with_role,
)


async def _books(db_session: AsyncSession, branch_id: uuid.UUID) -> tuple[int, int, str]:
    invoices = (
        await db_session.execute(
            text("SELECT COUNT(*) FROM invoices WHERE branch_id = :b").bindparams(b=branch_id)
        )
    ).scalar_one()
    payments = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM payments p JOIN invoices i ON i.id = p.invoice_id"
                " WHERE i.branch_id = :b"
            ).bindparams(b=branch_id)
        )
    ).scalar_one()
    on_hand = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(quantity), 0) FROM medication_batches"
                " WHERE branch_id = :b AND is_deleted = FALSE"
            ).bindparams(b=branch_id)
        )
    ).scalar_one()
    return invoices, payments, str(on_hand)


async def _dead_port() -> int:
    """A port nothing is listening on: the print attempt is refused by the network."""
    probe = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
    port = probe.sockets[0].getsockname()[1]
    probe.close()
    await probe.wait_closed()
    return port


async def test_a_failed_print_leaves_the_sale_done_and_the_reprint_issues_it_once(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    branch = await new_branch(db_session)
    db_session.add(thermal_settings(branch.id))  # 80mm: the thermal path is available
    ids = await make_med(db_session)
    await stock(db_session, branch.id, ids["med_id"], 30)
    cashier = await user_with_role(db_session, "cashier", branch.id)
    await open_drawer(db_session, cashier, branch.id)
    headers = await login(client, cashier.username)

    sold = await sell(
        client,
        headers,
        branch.id,
        [{"medication_id": ids["med_id"], "packaging_id": ids["strip_id"], "quantity": "1"}],
    )
    assert sold.status_code in (200, 201), sold.text
    invoice_id = sold.json()["data"]["invoice_id"]
    invoice_number = sold.json()["data"]["invoice_number"]
    assert await _books(db_session, branch.id) == (1, 1, "20.000"), "the sale did not book"

    # ---- the printer is off ----
    failed = await client.post(
        f"/api/v1/pos/invoices/{invoice_id}/print",
        headers=headers,
        json={"printer_host": "127.0.0.1", "printer_port": await _dead_port()},
    )
    assert failed.status_code == 503, failed.text
    assert failed.json()["error"]["code"] == "E-PRN-002"

    # The sale stands, untouched, and nothing was booked twice.
    assert await _books(db_session, branch.id) == (
        1,
        1,
        "20.000",
    ), "a failed print changed the sale, its payment or its stock"
    status = (
        await db_session.execute(
            text("SELECT status FROM invoices WHERE id = CAST(:i AS uuid)").bindparams(i=invoice_id)
        )
    ).scalar_one()
    assert status == "completed"

    # The receipt is still there to hand over: the failure is the printer's, not the sale's.
    receipt = await client.get(
        f"/api/v1/pos/invoices/{invoice_id}/receipt",
        params={"branch_id": str(branch.id)},
    )
    assert receipt.status_code == 200, receipt.text
    assert receipt.json()["data"]["invoice_number"] == invoice_number

    # ---- the printer comes back, and the cashier reprints ----
    received = bytearray()
    printed = asyncio.Event()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        received.extend(await reader.read(-1))
        printed.set()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        retried = await client.post(
            f"/api/v1/pos/invoices/{invoice_id}/print",
            headers=headers,
            json={"printer_host": "127.0.0.1", "printer_port": port, "open_drawer": False},
        )
        assert retried.status_code == 200, retried.text
        assert retried.json()["data"]["printed"] is True
        await asyncio.wait_for(printed.wait(), timeout=5)
    finally:
        server.close()
        await server.wait_closed()
    assert received, "the retry printed nothing"

    # THE RETRY IS A REPRINT, NOT A SECOND SALE.
    assert await _books(db_session, branch.id) == (
        1,
        1,
        "20.000",
    ), "the reprint issued the sale again: a second invoice, payment or stock movement"
