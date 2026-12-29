"""A product the pharmacy creates is sellable, and a product nobody received says so.

Three facts pinned here, because each one used to be a trap at the counter:

  * one request creates the medication, its first packaging level and its barcode, and never a
    batch - a product form must not invent stock nobody received;
  * if any of the three fails, none of them lands (the pharmacy is not left with half a product);
  * a product that has never been received is refused with E-STK-009 and its own sentence, while
    a product that WAS received and has too little left keeps E-STK-001. "Insufficient stock" is a
    false statement about a shelf that was never stocked, and it sends the pharmacist to buy more
    of something they are holding the delivery note for.
"""

import uuid
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    Branch,
    Medication,
    MedicationBarcode,
    MedicationBatch,
    MedicationPackaging,
    User,
)
from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer
from tests.pos_catalog_support import make_pos_med
from tests.test_pos_api import _login, _seed_role_user


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _seeded_pharmacist(db_session: AsyncSession, branch: Branch):
    username = await _seed_role_user(db_session, "pharmacist", branch.id)
    user = (await db_session.execute(select(User).where(User.username == username))).scalar_one()
    return user


async def _unit(db_session: AsyncSession, name_ar: str = "علبة") -> str:
    unit_id = str(
        (
            await db_session.execute(
                text(
                    "INSERT INTO units (name_ar) VALUES (:n) "
                    "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
                ).bindparams(n=name_ar)
            )
        ).scalar_one()
    )
    # Committed on its own, like make_pos_med: an upsert left open holds the row lock and the
    # next session that needs that unit waits on it (the suite's leak guard says so in words).
    await db_session.commit()
    return unit_id


def _barcode() -> str:
    """A barcode nobody else in this database holds - the suite reuses its database."""
    return "622" + f"{uuid.uuid4().int % 10**10:010d}"


def _create_body(unit_id: str, *, trade_name: str, barcode: str) -> dict[str, object]:
    return {
        "trade_name": trade_name,
        "trade_name_ar": "منتج جديد",
        "scientific_name": "Amoxicillin",
        "manufacturer": "Probe Labs",
        "packaging": {
            "level": 1,
            "unit_id": unit_id,
            "name_ar": "علبة",
            "qty_in_parent": None,
            "selling_price": "75.00",
            "is_sellable": True,
            "is_default_sale": True,
        },
        "barcode": barcode,
    }


async def test_one_request_creates_the_medication_its_level_and_its_barcode(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    csrf = await _login(client, await _seed_role_user(db_session, "pharmacist", branch.id))
    client.headers["X-CSRF-Token"] = csrf
    unit_id = await _unit(db_session)
    name = f"OneAction {uuid.uuid4().hex[:6]}"

    body = _create_body(unit_id, trade_name=name, barcode=_barcode())
    r = await client.post("/api/v1/medications", json=body)
    assert r.status_code == 200, r.text
    med_id = r.json()["data"]["id"]

    async with db_session.begin():
        packaging = (
            await db_session.execute(
                select(func.count())
                .select_from(MedicationPackaging)
                .where(MedicationPackaging.medication_id == uuid.UUID(med_id))
            )
        ).scalar_one()
        barcodes = (
            await db_session.execute(
                select(func.count())
                .select_from(MedicationBarcode)
                .where(MedicationBarcode.medication_id == uuid.UUID(med_id))
            )
        ).scalar_one()
        batches = (
            await db_session.execute(
                select(func.count())
                .select_from(MedicationBatch)
                .where(MedicationBatch.medication_id == uuid.UUID(med_id))
            )
        ).scalar_one()
    assert packaging == 1, "the create must leave a sellable level behind"
    assert barcodes == 1, "the create must leave the barcode behind"
    assert batches == 0, "a product form must never invent stock"


async def test_a_failed_barcode_takes_the_whole_create_with_it(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """No half products: the medication is not left behind when the barcode is refused."""
    csrf = await _login(client, await _seed_role_user(db_session, "pharmacist", branch.id))
    client.headers["X-CSRF-Token"] = csrf
    unit_id = await _unit(db_session)
    taken = await make_pos_med(db_session)

    name = f"Rollback {uuid.uuid4().hex[:6]}"
    r = await client.post(
        "/api/v1/medications",
        json=_create_body(unit_id, trade_name=name, barcode=taken["barcode"]),
    )
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "E-CAT-001"

    async with db_session.begin():
        left = (
            await db_session.execute(
                select(func.count()).select_from(Medication).where(Medication.trade_name == name)
            )
        ).scalar_one()
    assert left == 0, "a refused barcode must not leave the medication behind"


async def test_a_never_received_product_is_refused_with_its_own_code(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    user = await _seeded_pharmacist(db_session, branch)
    csrf = await _login(client, user.username)
    client.headers["X-CSRF-Token"] = csrf
    await open_drawer(db_session, user, branch.id)
    unit_id = await _unit(db_session)
    barcode = _barcode()
    r = await client.post(
        "/api/v1/medications",
        json=_create_body(unit_id, trade_name=f"Never {uuid.uuid4().hex[:6]}", barcode=barcode),
    )
    assert r.status_code == 200, r.text

    r = await client.post(
        "/api/v1/pos/sale",
        json={
            "branch_id": str(branch.id),
            "lines": [{"barcode": barcode, "quantity": "1"}],
            "payment_method": "cash",
            "tendered": "75.00",
        },
        headers={"Idempotency-Key": f"never-{uuid.uuid4().hex}"},
    )
    assert r.status_code == 409, r.text
    error = r.json()["error"]
    assert error["code"] == "E-STK-009", error
    assert "not been received" in error["message"]


async def test_a_received_product_that_ran_low_keeps_the_short_stock_code(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """The old answer still belongs to the case it describes: stock exists, just not enough."""
    user = await _seeded_pharmacist(db_session, branch)
    csrf = await _login(client, user.username)
    client.headers["X-CSRF-Token"] = csrf
    await open_drawer(db_session, user, branch.id)
    ids = await make_pos_med(db_session)
    db_session.add(
        MedicationBatch(
            branch_id=branch.id,
            medication_id=uuid.UUID(ids["med_id"]),
            batch_number="LOW-1",
            expiry_date=pharmacy_today() + timedelta(days=200),
            quantity=Decimal(2),
            purchase_price=Decimal("2.00"),
        )
    )
    await db_session.commit()

    r = await client.post(
        "/api/v1/pos/sale",
        json={
            "branch_id": str(branch.id),
            "lines": [{"barcode": ids["barcode"], "quantity": "5"}],
            "payment_method": "cash",
            "tendered": "1000.00",
        },
        headers={"Idempotency-Key": f"short-{uuid.uuid4().hex}"},
    )
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "E-STK-001"


async def test_the_catalogue_tells_never_received_from_sold_out(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    csrf = await _login(client, await _seed_role_user(db_session, "pharmacist", branch.id))
    client.headers["X-CSRF-Token"] = csrf
    unit_id = await _unit(db_session)
    new_name = f"BrandNew {uuid.uuid4().hex[:6]}"
    r = await client.post(
        "/api/v1/medications",
        json=_create_body(unit_id, trade_name=new_name, barcode=_barcode()),
    )
    assert r.status_code == 200, r.text
    sold_out = await make_pos_med(db_session)
    db_session.add(
        MedicationBatch(
            branch_id=branch.id,
            medication_id=uuid.UUID(sold_out["med_id"]),
            batch_number="EMPTY-1",
            expiry_date=pharmacy_today() + timedelta(days=200),
            quantity=Decimal(0),
            purchase_price=Decimal("2.00"),
        )
    )
    await db_session.commit()

    # SEARCH FOR THE ROW THIS TEST CREATED. Listing without a filter reads one page of a
    # catalogue whose size the test does not control: on a database with more than a page of
    # medicines the new row is off-page and the assertion below raised KeyError, so the test
    # passed only on a database small enough to fit one page - the same defect as a gate whose
    # population cannot contain the thing it claims to cover.
    r = await client.get(
        "/api/v1/medications",
        params={"branch_id": str(branch.id), "limit": 50, "search": new_name},
    )
    assert r.status_code == 200, r.text
    rows = {row["trade_name"]: row for row in r.json()["data"]}
    assert rows[new_name]["never_received"] is True
    assert rows[new_name]["received"] is False
    assert Decimal(rows[new_name]["on_hand"]) == Decimal(0)
    med = (
        await db_session.execute(
            select(Medication).where(Medication.id == uuid.UUID(sold_out["med_id"]))
        )
    ).scalar_one()
    # THE SAME RULE FOR THE SECOND ROW. The page above is filtered to the name this test
    # created, so the sold-out medicine is not in it - asking for it there raised KeyError and
    # the test went red on a fix that was correct about the first row. It is asked for by its
    # own name, not assumed to share a page with a row that was searched for.
    r = await client.get(
        "/api/v1/medications",
        params={"branch_id": str(branch.id), "limit": 50, "search": med.trade_name},
    )
    assert r.status_code == 200, r.text
    sold_out_rows = {row["trade_name"]: row for row in r.json()["data"]}
    assert sold_out_rows[med.trade_name]["never_received"] is False
