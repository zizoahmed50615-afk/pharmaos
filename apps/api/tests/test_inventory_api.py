"""Inventory REST API (P1-M7): receive / adjust / quarantine endpoints with the
permission tiers and CSRF, stock-on-hand + batch reads, GS1-prefilled receiving,
minimal suppliers, and the cache-integrity (drift / rebuild) endpoints.

These exercise the HTTP layer on top of the already-tested inventory_service
core (see test_inventory.py), so they focus on wiring: permissions, envelopes,
validation mapping, and that the derived cache is observable through the API.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    Branch,
    Medication,
    MedicationPackaging,
    MedicationPriceHistory,
    Role,
    User,
)
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.timeutil import pharmacy_today

FUTURE = (pharmacy_today() + dt.timedelta(days=365)).isoformat()


async def _seed_user(db_session: AsyncSession, role_code: str, branch_id: uuid.UUID) -> str:
    """A user with `role_code` and, when given, a REAL membership of `branch_id`."""
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    username = f"{role_code}_{uuid.uuid4().hex[:8]}"
    db_session.add(
        User(
            username=username,
            full_name=f"م {role_code}",
            password_hash=hash_password("T3st@user!"),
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
    return username


async def _login(client: httpx.AsyncClient, username: str) -> str:
    r = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "T3st@user!"}
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]["csrf_token"]


@pytest.fixture
async def admin(client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch):
    csrf = await _login(client, await _seed_user(db_session, "super_admin", branch.id))
    return client, csrf


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """This file runs under the REAL branch rule for every test.

    Under the compatibility shim every new user holds every branch, so a 403 only ever proved
    that a user with no branch is refused. Each test states the memberships it needs, so the
    permission verdicts and the isolation assertions mean what they say.
    """


async def _make_med(
    db_session: AsyncSession,
    *,
    gtin: str | None = None,
    trade_name_ar: str = "دواء اختبار",
    scientific_name: str | None = None,
) -> str:
    med = Medication(
        trade_name=f"InvApi {uuid.uuid4().hex[:6]}",
        trade_name_ar=trade_name_ar,
        scientific_name=scientific_name,
        gtin=gtin,
    )
    db_session.add(med)
    await db_session.commit()
    return str(med.id)


async def _receive(client, csrf, *, branch_id, medication_id, qty="100", expiry=FUTURE, **extra):
    body = {
        "branch_id": branch_id,
        "medication_id": medication_id,
        "batch_number": f"B-{uuid.uuid4().hex[:6]}",
        "expiry_date": expiry,
        "quantity": qty,
        "purchase_price": "2.50",
        **extra,
    }
    return await client.post("/api/v1/inventory/receive", headers={"X-CSRF-Token": csrf}, json=body)


# ------------------------------ receive + reads ------------------------------


async def test_receive_shows_in_stock_and_batches(admin, branch, db_session: AsyncSession):
    client, csrf = admin
    med_id = await _make_med(db_session)
    r = await _receive(client, csrf, branch_id=str(branch.id), medication_id=med_id, qty="120")
    assert r.status_code == 200, r.text
    batch = r.json()["data"]
    assert batch["quantity"] == "120.000" or batch["quantity"] == "120"
    assert batch["status"] == "active"

    # the branch is discoverable through the inventory-scoped branch list
    branches = await client.get("/api/v1/inventory/branches")
    assert branches.status_code == 200
    assert any(b["id"] == str(branch.id) for b in branches.json()["data"])

    # stock-on-hand reflects the derived cache
    inv = await client.get("/api/v1/inventory", params={"branch_id": str(branch.id)})
    assert inv.status_code == 200, inv.text
    rows = inv.json()["data"]
    mine = next(x for x in rows if x["medication_id"] == med_id)
    assert mine["cached_quantity"] in ("120.000", "120")

    # batches list (FEFO) shows the received batch with the medication name
    bl = await client.get(
        "/api/v1/inventory/batches",
        params={"branch_id": str(branch.id), "medication_id": med_id},
    )
    assert bl.status_code == 200
    data = bl.json()["data"]
    assert len(data) == 1 and data[0]["batch_number"] == batch["batch_number"]
    assert data[0]["trade_name_ar"] == "دواء اختبار"


async def test_inventory_search_matches_scientific_name_for_pos(
    admin, branch, db_session: AsyncSession
):
    client, csrf = admin
    med_id = await _make_med(
        db_session,
        trade_name_ar="أوجمنتين",
        scientific_name="Amoxicillin",
    )
    received = await _receive(client, csrf, branch_id=str(branch.id), medication_id=med_id)
    assert received.status_code == 200, received.text

    response = await client.get(
        "/api/v1/inventory",
        params={"branch_id": str(branch.id), "search": "Amoxicillin"},
    )
    assert response.status_code == 200, response.text
    assert any(row["medication_id"] == med_id for row in response.json()["data"])


async def test_receive_rejects_expired_via_api(admin, branch, db_session: AsyncSession):
    client, csrf = admin
    med_id = await _make_med(db_session)
    yesterday = (pharmacy_today() - dt.timedelta(days=1)).isoformat()
    r = await _receive(
        client, csrf, branch_id=str(branch.id), medication_id=med_id, expiry=yesterday
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "E-STK-002"


async def _unit_id(db_session: AsyncSession) -> str:
    uid = (
        await db_session.execute(text("SELECT id FROM units WHERE NOT is_deleted LIMIT 1"))
    ).scalar_one_or_none()
    if uid is None:
        uid = (
            await db_session.execute(
                text("INSERT INTO units (name_ar) VALUES (:n) RETURNING id").bindparams(
                    n=f"وحدة {uuid.uuid4().hex[:6]}"
                )
            )
        ).scalar_one()
        await db_session.commit()
    return str(uid)


async def _make_chain_med(db_session: AsyncSession) -> tuple[str, str, str]:
    """علبة(1) → شريط(2، 3/علبة) → قرص(3، 10/شريط) — factor(علبة) = 30 قرصاً;
    returns (medication_id, box_packaging_id, other_med_packaging_id)."""
    unit_id = await _unit_id(db_session)
    med = Medication(trade_name=f"CHAIN {uuid.uuid4().hex[:6]}", trade_name_ar="دواء متسلسل")
    db_session.add(med)
    other = Medication(trade_name=f"OTHER {uuid.uuid4().hex[:6]}", trade_name_ar="دواء آخر")
    db_session.add(other)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        selling_price=Decimal("130.00"),
        is_default_sale=True,
    )
    strip = MedicationPackaging(
        medication_id=med.id,
        level=2,
        unit_id=unit_id,
        name_ar="شريط",
        qty_in_parent=Decimal("3"),
        selling_price=Decimal("45.00"),
    )
    tablet = MedicationPackaging(
        medication_id=med.id,
        level=3,
        unit_id=unit_id,
        name_ar="قرص",
        qty_in_parent=Decimal("10"),
        selling_price=Decimal("5.00"),
    )
    other_pkg = MedicationPackaging(
        medication_id=other.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة أخرى",
        selling_price=Decimal("10.00"),
    )
    db_session.add_all([box, strip, tablet, other_pkg])
    await db_session.commit()
    return str(med.id), str(box.id), str(other_pkg.id)


async def test_receive_with_packaging_level_converts_to_smallest(
    admin, branch, db_session: AsyncSession
):
    """2 علب @ 120/علبة → دفعة 60 قرصاً بسعر 4.00/قرص (نفس قاعدة استلام
    أوامر الشراء)."""
    client, csrf = admin
    med_id, box_pkg, _ = await _make_chain_med(db_session)
    r = await _receive(
        client,
        csrf,
        branch_id=str(branch.id),
        medication_id=med_id,
        qty="2",
        packaging_id=box_pkg,
        purchase_price="120",
    )
    assert r.status_code == 200, r.text
    batch = r.json()["data"]
    assert Decimal(batch["quantity"]) == Decimal("60")
    assert Decimal(batch["purchase_price"]) == Decimal("4.00")
    inv = await client.get("/api/v1/inventory", params={"branch_id": str(branch.id)})
    mine = next(x for x in inv.json()["data"] if x["medication_id"] == med_id)
    assert Decimal(mine["cached_quantity"]) == Decimal("60")


async def test_receive_rejects_packaging_from_other_medication(
    admin, branch, db_session: AsyncSession
):
    client, csrf = admin
    med_id, _, other_pkg = await _make_chain_med(db_session)
    r = await _receive(
        client,
        csrf,
        branch_id=str(branch.id),
        medication_id=med_id,
        qty="2",
        packaging_id=other_pkg,
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "E-VAL-001"


async def test_receive_requires_purchase_permission(client, branch, db_session: AsyncSession):
    """data_entry has inventory.add but NOT inventory.purchase."""
    csrf = await _login(client, await _seed_user(db_session, "data_entry", branch.id))
    med_id = await _make_med(db_session)
    r = await _receive(client, csrf, branch_id=str(branch.id), medication_id=med_id)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "E-AUTH-002"


async def test_receive_needs_csrf(admin, branch, db_session: AsyncSession):
    client, _csrf = admin
    med_id = await _make_med(db_session)
    body = {
        "branch_id": str(branch.id),
        "medication_id": med_id,
        "batch_number": "NOCSRF",
        "expiry_date": FUTURE,
        "quantity": "5",
        "purchase_price": "1.00",
    }
    r = await client.post("/api/v1/inventory/receive", json=body)  # no X-CSRF-Token
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "E-AUTH-004"


# ------------------------------ adjust + status ------------------------------


async def test_adjust_reason_required_and_overdraw(admin, branch, db_session: AsyncSession):
    client, csrf = admin
    med_id = await _make_med(db_session)
    batch = (
        await _receive(client, csrf, branch_id=str(branch.id), medication_id=med_id, qty="50")
    ).json()["data"]
    bid = batch["id"]

    # empty reason -> validation error (body constraint)
    blank = await client.post(
        f"/api/v1/inventory/batches/{bid}/adjust",
        headers={"X-CSRF-Token": csrf},
        json={"quantity_delta": "-5", "reason": ""},
    )
    assert blank.status_code == 422

    ok = await client.post(
        f"/api/v1/inventory/batches/{bid}/adjust",
        headers={"X-CSRF-Token": csrf},
        json={"quantity_delta": "-5", "reason": "تالف"},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["data"]["quantity"] == "45.000"

    over = await client.post(
        f"/api/v1/inventory/batches/{bid}/adjust",
        headers={"X-CSRF-Token": csrf},
        json={"quantity_delta": "-999", "reason": "خطأ"},
    )
    assert over.status_code == 409
    assert over.json()["error"]["code"] == "E-STK-001"


async def test_quarantine_removes_from_stock_and_drift_ok(admin, branch, db_session: AsyncSession):
    client, csrf = admin
    med_id = await _make_med(db_session)
    batch = (
        await _receive(client, csrf, branch_id=str(branch.id), medication_id=med_id, qty="30")
    ).json()["data"]

    q = await client.post(
        f"/api/v1/inventory/batches/{batch['id']}/status",
        headers={"X-CSRF-Token": csrf},
        json={"status": "quarantined", "reason": "اشتباه تلف"},
    )
    assert q.status_code == 200, q.text
    assert q.json()["data"]["status"] == "quarantined"

    inv = await client.get(
        "/api/v1/inventory", params={"branch_id": str(branch.id), "search": "اختبار"}
    )
    mine = [x for x in inv.json()["data"] if x["medication_id"] == med_id]
    assert mine and mine[0]["cached_quantity"] in ("0.000", "0")

    drift = await client.get("/api/v1/inventory/drift", params={"branch_id": str(branch.id)})
    assert drift.status_code == 200
    assert drift.json()["data"]["ok"] is True


async def test_search_finds_the_arabic_name_typed_without_the_hamza(
    admin, branch, db_session: AsyncSession
):
    """The list search answers the spelling a pharmacist types, through the endpoint.

    The row is stored as «مؤمن 500 مجم». Before the shared pair, searching «مومن» matched nothing:
    the FTS arm carried a token the stored vector did not have and the trigram arm returned false.
    """
    client, csrf = admin
    med_id = await _make_med(db_session, trade_name_ar="مؤمن 500 مجم")
    received = await _receive(
        client, csrf, branch_id=str(branch.id), medication_id=med_id, qty="10"
    )
    assert received.status_code == 200, received.text

    async def rows(term: str) -> list[dict]:
        rep = await client.get(
            "/api/v1/inventory", params={"branch_id": str(branch.id), "search": term}
        )
        assert rep.status_code == 200, rep.text
        return [x for x in rep.json()["data"] if x["medication_id"] == med_id]

    assert await rows("مؤمن"), "the stored spelling must still match"
    assert await rows("مومن"), "hamza dropped - the spelling most people type"
    assert await rows("مومن 500"), "spaces optional, with the strength"
    assert not await rows("مؤنان"), "a different name must not ride the character-gram arm"


async def test_adjust_requires_adjust_permission(client, branch, db_session: AsyncSession):
    """cashier lacks inventory.adjust; the guard fires before any state change."""
    admin_name = await _seed_user(db_session, "super_admin", branch.id)
    admin_csrf = await _login(client, admin_name)
    med_id = await _make_med(db_session)
    batch = (
        await _receive(client, admin_csrf, branch_id=str(branch.id), medication_id=med_id)
    ).json()["data"]

    # switch identity to a cashier
    cashier_csrf = await _login(client, await _seed_user(db_session, "cashier", branch.id))
    r = await client.post(
        f"/api/v1/inventory/batches/{batch['id']}/adjust",
        headers={"X-CSRF-Token": cashier_csrf},
        json={"quantity_delta": "-1", "reason": "x"},
    )
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "E-AUTH-002"


# ------------------------------ suppliers + GS1 + rebuild ------------------------------


async def test_supplier_create_list_and_receive_with_supplier(
    admin, branch, db_session: AsyncSession
):
    client, csrf = admin
    made = await client.post(
        "/api/v1/inventory/suppliers",
        headers={"X-CSRF-Token": csrf},
        json={"name": "شركة الأدوية المتحدة"},
    )
    assert made.status_code == 200, made.text
    supplier_id = made.json()["data"]["id"]

    listed = await client.get("/api/v1/inventory/suppliers")
    assert any(s["id"] == supplier_id for s in listed.json()["data"])

    med_id = await _make_med(db_session)
    r = await _receive(
        client, csrf, branch_id=str(branch.id), medication_id=med_id, supplier_id=supplier_id
    )
    assert r.status_code == 200
    assert r.json()["data"]["supplier_id"] == supplier_id


async def test_gs1_prefill_then_receive(admin, branch, db_session: AsyncSession):
    """The receiving flow: scan a 2D GS1 code -> resolve medication -> receive it."""
    client, csrf = admin
    gtin = f"0623{uuid.uuid4().int % 10**10:010d}"
    med_id = await _make_med(db_session, gtin=gtin)

    code = f"01{gtin}17280630" + "10LOT42"
    scan = await client.get("/api/v1/catalog/parse-gs1", params={"code": code})
    assert scan.status_code == 200, scan.text
    parsed = scan.json()["data"]
    assert parsed["medication"]["id"] == med_id
    assert parsed["expiry_date"] == "2028-06-30"
    assert parsed["batch_number"] == "LOT42"

    r = await _receive(
        client,
        csrf,
        branch_id=str(branch.id),
        medication_id=parsed["medication"]["id"],
        expiry=parsed["expiry_date"],
        batch_number=parsed["batch_number"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["batch_number"] == "LOT42"


async def test_drift_and_rebuild_endpoints(admin, branch, db_session: AsyncSession):
    from sqlalchemy import text

    client, csrf = admin
    med_id = await _make_med(db_session)
    await _receive(client, csrf, branch_id=str(branch.id), medication_id=med_id, qty="40")

    # sabotage the cache directly, then confirm the API reports drift
    await db_session.execute(
        text(
            "UPDATE branch_inventory SET cached_quantity = 999 "
            "WHERE branch_id = :b AND medication_id = :m"
        ).bindparams(b=branch.id, m=uuid.UUID(med_id))
    )
    await db_session.commit()
    drift = await client.get("/api/v1/inventory/drift", params={"branch_id": str(branch.id)})
    assert drift.json()["data"]["ok"] is False

    rebuilt = await client.post(
        "/api/v1/inventory/rebuild",
        headers={"X-CSRF-Token": csrf},
        json={"branch_id": str(branch.id)},
    )
    assert rebuilt.status_code == 200, rebuilt.text
    after = await client.get("/api/v1/inventory/drift", params={"branch_id": str(branch.id)})
    assert after.json()["data"]["ok"] is True


# ------------------------------ stock settings semantics (RC-A) ------------------------------


async def test_clearing_a_threshold_writes_null(admin, branch, db_session: AsyncSession):
    """A FORM CAN EXPRESS "MAKE THIS EMPTY". An explicit null on the wire clears the column to
    NULL; before this, every numeric column used COALESCE, so a pharmacist who emptied «اطلب عند»
    and saved got a 200 and kept the old number - the screen and the record disagreed with no
    error to show for it. Same for the safety stock, the ceiling and the shelf."""
    client, csrf = admin
    med_id = await _make_med(db_session)
    r = await _receive(client, csrf, branch_id=str(branch.id), medication_id=med_id, qty="50")
    assert r.status_code == 200, r.text

    h = {"X-CSRF-Token": csrf}
    url = "/api/v1/inventory/settings"
    base = {"branch_id": str(branch.id), "medication_id": med_id}

    r = await client.patch(
        url,
        headers=h,
        json={
            **base,
            "reorder_point": "10",
            "min_stock_level": "5",
            "max_stock_level": "100",
            "shelf_location": "b7",
        },
    )
    assert r.status_code == 200, r.text

    # every field sent as an explicit null: all four are cleared, and the call is legal
    r = await client.patch(
        url,
        headers=h,
        json={
            **base,
            "reorder_point": None,
            "min_stock_level": None,
            "max_stock_level": None,
            "shelf_location": None,
        },
    )
    assert r.status_code == 200, r.text
    listed = await client.get("/api/v1/inventory", params={"branch_id": str(branch.id)})
    row = next(x for x in listed.json()["data"] if x["medication_id"] == med_id)
    assert row["reorder_point"] is None, row
    assert row["min_stock_level"] is None, row
    assert row["max_stock_level"] is None, row
    assert row["shelf_location"] is None, row


async def test_omitting_a_threshold_leaves_it_alone(admin, branch, db_session: AsyncSession):
    """ABSENT IS NOT NULL. A partial update that does not mention a field must leave it exactly
    as it was - the behaviour every existing caller already relies on - and a patch that mentions
    nothing at all is still refused."""
    client, csrf = admin
    med_id = await _make_med(db_session)
    r = await _receive(client, csrf, branch_id=str(branch.id), medication_id=med_id, qty="50")
    assert r.status_code == 200, r.text

    h = {"X-CSRF-Token": csrf}
    url = "/api/v1/inventory/settings"
    base = {"branch_id": str(branch.id), "medication_id": med_id}

    r = await client.patch(
        url,
        headers=h,
        json={
            **base,
            "reorder_point": "10",
            "max_stock_level": "100",
            "shelf_location": "b7",
        },
    )
    assert r.status_code == 200, r.text

    # only the safety stock is mentioned: the order point, the ceiling and the shelf survive
    r = await client.patch(url, headers=h, json={**base, "min_stock_level": "5"})
    assert r.status_code == 200, r.text
    listed = await client.get("/api/v1/inventory", params={"branch_id": str(branch.id)})
    row = next(x for x in listed.json()["data"] if x["medication_id"] == med_id)
    assert Decimal(row["reorder_point"]) == 10
    assert Decimal(row["max_stock_level"]) == 100  # NUMERIC serializes "100.000"
    assert row["shelf_location"] == "B7"  # normalized, unchanged -> preserved

    # ...and a patch that mentions no field at all is still refused outright
    r = await client.patch(url, headers=h, json=base)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["message"] == "Nothing to update."


async def test_list_inventory_exposes_max_stock_level(admin, branch, db_session: AsyncSession):
    """RC wave-A: the stock-on-hand list carries max_stock_level so the web
    settings modal can PRE-FILL it (it previously showed blank and the value
    looked lost even though COALESCE kept it server-side)."""
    client, csrf = admin
    med_id = await _make_med(db_session)
    r = await _receive(client, csrf, branch_id=str(branch.id), medication_id=med_id)
    assert r.status_code == 200, r.text

    r = await client.patch(
        "/api/v1/inventory/settings",
        headers={"X-CSRF-Token": csrf},
        json={
            "branch_id": str(branch.id),
            "medication_id": med_id,
            "max_stock_level": "100",
        },
    )
    assert r.status_code == 200, r.text

    listed = await client.get("/api/v1/inventory", params={"branch_id": str(branch.id)})
    assert listed.status_code == 200, listed.text
    row = next(x for x in listed.json()["data"] if x["medication_id"] == med_id)
    assert Decimal(row["max_stock_level"]) == 100  # NUMERIC serializes "100.000"


async def test_list_inventory_exposes_selling_price(admin, branch, db_session: AsyncSession):
    """Inventory table exposes the default sale packaging price (or None when unpriced)."""
    client, csrf = admin
    unit_id = await _unit_id(db_session)

    med_priced = Medication(trade_name=f"Priced {uuid.uuid4().hex[:6]}", trade_name_ar="دواء مسعر")
    med_unpriced_id = await _make_med(db_session, trade_name_ar="دواء بلا سعر")
    db_session.add(med_priced)
    await db_session.flush()
    db_session.add_all(
        [
            MedicationPackaging(
                medication_id=med_priced.id,
                level=1,
                unit_id=unit_id,
                name_ar="علبة",
                selling_price=Decimal("90.00"),
                is_default_sale=False,
            ),
            MedicationPackaging(
                medication_id=med_priced.id,
                level=2,
                unit_id=unit_id,
                name_ar="شريط",
                qty_in_parent=Decimal("3"),
                selling_price=Decimal("30.00"),
                is_default_sale=True,
            ),
        ]
    )
    await db_session.commit()

    for mid in (str(med_priced.id), med_unpriced_id):
        r = await _receive(client, csrf, branch_id=str(branch.id), medication_id=mid)
        assert r.status_code == 200, r.text

    listed = await client.get("/api/v1/inventory", params={"branch_id": str(branch.id)})
    assert listed.status_code == 200, listed.text
    by_id = {x["medication_id"]: x for x in listed.json()["data"]}
    assert by_id[str(med_priced.id)]["selling_price"] == "30.00"
    assert by_id[med_unpriced_id]["selling_price"] is None


async def test_receive_updates_selling_price_and_records_history(
    admin, branch, db_session: AsyncSession
):
    """Receive with selling_price updates the targeted packaging level + writes price history."""
    client, csrf = admin
    med_id, box_pkg, _ = await _make_chain_med(db_session)

    # Box starts at 130.00 (is_default_sale=True). Receive 2 boxes @ 110 -> 155.00.
    r = await _receive(
        client,
        csrf,
        branch_id=str(branch.id),
        medication_id=med_id,
        qty="2",
        packaging_id=box_pkg,
        purchase_price="110",
        selling_price="155.00",
    )
    assert r.status_code == 200, r.text

    listed = await client.get("/api/v1/inventory", params={"branch_id": str(branch.id)})
    assert listed.status_code == 200, listed.text
    row = next(x for x in listed.json()["data"] if x["medication_id"] == med_id)
    assert row["selling_price"] == "155.00"

    hist = (
        (
            await db_session.execute(
                select(MedicationPriceHistory).where(
                    MedicationPriceHistory.medication_id == uuid.UUID(med_id),
                    MedicationPriceHistory.packaging_id == uuid.UUID(box_pkg),
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(hist) == 1
    assert hist[0].old_price == Decimal("130.00")
    assert hist[0].new_price == Decimal("155.00")
    assert hist[0].price_source == "manual"


async def test_receive_selling_price_without_packaging_rolls_back_when_no_levels(
    admin, branch, db_session: AsyncSession
):
    """If a medication has no packaging levels, selling_price rejects 422 and rolls back receive."""
    client, csrf = admin
    med_id = await _make_med(db_session)

    r = await _receive(
        client,
        csrf,
        branch_id=str(branch.id),
        medication_id=med_id,
        qty="10",
        selling_price="50.00",
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "E-VAL-001"

    batches = await client.get(
        "/api/v1/inventory/batches",
        params={"branch_id": str(branch.id), "medication_id": med_id},
    )
    assert batches.status_code == 200
    assert batches.json()["data"] == []


async def test_update_batch_purchase_price_and_audit(admin, branch, db_session: AsyncSession):
    """PATCH /inventory/batches/{id} updates purchase_price (with conversion) and audits."""
    client, csrf = admin
    med_id, box_pkg, _ = await _make_chain_med(db_session)

    r = await _receive(
        client,
        csrf,
        branch_id=str(branch.id),
        medication_id=med_id,
        qty="1",
        packaging_id=box_pkg,
        purchase_price="90",
    )
    assert r.status_code == 200, r.text
    bid = r.json()["data"]["id"]
    assert Decimal(r.json()["data"]["purchase_price"]) == Decimal("3.0000")  # 90 / 30

    # Update via packaging_id (box = 150 -> 5.0000 per tablet)
    patch = await client.patch(
        f"/api/v1/inventory/batches/{bid}",
        headers={"X-CSRF-Token": csrf},
        json={"purchase_price": "150", "packaging_id": box_pkg, "reason": "تعديل سعر الفاتورة"},
    )
    assert patch.status_code == 200, patch.text
    assert Decimal(patch.json()["data"]["purchase_price"]) == Decimal("5.0000")

    audit_row = (
        await db_session.execute(
            text(
                "SELECT metadata FROM audit_logs "
                "WHERE action = 'settings.changed' AND entity_type = 'batch' AND entity_id = :id"
            ),
            {"id": uuid.UUID(bid)},
        )
    ).scalar_one()
    assert audit_row["scope"] == "batch_purchase_price"
    assert Decimal(audit_row["old_purchase_price"]) == Decimal("3.0000")
    assert Decimal(audit_row["new_purchase_price"]) == Decimal("5.0000")
    assert audit_row["reason"] == "تعديل سعر الفاتورة"


async def test_update_batch_purchase_price_requires_permission_and_csrf(
    client, branch, admin, db_session: AsyncSession
):
    admin_client, admin_csrf = admin
    med_id = await _make_med(db_session)
    r = await _receive(admin_client, admin_csrf, branch_id=str(branch.id), medication_id=med_id)
    assert r.status_code == 200
    bid = r.json()["data"]["id"]

    # No CSRF -> 403
    no_csrf = await client.patch(
        f"/api/v1/inventory/batches/{bid}",
        json={"purchase_price": "4.00", "reason": "تصحيح"},
    )
    assert no_csrf.status_code == 403
    assert no_csrf.json()["error"]["code"] == "E-AUTH-004"

    # Pharmacist lacks inventory.purchase -> 403
    pharm_csrf = await _login(client, await _seed_user(db_session, "pharmacist", branch.id))
    forbidden = await client.patch(
        f"/api/v1/inventory/batches/{bid}",
        headers={"X-CSRF-Token": pharm_csrf},
        json={"purchase_price": "4.00", "reason": "تصحيح"},
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "E-AUTH-002"


async def test_update_batch_purchase_price_requires_nonblank_reason(
    admin, branch, db_session: AsyncSession
):
    """A retroactive-looking financial correction must say WHY: missing, empty and
    whitespace-only reasons are all rejected and the price stays untouched."""
    client, csrf = admin
    med_id = await _make_med(db_session)
    r = await _receive(client, csrf, branch_id=str(branch.id), medication_id=med_id)
    assert r.status_code == 200
    bid = r.json()["data"]["id"]
    original = r.json()["data"]["purchase_price"]

    for body in (
        {"purchase_price": "4.00"},
        {"purchase_price": "4.00", "reason": ""},
        {"purchase_price": "4.00", "reason": "   "},
    ):
        resp = await client.patch(
            f"/api/v1/inventory/batches/{bid}", headers={"X-CSRF-Token": csrf}, json=body
        )
        assert resp.status_code == 422, (body, resp.text)

    batches = await client.get(
        "/api/v1/inventory/batches",
        params={"branch_id": str(branch.id), "medication_id": med_id},
    )
    assert batches.json()["data"][0]["purchase_price"] == original


async def test_receive_selling_price_requires_packaging_id(admin, branch, db_session: AsyncSession):
    """selling_price belongs to ONE sale unit: without packaging_id the API refuses to
    guess the "default" level (422) and the receive is not applied."""
    client, csrf = admin
    med_id, _box, _ = await _make_chain_med(db_session)

    r = await _receive(
        client,
        csrf,
        branch_id=str(branch.id),
        medication_id=med_id,
        qty="10",
        selling_price="99.00",
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "E-VAL-001"

    batches = await client.get(
        "/api/v1/inventory/batches",
        params={"branch_id": str(branch.id), "medication_id": med_id},
    )
    assert batches.json()["data"] == []


async def test_a_retried_adjustment_does_not_take_the_stock_twice(
    admin, branch, db_session: AsyncSession
):
    """THE DOUBLE-CLICK. A manual adjustment is the operator's word for what left the shelf; sent
    twice it takes twice as much. The client has sent an Idempotency-Key on every mutating request
    since e0e1f568 and this route threw it away, so ten damaged units became twenty and the movement
    report carried two rows for one event (20261227000600).
    """
    client, csrf = admin
    med_id = await _make_med(db_session)
    batch = (
        await _receive(client, csrf, branch_id=str(branch.id), medication_id=med_id, qty="50")
    ).json()["data"]
    bid = batch["id"]
    body = {"quantity_delta": "-5", "reason": "تالف"}

    first = await client.post(
        f"/api/v1/inventory/batches/{bid}/adjust",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": "adjust-key-0001"},
        json=body,
    )
    assert first.status_code == 200, first.text  # noqa: S101 - a test asserts
    assert first.json()["data"]["quantity"] == "45.000"  # noqa: S101

    retry = await client.post(
        f"/api/v1/inventory/batches/{bid}/adjust",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": "adjust-key-0001"},
        json=body,
    )
    assert retry.status_code == 200, retry.text  # noqa: S101
    retried_qty = retry.json()["data"]["quantity"]
    assert retried_qty == "45.000", "the retry took the stock a second time"  # noqa: S101
    movements = (
        await db_session.execute(
            text("SELECT count(*) FROM stock_movements WHERE batch_id = :b"), {"b": bid}
        )
    ).scalar_one()
    # one receive movement plus ONE adjustment
    assert movements == 2, f"the retry wrote a movement of its own: {movements}"  # noqa: S101

    # THE SAME KEY FOR A DIFFERENT DELTA IS A CONFLICT, not a second adjustment.
    conflict = await client.post(
        f"/api/v1/inventory/batches/{bid}/adjust",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": "adjust-key-0001"},
        json={"quantity_delta": "-7", "reason": "تالف"},
    )
    assert conflict.status_code == 409, conflict.text  # noqa: S101

    # AND AN ADJUSTMENT WITH NO KEY STILL WORKS: the till does not send one on this path yet.
    plain = await client.post(
        f"/api/v1/inventory/batches/{bid}/adjust",
        headers={"X-CSRF-Token": csrf},
        json={"quantity_delta": "-1", "reason": "تالف"},
    )
    assert plain.status_code == 200, plain.text  # noqa: S101
    assert plain.json()["data"]["quantity"] == "44.000"  # noqa: S101
