"""F-09 — the shelf-life of the batch the till is about to sell.

Nothing warned the cashier at the counter. A box with six weeks left and a box
with three years left looked identical at the scan, and the FEFO picker quietly
handed over the older one — so the customer found out at home, or the pharmacy
found out at the audit.

The horizon is not a new policy: `alerts_service` already buckets expiring stock as
0-30 days critical and 31-90 days warning, and the till now speaks the same
language. The scan response carries the expiry the sale would pick first, and the
screen says it before the money is taken.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, MedicationBarcode, MedicationPackaging, User
from pharmaos_api.services import inventory_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today


@pytest.fixture(autouse=True)
async def _drawer(db_session: AsyncSession, owner, branch) -> None:
    """A sale belongs to an open drawer (17 Dec): open one for every test here."""
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, owner, branch.id)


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


@pytest.fixture
async def owner(db_session: AsyncSession, seeded_user: dict) -> User:
    from sqlalchemy import select

    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


async def _item(db_session: AsyncSession, branch: Branch, owner: User, *, days: int) -> str:
    unit_id = (await db_session.execute(text("SELECT id FROM units LIMIT 1"))).scalar_one()
    med = Medication(
        trade_name=f"Expiry {uuid.uuid4().hex[:6]}", trade_name_ar="صنف", is_medicine=True
    )
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        selling_price=Decimal("10.00"),
        is_default_sale=True,
    )
    db_session.add(box)
    await db_session.flush()
    barcode = f"628{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=box.id, barcode=barcode))
    await db_session.commit()
    await inventory_service.receive_stock(
        db_session,
        actor=owner,
        branch_id=branch.id,
        medication_id=med.id,
        batch_number=f"B-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=days),
        quantity=Decimal("10"),
        purchase_price=Decimal("5.00"),
    )
    # The scan endpoint runs in the request's own transaction; a batch that was only
    # flushed is invisible to it, and the scan would answer without the batch it is
    # supposed to warn about. Services no longer commit, so the fixture does.
    await db_session.commit()
    return barcode


async def _medication_id(db_session: AsyncSession, barcode: str) -> uuid.UUID:
    resolved = await sales_service.resolve_scan_code(db_session, barcode)
    return resolved.medication_id


def test_the_buckets_match_the_alert_rules() -> None:
    assert inventory_service.near_expiry_level(0) == "critical"
    assert inventory_service.near_expiry_level(30) == "critical"
    assert inventory_service.near_expiry_level(31) == "warning"
    assert inventory_service.near_expiry_level(90) == "warning"
    assert inventory_service.near_expiry_level(91) is None


async def test_the_scan_reports_the_expiry_the_sale_would_pick(
    db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    # Two batches of the same drug: the nearer expiry is the one FEFO sells.
    near = await _item(db_session, branch, owner, days=20)
    medication_id = await _medication_id(db_session, near)
    await inventory_service.receive_stock(
        db_session,
        actor=owner,
        branch_id=branch.id,
        medication_id=medication_id,
        batch_number=f"B-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=900),
        quantity=Decimal("10"),
        purchase_price=Decimal("5.00"),
    )

    found = await inventory_service.nearest_expiry(
        session=db_session, branch_id=branch.id, medication_id=medication_id
    )
    assert found is not None
    expiry_date, days_left = found
    assert expiry_date == pharmacy_today() + dt.timedelta(days=20)
    assert days_left == 20
    assert inventory_service.near_expiry_level(days_left) == "critical"


async def test_a_batch_with_plenty_of_shelf_life_reports_no_warning(
    db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    barcode = await _item(db_session, branch, owner, days=400)
    medication_id = await _medication_id(db_session, barcode)
    found = await inventory_service.nearest_expiry(
        session=db_session, branch_id=branch.id, medication_id=medication_id
    )
    assert found is not None
    _, days_left = found
    assert days_left == 400
    assert inventory_service.near_expiry_level(days_left) is None


async def test_an_expired_or_empty_batch_is_not_offered(
    db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    """What the till warns about must be what the sale can actually pick."""
    barcode = await _item(db_session, branch, owner, days=10)
    medication_id = await _medication_id(db_session, barcode)
    await db_session.execute(
        text(
            "UPDATE medication_batches SET quantity = 0 "
            "WHERE medication_id = :m AND branch_id = :b"
        ).bindparams(m=medication_id, b=branch.id)
    )
    await db_session.commit()
    assert (
        await inventory_service.nearest_expiry(
            session=db_session, branch_id=branch.id, medication_id=medication_id
        )
        is None
    )


async def test_the_sale_still_goes_through(db_session: AsyncSession, branch: Branch, owner: User):
    """A near-expiry batch is a warning, not a block: the sale is the cashier's
    decision once the customer has been told."""
    barcode = await _item(db_session, branch, owner, days=15)
    sale = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal("1"), barcode=barcode)],
        cashier=owner,
    )
    assert sale.id is not None


async def _cashier_login(
    client, db_session: AsyncSession, branch_id: uuid.UUID | None = None
) -> None:
    from pharmaos_api.models import Role
    from pharmaos_api.security.passwords import hash_password

    role = (await db_session.execute(select(Role).where(Role.code == "cashier"))).scalar_one()
    username = f"cashier_{uuid.uuid4().hex[:8]}"
    db_session.add(
        User(
            username=username,
            full_name="كاشير",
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
    r = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "T3st@user!"}
    )
    assert r.status_code == 200, r.text


async def test_the_scan_endpoint_carries_the_warning(client, db_session, branch, owner):
    """What the cashier screen reads: the warning rides on the scan response."""
    await _cashier_login(client, db_session, branch.id)
    barcode = await _item(db_session, branch, owner, days=25)
    scanned = await client.get(
        "/api/v1/pos/scan", params={"barcode": barcode, "branch_id": str(branch.id)}
    )
    assert scanned.status_code == 200, scanned.text
    warning = scanned.json()["data"]["expiry_warning"]
    assert warning["level"] == "critical"
    assert warning["days_left"] == 25
    assert warning["expiry_date"] == (pharmacy_today() + dt.timedelta(days=25)).isoformat()


async def test_the_scan_endpoint_stays_quiet_for_a_fresh_batch(client, db_session, branch, owner):
    await _cashier_login(client, db_session, branch.id)
    barcode = await _item(db_session, branch, owner, days=500)
    scanned = await client.get(
        "/api/v1/pos/scan", params={"barcode": barcode, "branch_id": str(branch.id)}
    )
    assert scanned.status_code == 200, scanned.text
    assert scanned.json()["data"]["expiry_warning"] is None
