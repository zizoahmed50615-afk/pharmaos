"""OPS-01: a three-item sale by search and by barcode through payment to a receipt.

The roadmap's acceptance line (docs/ERP-MASTER-ROADMAP-v3-ar.md, V3-5 phase 1) asks for four
things, and this file is those four and nothing else:

    كل صنف يضاف مرة واحدة        each item is added once
    الإجمالي مطابق               the total matches
    لا خصم مخزون قبل اعتماد البيع stock is not deducted before the sale is committed
    لا بيع فوق المتاح             no sale above available stock

Why a new file rather than one more case in test_pos_api.py: that file proves each endpoint on
its own, and the counter does not use one endpoint. This walks the three lines the cashier
actually builds - two from the scanner, one from the name search - into a single invoice, then
checks the stock and the receipt that come out of it. The refusal cases are here for the same
reason: "not deducted before commit" is only observable on a sale that is refused.

What it does NOT prove: the printer (the receipt is asserted as a composed document), the
browser, and the drawer's arithmetic beyond the invoice landing on it - OPS-02 and the cashier
file own those.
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
    b = Branch(name=f"فرع OPS-01 {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """The real branch rule, so a permission verdict here means what it says."""


async def _seed_role_user(
    db_session: AsyncSession, role_code: str, branch_id: uuid.UUID
) -> dict[str, str]:
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    username = f"ops01_{role_code}_{uuid.uuid4().hex[:6]}"
    db_session.add(
        User(
            username=username,
            full_name=f"م {role_code}",
            password_hash=hash_password(PASSWORD),
            role_id=role.id,
        )
    )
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


async def _item(
    db_session: AsyncSession,
    *,
    name_ar: str,
    selling_price: str,
    with_barcode: bool,
) -> dict[str, Any]:
    """One sellable strip. `with_barcode` decides which entry point can reach it."""
    unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('شريط') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = Medication(trade_name=f"OPS01 {uuid.uuid4().hex[:6]}", trade_name_ar=name_ar)
    db_session.add(med)
    await db_session.flush()
    strip = MedicationPackaging(
        medication_id=med.id,
        level=2,
        unit_id=unit_id,
        name_ar="شريط",
        qty_in_parent=Decimal(1),
        selling_price=Decimal(selling_price),
        is_default_sale=True,
    )
    db_session.add(strip)
    await db_session.flush()
    barcode = None
    if with_barcode:
        barcode = f"622{uuid.uuid4().int % 10**10:010d}"
        db_session.add(
            MedicationBarcode(medication_id=med.id, packaging_id=strip.id, barcode=barcode)
        )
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


async def test_a_three_item_sale_by_search_and_barcode(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,
    seeded_user: dict[str, Any],
) -> None:
    owner = (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()

    tag = uuid.uuid4().hex[:8]
    a = await _item(db_session, name_ar=f"صنف أ {tag}", selling_price="30.00", with_barcode=True)
    b = await _item(db_session, name_ar=f"صنف ب {tag}", selling_price="12.50", with_barcode=True)
    c = await _item(db_session, name_ar=f"صنف ج {tag}", selling_price="7.25", with_barcode=False)

    # Stock enters the way the product enters it, so the derived cache is real.
    for item, qty, cost in ((a, 10, "18.00"), (b, 5, "8.00"), (c, 4, "4.00")):
        await inventory_service.receive_stock(
            db_session,
            actor=owner,
            branch_id=branch.id,
            medication_id=uuid.UUID(item["med_id"]),
            batch_number=f"O1-{uuid.uuid4().hex[:6]}",
            expiry_date=pharmacy_today() + dt.timedelta(days=365),
            quantity=Decimal(qty),
            purchase_price=Decimal(cost),
        )
    for item, qty in ((a, 10), (b, 5), (c, 4)):
        assert await _cached(db_session, branch.id, item["med_id"]) == Decimal(
            qty
        ), f"stock did not land before the sale: {item['med_id']} expected {qty}"

    cashier = await _seed_role_user(db_session, "cashier", branch.id)
    csrf = await _login(client, cashier)
    headers = {"X-CSRF-Token": csrf}

    opened = await client.post(
        "/api/v1/cashier/sessions/open",
        headers=headers,
        json={"branch_id": str(branch.id), "opening_float": "100.00"},
    )
    assert opened.status_code == 200, opened.text

    # Entry point 1: the scanner, twice.
    for item in (a, b):
        scan = await client.get(
            "/api/v1/pos/scan", params={"barcode": item["barcode"], "branch_id": str(branch.id)}
        )
        assert scan.status_code == 200, scan.text
        assert (
            scan.json()["data"]["packaging_id"] == item["strip_id"]
        ), f"the scanner resolved the wrong pack for {item['barcode']}"
        assert Decimal(scan.json()["data"]["available_quantity"]) > 0

    # Entry point 2: the name search, for the item that has no barcode on file.
    found = await client.get(
        "/api/v1/pos/search", params={"branch_id": str(branch.id), "search": f"صنف ج {tag}"}
    )
    assert found.status_code == 200, found.text
    rows = [r for r in found.json()["data"] if r["medication_id"] == c["med_id"]]
    assert len(rows) == 1, f"the search returned {len(rows)} rows for one item: {found.text}"
    assert rows[0]["price"] == "7.25", f"the search row priced the pack at {rows[0]['price']}"

    sale = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"ops01-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": [
                {"barcode": a["barcode"], "quantity": "1"},
                {"barcode": b["barcode"], "quantity": "2"},
                {"medication_id": c["med_id"], "packaging_id": c["strip_id"], "quantity": "1"},
            ],
            "payment_method": "cash",
        },
    )
    assert sale.status_code == 200, sale.text
    sold = sale.json()["data"]

    # Each item added once, and the total is the three lines added up by hand:
    # 30.00 + (2 x 12.50) + 7.25 = 62.25
    assert Decimal(sold["total"]) == Decimal("62.25"), f"the sale totalled {sold['total']}"
    invoice_id = sold["invoice_id"]
    assert sold["invoice_number"].startswith("INV-")

    for item, qty in ((a, 9), (b, 3), (c, 3)):
        assert await _cached(db_session, branch.id, item["med_id"]) == Decimal(
            qty
        ), f"stock after the sale is wrong for {item['med_id']}: expected {qty}"
    assert (
        await inventory_service.drift_check(db_session, branch.id) == []
    ), "the batch rows and the cached quantity disagree after the sale"

    receipt = await client.get(f"/api/v1/pos/invoices/{invoice_id}/receipt")
    assert receipt.status_code == 200, receipt.text
    document = receipt.json()["data"]
    assert document["invoice_number"] == sold["invoice_number"]
    assert Decimal(document["total"]) == Decimal("62.25")
    assert (
        len(document["lines"]) == 3
    ), f"a three-item sale produced {len(document['lines'])} receipt lines"

    # NO SALE ABOVE AVAILABLE, and the stock proves nothing was deducted on the way to the
    # refusal: four strips on the shelf, five asked for, without the cashier's explicit
    # oversell acknowledgement.
    before = await _cached(db_session, branch.id, c["med_id"])
    refused = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"ops01-over-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": [
                {"medication_id": c["med_id"], "packaging_id": c["strip_id"], "quantity": "5"}
            ],
            "payment_method": "cash",
        },
    )
    assert (
        refused.status_code >= 400
    ), f"a sale of 5 strips against 4 on the shelf was accepted: {refused.text}"
    assert (
        await _cached(db_session, branch.id, c["med_id"]) == before
    ), "the refused sale deducted stock"
    assert await inventory_service.drift_check(db_session, branch.id) == []
