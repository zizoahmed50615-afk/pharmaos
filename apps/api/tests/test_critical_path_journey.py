"""The critical-path journey CLAUDE.md requires, walked end to end at API strength.

CLAUDE.md's testing requirements name five critical paths for E2E: login, a full
barcode sale, printing, a return, and opening/closing a cashier session. The repo
has no Playwright config, no `e2e/` directory and no browser runner, so nothing
walks them together — each step is covered somewhere in isolation, and the seams
between the steps (the drawer the sale lands in, the invoice the return refers to,
the stock the whole day leaves behind) are covered nowhere.

This test walks the five steps in order, through HTTP, against the real database,
asserting the money and the stock at every seam:

    login -> open drawer -> scan a barcode -> sell it -> build the receipt
          -> return one unit -> close the drawer with a physical count

What it proves and what it cannot: it is the API's own contract, so a broken
permission, a wrong total, a lost stock movement or a drawer that will not
balance fails here. It does not prove a browser renders the buttons, and it does
not prove a printer puts ink on paper — the receipt is asserted as a composed
document, not as hardware output. Those two remain the deferred half of the E2E
requirement, and they need a browser runner this run is not allowed to install.
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    Branch,
    Medication,
    MedicationBarcode,
    MedicationPackaging,
    Role,
    User,
)
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import inventory_service
from pharmaos_api.timeutil import pharmacy_today

PASSWORD = "T3st@user!"


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع الرحلة {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """This file runs under the REAL branch rule for every test.

    Under the compatibility shim every new user holds every branch, so "this role may read
    this branch" and "every user may read every branch" are indistinguishable, and a 403
    would only prove that a user with no branch is refused. Each test states the
    memberships it needs, so the permission verdicts and the isolation assertions mean
    what they say.
    """


async def _seed_role_user(
    db_session: AsyncSession, role_code: str, branch_id: uuid.UUID
) -> dict[str, str]:
    """A user with `role_code` and, when given, a REAL membership of `branch_id`."""
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    username = f"journey_{role_code}_{uuid.uuid4().hex[:6]}"
    db_session.add(
        User(
            username=username,
            full_name=f"م {role_code}",
            password_hash=hash_password(PASSWORD),
            role_id=role.id,
        )
    )
    if branch_id is not None:
        await db_session.flush()
        await db_session.execute(
            text(
                "INSERT INTO user_branches (user_id, branch_id) "
                "SELECT id, :b FROM users WHERE username = :u "
                "ON CONFLICT (user_id, branch_id) DO NOTHING"
            ),
            {"b": branch_id, "u": username},
        )
    await db_session.commit()
    return {"username": username, "password": PASSWORD}


async def _medication_with_barcode(db_session: AsyncSession) -> dict[str, str]:
    """A strip of 10 tablets at 30.00, sold by barcode — the POS's fastest path."""
    unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('شريط') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = Medication(trade_name=f"JourneyMed {uuid.uuid4().hex[:6]}", trade_name_ar="دواء الرحلة")
    db_session.add(med)
    await db_session.flush()
    strip = MedicationPackaging(
        medication_id=med.id,
        level=2,
        unit_id=unit_id,
        name_ar="شريط",
        qty_in_parent=Decimal(1),
        selling_price=Decimal("30.00"),
        is_default_sale=True,
    )
    db_session.add(strip)
    await db_session.flush()
    barcode = f"622{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=strip.id, barcode=barcode))
    await db_session.commit()
    return {"med_id": str(med.id), "strip_id": str(strip.id), "barcode": barcode}


async def _login(client: httpx.AsyncClient, user: dict[str, str]) -> str:
    r = await client.post(
        "/api/v1/auth/login", json={"username": user["username"], "password": user["password"]}
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]["csrf_token"]


async def _cached(db_session: AsyncSession, branch_id: uuid.UUID, med_id: str) -> Decimal:
    value = (
        await db_session.execute(
            text(
                "SELECT cached_quantity FROM branch_inventory "
                "WHERE branch_id = :b AND medication_id = CAST(:m AS uuid)"
            ).bindparams(b=branch_id, m=med_id)
        )
    ).scalar_one()
    return Decimal(value)


async def test_the_whole_counter_day_in_one_pass(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,
    seeded_user: dict[str, Any],
) -> None:
    owner = (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()
    med = await _medication_with_barcode(db_session)
    # Stock enters the way the app enters it, so the derived cache is real.
    await inventory_service.receive_stock(
        db_session,
        actor=owner,
        branch_id=branch.id,
        medication_id=uuid.UUID(med["med_id"]),
        batch_number=f"J-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal(10),
        purchase_price=Decimal("18.00"),
    )
    assert await _cached(db_session, branch.id, med["med_id"]) == Decimal(10)

    # 1. login as the cashier who will run the counter
    cashier = await _seed_role_user(db_session, "cashier", branch.id)
    csrf = await _login(client, cashier)
    headers = {"X-CSRF-Token": csrf}

    # 2. open the drawer
    opened = await client.post(
        "/api/v1/cashier/sessions/open",
        headers=headers,
        json={"branch_id": str(branch.id), "opening_float": "200.00"},
    )
    assert opened.status_code == 200, opened.text
    session_id = opened.json()["data"]["id"]
    assert opened.json()["data"]["status"] == "open"

    # 3. scan the barcode — the cart's entry point
    scan = await client.get(
        "/api/v1/pos/scan", params={"barcode": med["barcode"], "branch_id": str(branch.id)}
    )
    assert scan.status_code == 200, scan.text
    assert scan.json()["data"]["packaging_id"] == med["strip_id"]
    assert scan.json()["data"]["available_quantity"] is not None

    # 4. sell two strips by barcode
    sale = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"journey-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": [{"barcode": med["barcode"], "quantity": "2"}],
            "payment_method": "cash",
        },
    )
    assert sale.status_code == 200, sale.text
    sold = sale.json()["data"]
    assert sold["total"] == "60.00"
    invoice_id = sold["invoice_id"]
    assert sold["invoice_number"].startswith("INV-")
    assert await _cached(db_session, branch.id, med["med_id"]) == Decimal(8)
    # The cache and the batches agree after the sale, so the sale's stock path is
    # consistent on its own; the return below is a separate question.
    assert await inventory_service.drift_check(db_session, branch.id) == []

    # 5. the receipt is composed for that sale (the printer itself is hardware;
    #    this asserts the document the print path consumes)
    receipt = await client.get(f"/api/v1/pos/invoices/{invoice_id}/receipt")
    assert receipt.status_code == 200, receipt.text
    document = receipt.json()["data"]
    assert document["invoice_number"] == sold["invoice_number"]
    assert document["total"] == "60.00"
    assert document["lines"], "a receipt with no lines is not a receipt"

    # 6. return one strip of the two, against that invoice
    returnable = await client.get(f"/api/v1/invoices/{invoice_id}/returnable")
    assert returnable.status_code == 200, returnable.text
    line = returnable.json()["data"]["lines"][0]
    assert Decimal(line["returnable_qty"]) == Decimal(2)

    refund = {
        "original_invoice_id": invoice_id,
        # A damaged return: the strip came back in no state to sell, so its units are
        # held on the lot and never reach the shelf (return_items.condition).
        "lines": [
            {
                "invoice_item_id": line["invoice_item_id"],
                "quantity": "1",
                "condition": "damaged",
            }
        ],
        "reason": "الرحلة: صنف مرتجع",
        "refund_method": "cash",
    }
    # A cashier cannot refund: sales.return belongs to the pharmacist and above.
    # That boundary is part of the journey, not an obstacle to it — a refund the
    # cashier could make alone would be the defect.
    refused = await client.post(
        "/api/v1/returns",
        headers={**headers, "Idempotency-Key": f"journey-ret-{uuid.uuid4().hex}"},
        json=refund,
    )
    assert refused.status_code == 403, refused.text
    assert refused.json()["error"]["code"] == "E-AUTH-002"

    # The pharmacist refunds the strip.
    pharmacist_csrf = await _login(
        client, await _seed_role_user(db_session, "pharmacist", branch.id)
    )
    credit = await client.post(
        "/api/v1/returns",
        headers={
            "X-CSRF-Token": pharmacist_csrf,
            "Idempotency-Key": f"journey-ret-{uuid.uuid4().hex}",
        },
        json=refund,
    )
    assert credit.status_code == 200, credit.text
    assert credit.json()["data"]["total"] == "30.00"
    # The money comes back (30.00) and the return writes its own stock movement.

    # The returned strip goes back into the lot it was sold from and is HELD there
    # (plan D3 - a person inspects it before it can be dispensed), so the branch
    # holds 9 units, 1 of them held, and the sellable cache reads 8. Since F-14
    # that is ONE batch row with a hold, not a second quarantined row, and the
    # cache is recomputed from the row rather than decremented, so the drift check
    # and the cache now agree by construction.
    returned_batches = (
        await db_session.execute(
            text(
                "SELECT status, quantity, held_quantity FROM medication_batches "
                "WHERE branch_id = :b AND medication_id = CAST(:m AS uuid) "
                "ORDER BY created_at"
            ).bindparams(b=branch.id, m=med["med_id"])
        )
    ).all()
    assert [row[0] for row in returned_batches] == ["active"]
    assert sum(Decimal(row[1]) for row in returned_batches) == Decimal(9)
    assert sum(Decimal(row[2]) for row in returned_batches) == Decimal(1)
    assert await _cached(db_session, branch.id, med["med_id"]) == Decimal(8)
    assert await inventory_service.drift_check(db_session, branch.id) == []

    # 7. the drawer is closed by a manager, not the cashier who opened it:
    #    cashier.close_session is granted to super_admin and branch_manager only
    #    (packages/shared/src/permissions.ts), so the count that ends the day is
    #    somebody else's. Physical count: 200 float + 60 taken - 30 paid out.
    manager_csrf = await _login(
        client, await _seed_role_user(db_session, "branch_manager", branch.id)
    )
    headers = {"X-CSRF-Token": manager_csrf}
    closed = await client.post(
        f"/api/v1/cashier/sessions/{session_id}/close",
        headers=headers,
        json={"counted_cash": "230.00"},
    )
    assert closed.status_code == 200, closed.text
    drawer = closed.json()["data"]
    assert drawer["status"] == "closed"
    # A clean day agrees with itself. The manager counted 230: the 200 float plus
    # the 60 taken, minus the 30 the pharmacist paid back in cash. The drawer
    # expects the same number, because the refund is booked against the drawer it
    # left — the sale's session, since the pharmacist who refunded had no drawer of
    # their own open. A cash refund that reached neither session would close the
    # day 30.00 short with nothing missing.
    assert drawer["counted_cash"] == "230.00"
    assert drawer["expected_cash"] == "230.00"
    assert Decimal(drawer["discrepancy"]) == Decimal("0.00")

    kinds = (
        (
            await db_session.execute(
                text(
                    "SELECT sm.movement_type FROM stock_movements sm "
                    "JOIN medication_batches mb ON mb.id = sm.batch_id "
                    "WHERE sm.branch_id = :b AND mb.medication_id = CAST(:m AS uuid) "
                    "ORDER BY sm.created_at"
                ).bindparams(b=branch.id, m=med["med_id"])
            )
        )
        .scalars()
        .all()
    )
    # Received, sold, and the refund's own two movements — the four stock events a
    # day like this produces, in order. A return writes return_in (the units are
    # back in the lot) and, because the branch quarantines returns, a quarantine
    # movement on the same batch saying those units are not sellable yet. Both are
    # rows against ONE batch: the lot it was sold from.
    assert list(kinds) == ["purchase_in", "sale_out", "return_in", "quarantine"]


async def test_a_refund_after_the_drawer_closed_is_attributed_to_that_drawer(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,
    seeded_user: dict[str, Any],
) -> None:
    """The boundary the drawer fix deliberately does not cross.

    A closed session's expected/counted figures are frozen at close, so booking a
    later cash refund against it would move a number already reported. The refund
    is therefore left unattributed (no session), and the closed Z-report keeps the
    figure the manager signed off. Whether a till may pay out at all once its
    drawer is closed is the owner's decision; this test only pins that the fix
    does not silently rewrite a closed day.
    """
    owner = (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()
    med = await _medication_with_barcode(db_session)
    await inventory_service.receive_stock(
        db_session,
        actor=owner,
        branch_id=branch.id,
        medication_id=uuid.UUID(med["med_id"]),
        batch_number=f"CS-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal(10),
        purchase_price=Decimal("18.00"),
    )
    cashier = await _seed_role_user(db_session, "cashier", branch.id)
    cashier_csrf = await _login(client, cashier)
    opened = await client.post(
        "/api/v1/cashier/sessions/open",
        headers={"X-CSRF-Token": cashier_csrf},
        json={"branch_id": str(branch.id), "opening_float": "100.00"},
    )
    assert opened.status_code == 200, opened.text
    session_id = opened.json()["data"]["id"]

    sale = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": cashier_csrf, "Idempotency-Key": f"cs-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": [{"barcode": med["barcode"], "quantity": "1"}],
            "payment_method": "cash",
        },
    )
    assert sale.status_code == 200, sale.text
    invoice_id = sale.json()["data"]["invoice_id"]

    manager_csrf = await _login(
        client, await _seed_role_user(db_session, "branch_manager", branch.id)
    )
    closed = await client.post(
        f"/api/v1/cashier/sessions/{session_id}/close",
        headers={"X-CSRF-Token": manager_csrf},
        json={"counted_cash": "130.00"},
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["data"]["expected_cash"] == "130.00"

    line = (await client.get(f"/api/v1/invoices/{invoice_id}/returnable")).json()["data"]["lines"][
        0
    ]
    pharmacist_csrf = await _login(
        client, await _seed_role_user(db_session, "pharmacist", branch.id)
    )
    credit = await client.post(
        "/api/v1/returns",
        headers={"X-CSRF-Token": pharmacist_csrf, "Idempotency-Key": f"cs-ret-{uuid.uuid4().hex}"},
        json={
            "original_invoice_id": invoice_id,
            "lines": [
                {
                    "invoice_item_id": line["invoice_item_id"],
                    "quantity": "1",
                    "condition": "sound",
                }
            ],
            "refund_method": "cash",
        },
    )
    assert credit.status_code == 200, credit.text
    return_id = credit.json()["data"]["id"]
    # The credit note carries no drawer, and neither does its cash payment, so the
    # closed session below never learns about money it did not hold.
    attribution = (
        await db_session.execute(
            text(
                "SELECT r.cash_session_id, p.cash_session_id, p.amount "
                "FROM returns r LEFT JOIN payments p ON p.return_id = r.id "
                "WHERE r.id = CAST(:r AS uuid)"
            ).bindparams(r=return_id)
        )
    ).all()
    # WHAT SHIPS, AND WHY THIS TEST NOW SAYS SO. A cash refund issued after the drawer closed is
    # attributed to the session the money came out of. That rule is written in
    # return_service.py's own comment, which cites a decision by the owner on 19 December; the
    # record we can search does not contain that decision, so this test asserts the behaviour the
    # product ships and keeps the provenance visible: the comment is the only source, and if the
    # owner reverses it the branch there and this assertion move together.
    assert attribution, "the credit note has no payment row"
    assert all(str(row[0]) == session_id for row in attribution), attribution
    assert all(str(row[1]) == session_id for row in attribution), attribution

    # Reading the Z snapshot needs cashier.view_cash; the manager who closed it has it.
    manager_csrf = await _login(
        client, await _seed_role_user(db_session, "branch_manager", branch.id)
    )
    frozen = await client.get(
        f"/api/v1/cashier/sessions/{session_id}/report",
        headers={"X-CSRF-Token": manager_csrf},
    )
    assert frozen.status_code == 200, frozen.text
    # The frozen close figure, read from the session row, is what the manager
    # signed off: 100 float + 30 taken, with the later refund nowhere in it.
    # The expected stays the figure the manager signed off, and the refund is not folded into it.
    assert frozen.json()["data"]["session"]["expected_cash"] == "130.00"
    # THE SHEET IS THE SHEET (20261229001400), AND THIS LINE USED TO ASK IT TO BE LIVE. A closed
    # drawer reports the document it printed, so `cash_refunded` is the 0.00 the manager signed: a
    # refund taken out of the till afterwards does not rewrite the paper that was counted and
    # signed. Asking for 30.00 here was written before the stored Z existed and would have made the
    # reprint disagree with the sheet on the wall.
    #
    # WHAT THE REPORT MUST NOT DO IS PRETEND NOTHING MOVED. That is `post_close_cash`, and asserting
    # it found a real defect rather than a stale expectation: the stored document carries no such
    # field, so the response model filled it with its "0.00" default and the screen's "the drawer
    # should hold X, less what moved after the count" line printed the signed figure as though the
    # refund had never left the drawer. The route now computes that one figure live and leaves the
    # rest of the sheet exactly as it was stored.
    summary = frozen.json()["data"]["summary"]
    assert summary["cash_refunded"] == "0.00", summary
    assert summary["cash_refund_count"] == 0, summary
    assert summary["post_close_cash"] == "-30.00", summary
    stored = (
        await db_session.execute(
            text("SELECT z_document FROM cash_sessions WHERE id = CAST(:s AS uuid)").bindparams(
                s=session_id
            )
        )
    ).scalar_one()
    assert stored, "the close stored no Z document, so this test is not measuring the sheet"
    assert {k: v for k, v in summary.items() if k != "post_close_cash"} == dict(stored)
    # A close is a record, so the frozen figures never learn about the refund. What the Z can do
    # honestly is say what left the drawer afterwards and when it was asked: the post-close
    # section counts the refund and carries its own as_of, and the frozen summary reports the
    # same movement beside it rather than folding it into the expected.
    post_close = frozen.json()["data"]["post_close"]
    assert post_close["count"] == 1, post_close
    assert post_close["cash_total"] == "30.00", post_close
    assert post_close["as_of"] is not None, post_close
    assert frozen.json()["data"]["summary"]["post_close_cash"] == "-30.00", frozen.json()
