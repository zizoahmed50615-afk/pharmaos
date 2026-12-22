"""A refunded unit goes back to the lot it was sold from, and the cache follows.

Two measured defects, both proved here over HTTP against the real database:

F-14 (HIGH) - a return created a NEW batch row carrying the sold lot's number, so a
sale of 2 units from LOT-2026-A1 (5000 -> 4998) plus two 1-unit refunds left the
lot at 4998 with two extra single-unit 'quarantined' rows beside it. One physical
lot, three rows, after two refunds; a pharmacy that takes returns all day gets a
row per returned unit and loses the lot traceability batch numbers exist for.

F-15 (MEDIUM-HIGH) - /api/v1/pos/search answered available_quantity 4996 and
cached_quantity -4 in the same response: the sale path decremented a cache row
that had drifted, and a refund never credited it back.

What this file asserts, in the order the counter does it: sell 2, refund 1, refund
1, refuse the third. After every step the batch ROWS are read and both quantity
fields are read from the search route the cashier's screen uses.
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    Branch,
    Medication,
    MedicationBarcode,
    MedicationPackaging,
    User,
)
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import inventory_service

PASSWORD = "T3st@user!"
LOT = "LOT-2026-A1"
EXPIRY = dt.date(2027, 4, 15)


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع المرتجع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _seed_role_user(
    db_session: AsyncSession, role_code: str, branch_id: uuid.UUID | None = None
) -> dict[str, str]:
    """A user with `role_code` and, when given, a REAL membership of `branch_id`."""
    role = (
        await db_session.execute(
            text("SELECT id FROM roles WHERE code = :c").bindparams(c=role_code)
        )
    ).scalar_one()
    from pharmaos_api.models import UserBranch

    username = f"refund_{role_code}_{uuid.uuid4().hex[:6]}"
    user = User(
        username=username,
        full_name=f"م {role_code}",
        password_hash=hash_password(PASSWORD),
        role_id=role,
    )
    db_session.add(user)
    await db_session.flush()
    if branch_id is not None:
        db_session.add(UserBranch(user_id=user.id, branch_id=branch_id))
    await db_session.commit()
    return {"username": username, "password": PASSWORD}


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """This file runs under the REAL branch rule for every test: each test states its memberships."""


async def _login(client: httpx.AsyncClient, user: dict[str, str]) -> str:
    r = await client.post(
        "/api/v1/auth/login", json={"username": user["username"], "password": user["password"]}
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]["csrf_token"]


async def _medication(db_session: AsyncSession) -> dict[str, str]:
    unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('علبة') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = Medication(trade_name=f"RefundMed {uuid.uuid4().hex[:6]}", trade_name_ar="دواء المرتجع")
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        qty_in_parent=None,
        selling_price=Decimal("25.00"),
        is_default_sale=True,
    )
    db_session.add(box)
    await db_session.flush()
    barcode = f"623{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=box.id, barcode=barcode))
    await db_session.commit()
    return {"med_id": str(med.id), "box_id": str(box.id), "barcode": barcode}


async def _batch_rows(
    db_session: AsyncSession, branch_id: uuid.UUID, med_id: str
) -> list[dict[str, str]]:
    rows = (
        await db_session.execute(
            text(
                "SELECT id, batch_number, quantity, held_quantity, status, expiry_date "
                "FROM medication_batches "
                "WHERE branch_id = :b AND medication_id = CAST(:m AS uuid) AND NOT is_deleted "
                "ORDER BY received_at, id"
            ).bindparams(b=branch_id, m=med_id)
        )
    ).all()
    return [
        {
            "id": str(r.id),
            "batch_number": r.batch_number,
            "quantity": str(Decimal(r.quantity)),
            "held_quantity": str(Decimal(r.held_quantity)),
            "status": r.status,
            "expiry": r.expiry_date.isoformat(),
        }
        for r in rows
    ]


async def _search_fields(
    client: httpx.AsyncClient, branch_id: uuid.UUID, med_id: str, trade_name: str
) -> dict[str, str]:
    r = await client.get(
        "/api/v1/pos/search",
        params={"branch_id": str(branch_id), "search": trade_name},
    )
    assert r.status_code == 200, r.text
    mine = [row for row in r.json()["data"] if row["medication_id"] == med_id]
    assert len(mine) == 1, mine
    return {
        "available_quantity": mine[0]["available_quantity"],
        "cached_quantity": mine[0]["cached_quantity"],
    }


def _say(label: str, rows: list[dict[str, str]], fields: dict[str, str]) -> None:
    print(f"\n--- {label}")
    for row in rows:
        print(
            f"    batch {row['id'][:8]} {row['batch_number']:<12} "
            f"quantity={row['quantity']:<9} held={row['held_quantity']:<7} "
            f"status={row['status']:<8} expiry={row['expiry']}"
        )
    print(
        f"    /pos/search: available_quantity={fields['available_quantity']} "
        f"cached_quantity={fields['cached_quantity']}"
    )


async def test_a_refund_returns_to_its_lot_and_the_cache_follows(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,
    seeded_user: dict[str, Any],
) -> None:
    owner = (
        await db_session.execute(
            text("SELECT id FROM users WHERE username = :u").bindparams(u=seeded_user["username"])
        )
    ).scalar_one()
    med = await _medication(db_session)
    batch = await inventory_service.receive_batch(
        db_session,
        actor=(await db_session.get(User, owner)),
        branch_id=branch.id,
        medication_id=uuid.UUID(med["med_id"]),
        batch_number=LOT,
        expiry_date=EXPIRY,
        quantity=Decimal("5000"),
        purchase_price=Decimal("18.00"),
    )
    lot_id = str(batch.id)
    trade_name = (
        await db_session.execute(
            text("SELECT trade_name FROM medications WHERE id = CAST(:m AS uuid)").bindparams(
                m=med["med_id"]
            )
        )
    ).scalar_one()

    cashier = await _seed_role_user(db_session, "cashier", branch.id)
    csrf = await _login(client, cashier)
    headers = {"X-CSRF-Token": csrf}
    opened = await client.post(
        "/api/v1/cashier/sessions/open",
        headers=headers,
        json={"branch_id": str(branch.id), "opening_float": "500.00"},
    )
    assert opened.status_code == 200, opened.text

    # ---- the sale of 2 units, from the known lot
    sale = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"refund-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": [{"barcode": med["barcode"], "quantity": "2"}],
            "payment_method": "cash",
        },
    )
    assert sale.status_code == 200, sale.text
    invoice_id = sale.json()["data"]["invoice_id"]
    rows = await _batch_rows(db_session, branch.id, med["med_id"])
    fields = await _search_fields(client, branch.id, med["med_id"], trade_name)
    _say("after the sale of 2", rows, fields)
    assert len(rows) == 1 and rows[0]["id"] == lot_id
    assert rows[0]["quantity"] == "4998.000" and rows[0]["held_quantity"] == "0.000"
    assert fields == {"available_quantity": "4998.000", "cached_quantity": "4998.000"}

    line = (await client.get(f"/api/v1/invoices/{invoice_id}/returnable")).json()["data"]["lines"][
        0
    ]
    pharmacist = await _seed_role_user(db_session, "pharmacist", branch.id)
    p_csrf = await _login(client, pharmacist)

    async def refund(qty: str) -> httpx.Response:
        return await client.post(
            "/api/v1/returns",
            headers={"X-CSRF-Token": p_csrf, "Idempotency-Key": f"refund-{uuid.uuid4().hex}"},
            json={
                "original_invoice_id": invoice_id,
                "lines": [
                    {
                        "invoice_item_id": line["invoice_item_id"],
                        "quantity": qty,
                        # Damaged: the units come back in no state to sell, so they are
                        # held on the lot. The subject of this file is the lot identity,
                        # which the condition does not change.
                        "condition": "damaged",
                    }
                ],
                "reason": "مرتجع",
                "refund_method": "cash",
            },
        )

    # ---- first refund: the unit goes back into LOT-2026-A1 and is held there
    first = await refund("1")
    assert first.status_code == 200, first.text
    rows = await _batch_rows(db_session, branch.id, med["med_id"])
    fields = await _search_fields(client, branch.id, med["med_id"], trade_name)
    _say("after refund 1 of 1 unit", rows, fields)
    assert len(rows) == 1 and rows[0]["id"] == lot_id, "a refund must not create a second row"
    assert rows[0]["batch_number"] == LOT and rows[0]["quantity"] == "4999.000"
    assert rows[0]["held_quantity"] == "1.000" and rows[0]["status"] == "active"
    # 5000 - 2 sold + 1 returned - 1 held = 4998 sellable, and the cache copies it.
    assert fields == {"available_quantity": "4998.000", "cached_quantity": "4998.000"}

    # ---- second refund: still one row, two units held
    second = await refund("1")
    assert second.status_code == 200, second.text
    rows = await _batch_rows(db_session, branch.id, med["med_id"])
    fields = await _search_fields(client, branch.id, med["med_id"], trade_name)
    _say("after refund 2 of 1 unit", rows, fields)
    assert len(rows) == 1 and rows[0]["id"] == lot_id
    assert rows[0]["quantity"] == "5000.000" and rows[0]["held_quantity"] == "2.000"
    assert fields == {"available_quantity": "4998.000", "cached_quantity": "4998.000"}

    # ---- the third refund is refused: only 2 units were sold
    third = await refund("1")
    print(
        f"\n--- refund 3 (a third unit): HTTP {third.status_code} {third.json()['error']['code']}"
    )
    assert third.status_code == 422, third.text
    rows = await _batch_rows(db_session, branch.id, med["med_id"])
    fields = await _search_fields(client, branch.id, med["med_id"], trade_name)
    _say("after the refused third refund", rows, fields)
    assert rows[0]["quantity"] == "5000.000" and rows[0]["held_quantity"] == "2.000"
    assert fields == {"available_quantity": "4998.000", "cached_quantity": "4998.000"}

    # The ledger says the same thing: one return_in per refunded unit, on that lot.
    movements = (
        await db_session.execute(
            text(
                "SELECT movement_type, SUM(quantity_delta) AS q FROM stock_movements "
                "WHERE batch_id = CAST(:b AS uuid) GROUP BY movement_type ORDER BY movement_type"
            ).bindparams(b=lot_id)
        )
    ).all()
    print(f"\n--- movements on {LOT}: " + ", ".join(f"{m} {Decimal(q)}" for m, q in movements))
    assert [(m, Decimal(q)) for m, q in movements] == [
        ("purchase_in", Decimal("5000.000")),
        ("quarantine", Decimal("0.000")),
        ("return_in", Decimal("2.000")),
        ("sale_out", Decimal("-2.000")),
    ]

    # ---- a cache row that has already drifted is HEALED by the next movement
    #      instead of going negative (the -4 that F-15 measured).
    await db_session.execute(
        text(
            "UPDATE branch_inventory SET cached_quantity = 0 "
            "WHERE branch_id = :b AND medication_id = CAST(:m AS uuid)"
        ).bindparams(b=branch.id, m=med["med_id"])
    )
    await db_session.commit()
    heal = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": p_csrf, "Idempotency-Key": f"refund-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": [{"barcode": med["barcode"], "quantity": "1"}],
            "payment_method": "cash",
        },
    )
    assert heal.status_code == 200, heal.text
    fields = await _search_fields(client, branch.id, med["med_id"], trade_name)
    print(
        f"\n--- cache row forced to 0, then one unit sold: "
        f"available_quantity={fields['available_quantity']} "
        f"cached_quantity={fields['cached_quantity']} (was -1 before the fix)"
    )
    assert fields == {"available_quantity": "4997.000", "cached_quantity": "4997.000"}
    assert await inventory_service.drift_check(db_session, branch.id) == []


async def test_an_exchange_also_returns_to_the_sold_lot(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,
    seeded_user: dict[str, Any],
) -> None:
    """The exchange route calls return_service.create_return, so the per-unit new-row
    bug reached it too. This is the same measurement through /api/v1/exchanges."""
    owner = (
        await db_session.execute(
            text("SELECT id FROM users WHERE username = :u").bindparams(u=seeded_user["username"])
        )
    ).scalar_one()
    owner_row = await db_session.get(User, owner)
    sold_med = await _medication(db_session)
    swap_med = await _medication(db_session)
    sold_batch = await inventory_service.receive_batch(
        db_session,
        actor=owner_row,
        branch_id=branch.id,
        medication_id=uuid.UUID(sold_med["med_id"]),
        batch_number=LOT,
        expiry_date=EXPIRY,
        quantity=Decimal("100"),
        purchase_price=Decimal("10.00"),
    )
    await inventory_service.receive_batch(
        db_session,
        actor=owner_row,
        branch_id=branch.id,
        medication_id=uuid.UUID(swap_med["med_id"]),
        batch_number="LOT-2026-B2",
        expiry_date=EXPIRY,
        quantity=Decimal("100"),
        purchase_price=Decimal("10.00"),
    )
    cashier = await _seed_role_user(db_session, "cashier", branch.id)
    csrf = await _login(client, cashier)
    headers = {"X-CSRF-Token": csrf}
    opened = await client.post(
        "/api/v1/cashier/sessions/open",
        headers=headers,
        json={"branch_id": str(branch.id), "opening_float": "500.00"},
    )
    assert opened.status_code == 200, opened.text
    sale = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"exc-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": [{"barcode": sold_med["barcode"], "quantity": "2"}],
            "payment_method": "cash",
        },
    )
    assert sale.status_code == 200, sale.text
    invoice_id = sale.json()["data"]["invoice_id"]
    line = (await client.get(f"/api/v1/invoices/{invoice_id}/returnable")).json()["data"]["lines"][
        0
    ]

    # The exchange needs the pharmacist's return grant; the drawer is the branch's
    # one open session, which resolve_sale_drawer hands to whoever is selling.
    pharmacist = await _seed_role_user(db_session, "pharmacist", branch.id)
    p_csrf = await _login(client, pharmacist)
    exchanged = await client.post(
        "/api/v1/exchanges",
        headers={"X-CSRF-Token": p_csrf, "Idempotency-Key": f"exc-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "original_invoice_id": invoice_id,
            "return_lines": [
                {
                    "invoice_item_id": line["invoice_item_id"],
                    "quantity": "1",
                    "condition": "damaged",
                }
            ],
            "new_lines": [{"barcode": swap_med["barcode"], "quantity": "1"}],
            "payments": [],  # equal values: the trade-in covers the replacement
            "refund_method": "cash",
            "reason": "استبدال",
        },
    )
    assert exchanged.status_code == 200, exchanged.text
    rows = await _batch_rows(db_session, branch.id, sold_med["med_id"])
    print("\n--- after exchanging 1 unit of the sold lot for another product")
    for row in rows:
        print(
            f"    batch {row['id'][:8]} {row['batch_number']:<12} "
            f"quantity={row['quantity']:<9} held={row['held_quantity']:<7} status={row['status']}"
        )
    assert len(rows) == 1 and rows[0]["id"] == str(sold_batch.id)
    assert rows[0]["quantity"] == "99.000" and rows[0]["held_quantity"] == "1.000"


async def test_any_movement_heals_a_cache_row_that_has_drifted(
    db_session: AsyncSession,
    branch: Branch,
    seeded_user: dict[str, Any],
) -> None:
    """The argument for recomputing instead of decrementing, as a test.

    A cache that is a running total is only right if every previous delta was right;
    one drifted row then walks further away (the -4 F-15 measured) and nothing
    notices. A cache that is recomputed from the batch rows is right after the next
    movement whatever happened before it. This forces the row to a wrong number,
    rings an ordinary adjustment, and requires the cache to come back to the truth -
    so re-introducing a delta-based update fails here rather than in a pharmacy.
    """
    owner = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    med = await _medication(db_session)
    batch = await inventory_service.receive_batch(
        db_session,
        actor=owner,
        branch_id=branch.id,
        medication_id=uuid.UUID(med["med_id"]),
        batch_number="LOT-HEAL-1",
        expiry_date=EXPIRY,
        quantity=Decimal("40"),
        purchase_price=Decimal("5.00"),
    )
    assert await _cached(db_session, branch.id, med["med_id"]) == Decimal("40.000")

    # Somebody else's bug, a restore, or a crash mid-transaction: the cache is wrong.
    await db_session.execute(
        text(
            "UPDATE branch_inventory SET cached_quantity = -4 "
            "WHERE branch_id = :b AND medication_id = CAST(:m AS uuid)"
        ).bindparams(b=branch.id, m=med["med_id"])
    )
    await db_session.commit()
    assert await _cached(db_session, branch.id, med["med_id"]) == Decimal("-4.000")

    # One ordinary movement - here a stock adjustment of 5 units - is enough.
    await inventory_service.adjust_batch(
        db_session, actor=owner, batch=batch, quantity_delta=Decimal("5"), reason="جرد"
    )
    healed = await _cached(db_session, branch.id, med["med_id"])
    print(f"\n--- cache forced to -4, then +5 adjusted: cached_quantity={healed}")
    assert healed == Decimal("45.000")
    assert await inventory_service.drift_check(db_session, branch.id) == []


async def _cached(db_session: AsyncSession, branch_id: uuid.UUID, med_id: str) -> Decimal:
    return Decimal(
        (
            await db_session.execute(
                text(
                    "SELECT cached_quantity FROM branch_inventory "
                    "WHERE branch_id = :b AND medication_id = CAST(:m AS uuid)"
                ).bindparams(b=branch_id, m=med_id)
            )
        ).scalar_one()
    )
