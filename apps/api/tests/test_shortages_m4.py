"""Shortages module (M4 of the stocktake/shortages round): dedupe, auto-sync
anti-resurrection (the owner's re-arm rule), auto-close on receiving,
purchase-order wiring, substitutes with the strength warning, permissions.

Concurrency-safe dedupe rides on the partial unique indexes; the re-arm rule
is exercised END-TO-END through the real receive_batch hook.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    Branch,
    Medication,
    MedicationBatch,
    MedicationPackaging,
    Role,
    ShortageItem,
    User,
    UserBranch,
)
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.timeutil import pharmacy_today

FUTURE = (pharmacy_today() + dt.timedelta(days=365)).isoformat()
SH = "/api/v1/shortages"


async def _seed_user(db_session: AsyncSession, role_code: str, branch_id: uuid.UUID) -> str:
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    username = f"{role_code}_{uuid.uuid4().hex[:8]}"
    user = User(
        username=username,
        full_name=f"م {role_code}",
        password_hash=hash_password("T3st@user!"),
        role_id=role.id,
    )
    db_session.add(user)
    await db_session.flush()
    # THE MEMBERSHIP IS THE POINT: the strict branch world grants exactly what a test grants, so a
    # seed that creates the user and no membership measures E-AUTH-006, not what the test is about.
    db_session.add(UserBranch(user_id=user.id, branch_id=branch_id))
    await db_session.commit()
    return username


async def _login(client: httpx.AsyncClient, username: str) -> str:
    r = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "T3st@user!"}
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]["csrf_token"]


@pytest.fixture
async def admin(client: httpx.AsyncClient, db_session: AsyncSession, branch):
    csrf = await _login(client, await _seed_user(db_session, "super_admin", branch.id))
    return client, csrf


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _actor(db_session: AsyncSession, branch) -> User:
    username = await _seed_user(db_session, "super_admin", branch.id)
    return (await db_session.execute(select(User).where(User.username == username))).scalar_one()


async def _make_med(db_session: AsyncSession, name: str, *, sci: str | None = None) -> Medication:
    med = Medication(
        trade_name=f"{name} {uuid.uuid4().hex[:6]}",
        trade_name_ar=f"دواء {name}",
        scientific_name=sci,
    )
    db_session.add(med)
    await db_session.commit()
    return med


async def _receive(
    db_session: AsyncSession,
    branch: Branch,
    med: Medication,
    qty: str,
    *,
    price: str = "2.00",
) -> MedicationBatch:
    from pharmaos_api.services import inventory_service

    actor = await _actor(db_session, branch)
    batch = await inventory_service.receive_batch(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=med.id,
        batch_number=f"B-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=300),
        quantity=Decimal(qty),
        purchase_price=Decimal(price),
    )
    await db_session.commit()
    return batch


async def _set_threshold(db_session: AsyncSession, branch: Branch, med: Medication, **kw) -> None:
    """Ensure the cache row exists (update_stock_settings creates a 0-qty row
    for known-but-never-received items) then set thresholds."""
    from pharmaos_api.services import inventory_service

    actor = await _actor(db_session, branch)
    # ONLY THE FIELDS THE CALLER NAMED: absent now means "leave it alone" and an explicit null
    # means "clear it", so passing None for everything would wipe thresholds set earlier.
    await inventory_service.update_stock_settings(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=med.id,
        **{
            key: Decimal(str(kw[key]))
            for key in ("min_stock_level", "reorder_point", "max_stock_level")
            if key in kw
        },
    )
    await db_session.commit()


async def _sync(client, csrf, branch_id):
    return await client.post(
        f"{SH}/sync", params={"branch_id": branch_id}, headers={"X-CSRF-Token": csrf}
    )


async def _rows(db_session: AsyncSession, branch: Branch) -> list[ShortageItem]:
    # HTTP mutations commit in OTHER sessions — populate_existing refreshes
    # the identity map's stale objects DURING the query (in greenlet context)
    return list(
        (
            await db_session.execute(
                select(ShortageItem)
                .where(ShortageItem.branch_id == branch.id)
                .order_by(ShortageItem.created_at)
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )


# ------------------------------ create + dedupe ------------------------------


async def test_create_and_partial_unique_dedupe(admin, branch, db_session: AsyncSession):
    client, csrf = admin
    med = await _make_med(db_session, "Dedupe")
    body = {
        "branch_id": str(branch.id),
        "kind": "pharmacy",
        "source": "manual",
        "medication_id": str(med.id),
        "qty_needed": "3",
    }
    r1 = await client.post(SH, headers={"X-CSRF-Token": csrf}, json=body)
    assert r1.status_code == 200, r1.text
    r2 = await client.post(SH, headers={"X-CSRF-Token": csrf}, json=body)
    assert r2.status_code == 422
    assert r2.json()["error"]["code"] == "E-SRT-001"

    # free-text market item + customer
    market = {
        "branch_id": str(branch.id),
        "kind": "market",
        "source": "customer_request",
        "name_text": "شكلوفة نادرة",
        "customer_name": "أم أحمد",
        "customer_phone": "01000000000",
    }
    rm = await client.post(SH, headers={"X-CSRF-Token": csrf}, json=market)
    assert rm.status_code == 200, rm.text
    rm2 = await client.post(SH, headers={"X-CSRF-Token": csrf}, json=market)
    assert rm2.status_code == 422  # name-level dedupe for market items


async def test_two_spellings_of_one_medicine_are_one_row_and_the_second_is_refused(
    admin, branch, db_session: AsyncSession
):
    """Was a pin on the gap; is now the test of the fix (20261219000500_shortage_name_key).

    The partial unique index is on (branch_id, kind, LOWER(name_text)), so two staff who take the same
    request and spell it differently - «أوجمنتين» and «اوجمنتين», a brand and its generic, a customer's
    shorthand - create two rows, and the second pharmacist is told nothing at all. Two tills in one
    pharmacy is the normal case, so this is the normal case.

    The fix is canonicalisation at write time - pharmaos_search_key() on a generated column with a
    partial unique index - not fuzzy matching: the key is injective, so it cannot merge two different
    medicines, and it does not guess. Fuzzy matching, "did you mean" and a suspected-duplicates queue
    are still open product decisions, and they are now questions about genuinely different names
    rather than about duplicates a machine could have refused outright.

    It also has to run: the row is created through POST /shortages and read back from the table, so it
    needs the cluster the other tests in this file need.
    """
    client, csrf = admin
    first = {
        "branch_id": str(branch.id),
        "kind": "market",
        "source": "customer_request",
        "name_text": "أوجمنتين 1 جم 14 قرص",
        "customer_name": "أم أحمد",
        "customer_phone": "01000000000",
    }
    second = {**first, "name_text": "اوجمنتين 1 جم 14 قرص", "customer_name": "منى"}

    r1 = await client.post(SH, headers={"X-CSRF-Token": csrf}, json=first)
    assert r1.status_code == 200, r1.text
    r2 = await client.post(SH, headers={"X-CSRF-Token": csrf}, json=second)
    # The second spelling is refused by the canonical key (20261219000500_shortage_name_key),
    # which folds the hamza seat. Before that migration this line asserted 200 and two rows -
    # it was a pin on the gap, and it is now the test of the fix.
    assert r2.status_code == 422, r2.text
    assert r2.json()["error"]["code"] == "E-SRT-001"

    rows = [x for x in await _rows(db_session, branch) if x.kind == "market"]
    assert len(rows) == 1
    assert rows[0].name_text == "أوجمنتين 1 جم 14 قرص"


async def test_a_name_the_catalogue_lacks_becomes_an_item_and_a_link(
    admin, branch, db_session: AsyncSession
):
    """The dead end, closed: "no catalogue match" now has a next act.

    A shortage written from a free-text name is a customer asking for something the pharmacy does not
    stock. The screen could link such a row to an item that already exists, and had nothing to offer
    when none did - which is the common case, not the edge. POST /shortages/{id}/create-item puts the
    name the customer said into the catalogue and links the row to it in one act.

    Three things this test is really about, in the order they can go wrong:
      * the name in the catalogue is the CUSTOMER'S WORDS, not a tidied version of them;
      * nothing is invented to fill the item - no pack size, no price, no stock - so it cannot be sold
        until someone records a receipt, which is the only honest "not ready yet" this product has;
      * a second request for the same name LINKS the item already there instead of creating another,
        because a catalogue that collects four drafts of «فيتامين د» is a catalogue nobody completes.
    """
    client, csrf = admin
    # A NAME THE SEEDED CATALOGUE CANNOT HAVE. The first version of this test used «فيتامين د ٥٠٠٠٠ وحدة»,
    # which the seed already contains - so the route correctly answered "linked to the existing item"
    # and the test was asserting a fact about the fixture rather than about the code. A test whose
    # premise is "the catalogue does not have this" has to use a name it cannot have.
    requested = "دواء تجريبي ٤٢٤٢ نقص"
    before = (
        await db_session.execute(
            select(func.count()).select_from(Medication).where(Medication.is_deleted.is_(False))
        )
    ).scalar_one()
    created = await client.post(
        SH,
        headers={"X-CSRF-Token": csrf},
        json={
            "branch_id": str(branch.id),
            "kind": "market",
            "source": "customer_request",
            "name_text": requested,
        },
    )
    assert created.status_code == 200, created.text
    shortage_id = created.json()["data"]["id"]

    first = await client.post(
        f"{SH}/{shortage_id}/create-item?branch_id={branch.id}",
        headers={"X-CSRF-Token": csrf},
    )
    assert first.status_code == 200, first.text
    data = first.json()["data"]
    assert data["created"] is True
    assert data["linked_existing"] is False
    assert data["medication_name"] == requested  # the customer's words, untouched

    # The catalogue item exists, carries the requested name in both name fields, and nothing else was
    # filled in for it.
    med = (
        await db_session.execute(
            select(Medication).where(Medication.id == uuid.UUID(data["medication_id"]))
        )
    ).scalar_one()
    assert med.trade_name_ar == requested
    assert med.is_active is True

    # The shortage is now countable: it points at a catalogue item.
    row = (
        await db_session.execute(
            select(ShortageItem).where(ShortageItem.id == uuid.UUID(shortage_id))
        )
    ).scalar_one()
    assert row.medication_id == med.id

    # A SECOND customer asks for the same thing, spelled differently (Arabic-Indic digits here).
    again = await client.post(
        SH,
        headers={"X-CSRF-Token": csrf},
        json={
            "branch_id": str(branch.id),
            "kind": "market",
            "source": "customer_request",
            "name_text": "دواء تجريبي 4242 نقص",
        },
    )
    assert again.status_code == 200, again.text
    second_id = again.json()["data"]["id"]
    second = await client.post(
        f"{SH}/{second_id}/create-item?branch_id={branch.id}",
        headers={"X-CSRF-Token": csrf},
    )
    assert second.status_code == 200, second.text
    merged = second.json()["data"]
    assert merged["created"] is False
    assert merged["linked_existing"] is True
    assert merged["medication_id"] == data["medication_id"]
    # ONE MEDICINE, ONE SHORTAGE. The second request does not become a second row pointing at the
    # same medicine - `uq_shortage_linked` is that sentence in SQL - it is folded into the first:
    # the returned row is the survivor, the absorbed row is closed with a note saying where it went,
    # and the DEMAND rises while the medicine count does not.
    assert merged["merged_shortage_id"] == second_id
    assert merged["row"]["id"] == shortage_id
    assert merged["row"]["ask_count"] == 2
    absorbed = (
        await db_session.execute(
            select(ShortageItem).where(ShortageItem.id == uuid.UUID(second_id))
        )
    ).scalar_one()
    assert absorbed.status == "cancelled"
    assert absorbed.suppress_auto_resync is True
    assert shortage_id in (absorbed.notes or "")

    # ONE CATALOGUE ROW WAS ADDED BY THIS TEST, not one row in the catalogue: the seed has its own
    # medicines, and a count of all of them is a count of the fixture.
    after = (
        await db_session.execute(
            select(func.count()).select_from(Medication).where(Medication.is_deleted.is_(False))
        )
    ).scalar_one()
    assert after == before + 1


async def test_sync_requires_edit_permission(admin, branch, db_session: AsyncSession):
    client, _ = admin
    # cashier has inventory.view but NOT inventory.edit
    async with await _new_client() as cashier_client:
        cashier_csrf = await _login(
            cashier_client, await _seed_user(db_session, "cashier", branch.id)
        )
        r = await _sync(cashier_client, cashier_csrf, str(branch.id))
        assert r.status_code == 403
        assert r.json()["error"]["code"] == "E-AUTH-002"


async def _new_client():
    import httpx

    from pharmaos_api.main import create_app

    transport = httpx.ASGITransport(app=create_app(license_scheduler=False))
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


# ------------------------------ sync + re-arm ------------------------------


async def test_sync_auto_creates_and_never_resurrects_cancelled(
    admin, branch, db_session: AsyncSession
):
    """THE owner rule: cancelled/unavailable auto rows block re-adding until
    stock RECOVERS (receive passes the threshold → re-arm → next drop re-adds)."""
    client, csrf = admin
    med = await _make_med(db_session, "Resurrect")
    # a KNOWN-BUT-EMPTY cache row (settings create rows with quantity 0)
    await _set_threshold(db_session, branch, med, min_stock_level=5)
    bid = str(branch.id)

    r = await _sync(client, csrf, bid)
    assert r.status_code == 200, r.text
    rows = await _rows(db_session, branch)
    assert len(rows) == 1 and rows[0].source == "auto_out_of_stock"
    assert rows[0].status == "open"

    # idempotent: second sync changes nothing
    await _sync(client, csrf, bid)
    assert len(await _rows(db_session, branch)) == 1

    # staff cancels it → suppression
    item = (await _rows(db_session, branch))[0]
    rc = await client.patch(
        f"{SH}/{item.id}",
        params={"branch_id": bid},
        headers={"X-CSRF-Token": csrf},
        json={"status": "cancelled"},
    )
    assert rc.status_code == 200, rc.text
    await _sync(client, csrf, bid)
    rows = await _rows(db_session, branch)
    assert len(rows) == 1 and rows[0].status == "cancelled", "must NOT resurrect"

    # stock RECOVERS through the real receive hook → re-arm clears suppression
    await _receive(db_session, branch, med, "10")
    item = (await _rows(db_session, branch))[0]
    await db_session.refresh(item)
    assert item.suppress_auto_resync is False, "recovery clears the suppression"

    # ...and the quantity drops again → sync re-adds (recovered, then dropped)
    from pharmaos_api.services import inventory_service

    actor = await _actor(db_session, branch)
    batch = (
        await db_session.execute(
            select(MedicationBatch).where(MedicationBatch.medication_id == med.id)
        )
    ).scalar_one()
    await inventory_service.adjust_batch(
        db_session, actor=actor, batch=batch, quantity_delta=Decimal(-10), reason="صرف خارجي"
    )
    # The adjustment is one request; the sync below is the next and reads the
    # quantity on its own connection. Uncommitted, it still sees stock and re-adds
    # nothing.
    await db_session.commit()
    await _sync(client, csrf, bid)
    rows = await _rows(db_session, branch)
    assert any(r.status == "open" and r.source == "auto_out_of_stock" for r in rows)


async def test_receive_auto_closes_and_notifies_customer(admin, branch, db_session: AsyncSession):
    """Receiving past the threshold closes open shortage rows (re-armed) and
    notifies the waiting customer in-app. Threshold-0 items close on ANY qty."""
    client, csrf = admin
    med = await _make_med(db_session, "Arrive")
    await _set_threshold(db_session, branch, med, min_stock_level=5)  # cache row qty 0
    bid = str(branch.id)

    # customer-request pharmacy row (waiting customer)
    r = await client.post(
        SH,
        headers={"X-CSRF-Token": csrf},
        json={
            "branch_id": bid,
            "kind": "pharmacy",
            "source": "customer_request",
            "medication_id": str(med.id),
            "customer_name": "عميل منتظر",
        },
    )
    assert r.status_code == 200, r.text

    # receive 10 → threshold 5 passed → the row closes + notification
    await _receive(db_session, branch, med, "10")
    rows = await _rows(db_session, branch)
    assert rows[0].status == "received" and rows[0].received_at is not None
    assert rows[0].suppress_auto_resync is False

    notes = (
        await db_session.execute(
            text("SELECT title_key FROM notifications WHERE branch_id = :b").bindparams(b=branch.id)
        )
    ).all()
    assert any("shortages.arrived" in str(n[0]) for n in notes)

    # threshold-0 (untracked thresholds) item: ANY quantity closes it
    med2 = await _make_med(db_session, "ZeroThr")
    r2 = await client.post(
        SH,
        headers={"X-CSRF-Token": csrf},
        json={
            "branch_id": bid,
            "kind": "pharmacy",
            "source": "manual",
            "medication_id": str(med2.id),
        },
    )
    assert r2.status_code == 200
    await _receive(db_session, branch, med2, "3")
    rows2 = [x for x in await _rows(db_session, branch) if x.medication_id == med2.id]
    assert rows2[0].status == "received"


# ------------------------------ PO wiring ------------------------------


async def test_create_po_from_shortages(admin, branch, db_session: AsyncSession):
    client, csrf = admin
    med = await _make_med(db_session, "PoItem")
    packaging = MedicationPackaging(
        medication_id=med.id,
        level=3,
        unit_id=await _unit_id(db_session, "قرص"),
        name_ar="قرص",
        qty_in_parent=Decimal(1),
        selling_price=Decimal("3.50"),
    )
    db_session.add(packaging)
    await db_session.commit()
    await _receive(db_session, branch, med, "10", price="4.50")  # last cost source

    sup = await client.post(
        "/api/v1/inventory/suppliers", headers={"X-CSRF-Token": csrf}, json={"name": "مورد الجرد"}
    )
    supplier_id = sup.json()["data"]["id"]

    r = await client.post(
        SH,
        headers={"X-CSRF-Token": csrf},
        json={
            "branch_id": str(branch.id),
            "kind": "pharmacy",
            "source": "manual",
            "medication_id": str(med.id),
            "qty_needed": "20",
        },
    )
    item_id = r.json()["data"]["id"]

    po = await client.post(
        f"{SH}/create-po",
        headers={"X-CSRF-Token": csrf},
        json={
            "branch_id": str(branch.id),
            "ids": [item_id],
            "supplier_id": supplier_id,
        },
    )
    assert po.status_code == 200, po.text
    data = po.json()["data"]
    assert data["items"] == 1 and data["po_number"].startswith("PO-")

    item = (
        await db_session.execute(select(ShortageItem).where(ShortageItem.id == uuid.UUID(item_id)))
    ).scalar_one()
    await db_session.refresh(item)
    assert item.status == "ordered" and str(item.purchase_order_id) == data["po_id"]
    assert str(item.supplier_id) == supplier_id


async def _unit_id(db_session: AsyncSession, name_ar: str):
    from sqlalchemy import text as _t

    return (
        await db_session.execute(
            _t(
                "INSERT INTO units (name_ar) VALUES (:n) "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            ).bindparams(n=name_ar)
        )
    ).scalar_one()


# ------------------------------ substitutes ------------------------------


async def test_substitutes_same_active_ingredient_with_warning(
    admin, branch, db_session: AsyncSession
):
    client, csrf = admin
    main = await _make_med(db_session, "Main", sci="PARACETAMOL-ISO")
    alt = await _make_med(db_session, "Alt", sci="PARACETAMOL-ISO")
    await _receive(db_session, branch, alt, "30")

    r = await client.post(
        SH,
        headers={"X-CSRF-Token": csrf},
        json={
            "branch_id": str(branch.id),
            "kind": "pharmacy",
            "source": "manual",
            "medication_id": str(main.id),
        },
    )
    item_id = r.json()["data"]["id"]

    subs = await client.get(f"{SH}/{item_id}/substitutes", params={"branch_id": str(branch.id)})
    assert subs.status_code == 200, subs.text
    data = subs.json()["data"]
    assert data["warning_key"] == "shortages.substitute_warning"
    names = [x["medication_id"] for x in data["items"]]
    assert str(alt.id) in names


# ------------------------------ bulk + export ------------------------------


async def test_bulk_and_csv_export_injection_safe(admin, branch, db_session: AsyncSession):
    client, csrf = admin
    r1 = await client.post(
        SH,
        headers={"X-CSRF-Token": csrf},
        json={
            "branch_id": str(branch.id),
            "kind": "market",
            "source": "customer_request",
            "name_text": "=cmd|formula",
        },
    )
    r2 = await client.post(
        SH,
        headers={"X-CSRF-Token": csrf},
        json={
            "branch_id": str(branch.id),
            "kind": "market",
            "source": "manual",
            "name_text": "@danger",
        },
    )
    id1 = r1.json()["data"]["id"]
    id2 = r2.json()["data"]["id"]

    bulk = await client.post(
        f"{SH}/bulk",
        headers={"X-CSRF-Token": csrf},
        json={"ids": [id1, id2], "action": "mark_unavailable"},
    )
    assert bulk.status_code == 200, bulk.text
    rows = await _rows(db_session, branch)
    assert all(x.status == "unavailable" and x.suppress_auto_resync for x in rows)

    csv_r = await client.get(f"{SH}/export.csv", params={"branch_id": str(branch.id)})
    assert csv_r.status_code == 200
    for line in csv_r.text.splitlines():
        for cell in line.split(","):
            assert not cell.startswith(("=", "+", "-", "@")), f"unescaped cell: {cell!r}"

    no_csrf = await client.post(f"{SH}/bulk", json={"ids": [id1], "action": "cancel"})
    assert no_csrf.status_code == 403 and no_csrf.json()["error"]["code"] == "E-AUTH-004"


# ------------------------------ PII redaction (#5) ------------------------------


async def test_customer_pii_redacted_for_non_edit_roles(admin, branch, db_session: AsyncSession):
    """Review #5: a cashier records customer requests from the POS but must
    NEVER browse or export the collected names/phones — list and CSV blank
    customer fields for roles below inventory.edit; staff read them freely."""
    client, csrf = admin
    market = {
        "branch_id": str(branch.id),
        "kind": "market",
        "source": "customer_request",
        "name_text": f"شكلوفة {uuid.uuid4().hex[:6]}",
        "customer_name": "أم أحمد",
        "customer_phone": "01012345678",
    }
    r = await client.post(SH, headers={"X-CSRF-Token": csrf}, json=market)
    assert r.status_code == 200, r.text

    # staff (super_admin) sees the PII in the list
    staff = await client.get(SH, params={"branch_id": str(branch.id)})
    assert staff.status_code == 200
    item = next(i for i in staff.json()["data"]["items"] if i["customer_name"])
    assert item["customer_name"] == "أم أحمد" and item["customer_phone"] == "01012345678"

    # the cashier's own list is redacted
    async with await _new_client() as cashier_client:
        await _login(cashier_client, await _seed_user(db_session, "cashier", branch.id))
        lst = await cashier_client.get(SH, params={"branch_id": str(branch.id)})
        assert lst.status_code == 200
        redacted = next(i for i in lst.json()["data"]["items"] if i["id"] == item["id"])
        assert redacted["customer_name"] is None and redacted["customer_phone"] is None

        # and the CSV export carries empty customer columns for them
        csv_resp = await cashier_client.get(
            f"{SH}/export.csv", params={"branch_id": str(branch.id)}
        )
        assert csv_resp.status_code == 200
        assert "أم أحمد" not in csv_resp.text and "01012345678" not in csv_resp.text
        assert "customer_phone" in csv_resp.text  # column header survives

    # pharmacist tier (inventory.edit) still sees them
    async with await _new_client() as pharmacist_client:
        await _login(pharmacist_client, await _seed_user(db_session, "pharmacist", branch.id))
        lst2 = await pharmacist_client.get(SH, params={"branch_id": str(branch.id)})
        item2 = next(i for i in lst2.json()["data"]["items"] if i["id"] == item["id"])
        assert item2["customer_phone"] == "01012345678"


# ------------------------------ the stock ceiling ------------------------------


async def _cache_row(db_session: AsyncSession, branch: Branch, med: Medication):
    from sqlalchemy import text as _text

    return (
        (
            await db_session.execute(
                _text(
                    "SELECT cached_quantity, reorder_point, min_stock_level, max_stock_level "
                    "FROM branch_inventory WHERE branch_id = :b AND medication_id = :m"
                ).bindparams(b=branch.id, m=med.id)
            )
        )
        .mappings()
        .first()
    )


# THE CAP CANNOT BIND, and this test documents why rather than asserting a quantity that cannot
# exist. The suggestion is `trigger - on_hand`; capping it at `ceiling - on_hand` only changes the
# number when ceiling < trigger - and that pair is exactly what the write path now refuses
# (E-STK-006), because the order would never reach the trigger. So a cap is dead code: with a
# coherent pair the two expressions are equal. The ceiling needs a product decision (fill up to it,
# which changes purchasing, or leave the form) before it can do anything at all.
async def test_a_coherent_ceiling_leaves_the_quantity_at_the_trigger_value(
    admin, branch, db_session: AsyncSession
):
    """Ceiling 120, trigger 100, 61 on hand: order 39, and the ceiling does not touch it."""
    client, csrf = admin
    med = await _make_med(db_session, "CoherentCeiling")
    await _set_threshold(db_session, branch, med, reorder_point=100, max_stock_level=120)
    await _receive(db_session, branch, med, "61")

    r = await _sync(client, csrf, str(branch.id))
    assert r.status_code == 200, r.text
    rows = await _rows(db_session, branch)
    assert len(rows) == 1
    assert Decimal(str(rows[0].qty_needed)) == Decimal("39"), rows[0].qty_needed


async def test_order_point_below_the_safety_stock_is_refused(
    admin, branch, db_session: AsyncSession
):
    """Order at 30 with safety stock 40 fires the trigger after the buffer is already gone: stock
    falls under the safety stock first and only then is anyone told to order. Refused, and the
    message carries both numbers so the pharmacist fixes the right one."""
    client, csrf = admin
    med = await _make_med(db_session, "ReorderBelowSafety")
    r = await client.patch(
        "/api/v1/inventory/settings",
        headers={"X-CSRF-Token": csrf},
        json={
            "branch_id": str(branch.id),
            "medication_id": str(med.id),
            "reorder_point": "30",
            "min_stock_level": "40",
        },
    )
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "E-STK-007"
    assert Decimal(err["details"]["reorder_point"]) == Decimal("30")
    assert Decimal(err["details"]["min_stock_level"]) == Decimal("40")


async def test_order_point_equal_to_the_safety_stock_is_accepted(
    admin, branch, db_session: AsyncSession
):
    """Equal is tight, not wrong: you reorder the moment you touch the buffer. And it is what an
    EMPTY order point already means, because the shortage trigger falls back to the safety stock -
    so refusing equal would refuse the number the product uses when the field is blank."""
    client, csrf = admin
    med = await _make_med(db_session, "ReorderEqualSafety")
    r = await client.patch(
        "/api/v1/inventory/settings",
        headers={"X-CSRF-Token": csrf},
        json={
            "branch_id": str(branch.id),
            "medication_id": str(med.id),
            "reorder_point": "40",
            "min_stock_level": "40",
        },
    )
    assert r.status_code == 200, r.text
    row = await _cache_row(db_session, branch, med)
    assert Decimal(str(row.reorder_point)) == Decimal("40")
    assert Decimal(str(row.min_stock_level)) == Decimal("40")

    # and a record with NO order point - the configuration the installer ships - is still legal:
    # the shortage query falls back to the safety stock, so there is nothing below it to refuse.
    other = await _make_med(db_session, "SafetyOnly")
    blank = await client.patch(
        "/api/v1/inventory/settings",
        headers={"X-CSRF-Token": csrf},
        json={
            "branch_id": str(branch.id),
            "medication_id": str(other.id),
            "min_stock_level": "60",
        },
    )
    assert blank.status_code == 200, blank.text


async def test_a_stored_ceiling_does_not_block_a_trigger_raised_above_it(
    admin, branch, db_session: AsyncSession
):
    """The stock settings form no longer offers a ceiling field, so a ceiling saved earlier (by the
    catalogue import, or by an API client) can sit below a trigger the pharmacist raises today.
    Comparing against that stored value would refuse an edit and name a number that is not on the
    form - a dead end. Only a ceiling supplied in the request is checked, so the raise goes through
    and the stored ceiling is left exactly as it was: inert data, not silently rewritten.

    THE RESIDUAL THIS LEAVES, recorded here because the next person to touch the ceiling needs it:
    a stored ceiling below a raised trigger can now exist. It is inert today because nothing
    computes with it - the suggestion is trigger minus on hand. It stops being inert the moment an
    overstock feature lands, so whoever builds that feature inherits a rule, not a clean column:
    either it ignores a ceiling below the trigger, or it reconciles on read and says so."""
    client, csrf = admin
    med = await _make_med(db_session, "StaleCeiling")
    await _set_threshold(db_session, branch, med, reorder_point=50, max_stock_level=80)

    r = await client.patch(
        "/api/v1/inventory/settings",
        headers={"X-CSRF-Token": csrf},
        json={
            "branch_id": str(branch.id),
            "medication_id": str(med.id),
            "reorder_point": "120",
        },
    )
    assert r.status_code == 200, r.text
    row = await _cache_row(db_session, branch, med)
    assert Decimal(str(row.reorder_point)) == Decimal("120")
    assert Decimal(str(row.max_stock_level)) == Decimal("80"), "the stored ceiling is not rewritten"


async def test_no_ceiling_keeps_the_quantity_unchanged(admin, branch, db_session: AsyncSession):
    """An item that never set a ceiling must order exactly what it ordered before this rule:
    the trigger minus what is on hand. Nobody's purchasing changes because a field exists."""
    client, csrf = admin
    med = await _make_med(db_session, "NoCeiling")
    await _set_threshold(db_session, branch, med, reorder_point=100)
    await _receive(db_session, branch, med, "61")

    r = await _sync(client, csrf, str(branch.id))
    assert r.status_code == 200, r.text
    rows = await _rows(db_session, branch)
    assert len(rows) == 1
    assert Decimal(str(rows[0].qty_needed)) == Decimal("39"), rows[0].qty_needed


async def test_ceiling_below_the_trigger_is_refused(admin, branch, db_session: AsyncSession):
    """A ceiling under the trigger can never clear: the cap holds the order below the number
    that triggers it, so the row stays low and orders one unit at a time forever. Refused at
    the write path, and the message names WHICH number it is below."""
    client, csrf = admin
    med = await _make_med(db_session, "BadCeiling")
    r = await client.patch(
        "/api/v1/inventory/settings",
        headers={"X-CSRF-Token": csrf},
        json={
            "branch_id": str(branch.id),
            "medication_id": str(med.id),
            "reorder_point": "100",
            "max_stock_level": "80",
        },
    )
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "E-STK-006"
    assert err["details"]["field"] == "reorder_point"
    assert Decimal(err["details"]["trigger"]) == Decimal("100")

    # and a ceiling at or above the trigger is accepted
    ok = await client.patch(
        "/api/v1/inventory/settings",
        headers={"X-CSRF-Token": csrf},
        json={
            "branch_id": str(branch.id),
            "medication_id": str(med.id),
            "reorder_point": "100",
            "max_stock_level": "100",
        },
    )
    assert ok.status_code == 200, ok.text
