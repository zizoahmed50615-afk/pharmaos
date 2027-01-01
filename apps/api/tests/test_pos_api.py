"""POS M8: scan with packaging levels + GS1 DataMatrix fallback, and sale lines
with explicit packaging (unit switching / name-search) — conversion, validation,
permissions, and the derived-cache invariant through the API path."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import (
    Branch,
    MedicationBatch,
    Role,
    User,
)
from pharmaos_api.services import inventory_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer
from tests.pos_catalog_support import make_pos_med

#: The old name, kept because six test modules import `_make_pos_med` from here. One
#: definition, one helper, two names - not a second seed.
_make_pos_med = make_pos_med


@pytest.fixture
async def cashier(db_session: AsyncSession, seeded_user: dict[str, Any]) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture(autouse=True)
async def _drawer(db_session: AsyncSession, cashier: User, branch: Branch) -> None:
    """A sale belongs to an open drawer (17 Dec): open one for every test here."""
    await open_drawer(db_session, cashier, branch.id)


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _stock_tablets(
    db_session: AsyncSession, branch_id: uuid.UUID, med_id: str, tablets: int
) -> None:
    db_session.add(
        MedicationBatch(
            branch_id=branch_id,
            medication_id=uuid.UUID(med_id),
            batch_number=f"POS-{uuid.uuid4().hex[:8]}",
            expiry_date=pharmacy_today() + dt.timedelta(days=365),
            quantity=Decimal(tablets),
            purchase_price=Decimal("2.00"),
        )
    )
    await db_session.commit()


# ------------------------- unit switching (service) -------------------------


async def test_sale_unit_switch_converts_quantities(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    ids = await make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 100)

    # Scanned the STRIP barcode but sells 5 TABLETS + 1 BOX (unit switching).
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[
            SaleLine(
                quantity=Decimal(5),
                barcode=ids["barcode"],
                packaging_id=uuid.UUID(ids["tablet_id"]),
            ),
            SaleLine(
                quantity=Decimal(1),
                barcode=ids["barcode"],
                packaging_id=uuid.UUID(ids["box_id"]),
            ),
        ],
        cashier=cashier,
    )
    # 5 tablets x 3.50 + 1 box x 90.00
    assert invoice.total == Decimal("107.50")
    remaining = (
        await db_session.execute(
            text(
                "SELECT SUM(quantity) FROM medication_batches "
                "WHERE medication_id = CAST(:m AS uuid)"
            ).bindparams(m=ids["med_id"])
        )
    ).scalar_one()
    assert Decimal(remaining) == Decimal(65)  # 100 - 5 - 30


async def test_sale_line_by_medication_and_packaging(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """Name-search flow: no barcode — explicit medication_id + packaging_id."""
    ids = await make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 50)
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[
            SaleLine(
                quantity=Decimal(2),
                medication_id=uuid.UUID(ids["med_id"]),
                packaging_id=uuid.UUID(ids["strip_id"]),
            )
        ],
        cashier=cashier,
    )
    assert invoice.total == Decimal("60.00")  # 2 strips x 30.00 = 20 tablets deducted


async def test_sale_rejects_foreign_or_unsellable_packaging(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    bid = branch.id  # plain values survive rollback-expiry of ORM objects
    ids = await make_pos_med(db_session)
    other = await make_pos_med(db_session)
    await _stock_tablets(db_session, bid, ids["med_id"], 50)

    # Packaging belongs to ANOTHER medication -> 422, nothing persisted.
    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=bid,
            lines=[
                SaleLine(
                    quantity=Decimal(1),
                    barcode=ids["barcode"],
                    packaging_id=uuid.UUID(other["strip_id"]),
                )
            ],
            cashier=cashier,
        )
    assert exc.value.code == "E-VAL-001" and exc.value.http_status == 422
    await db_session.rollback()
    await db_session.refresh(cashier)  # rollback expired it too

    # Non-sellable level -> 422.
    unsellable = await make_pos_med(db_session, box_sellable=False)
    await _stock_tablets(db_session, bid, unsellable["med_id"], 50)
    with pytest.raises(ApiError) as exc2:
        await sales_service.create_sale(
            db_session,
            branch_id=bid,
            lines=[
                SaleLine(
                    quantity=Decimal(1),
                    barcode=unsellable["barcode"],
                    packaging_id=uuid.UUID(unsellable["box_id"]),
                )
            ],
            cashier=cashier,
        )
    assert exc2.value.http_status == 422
    await db_session.rollback()


async def test_sale_line_requires_identifiers(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(quantity=Decimal(1))],
            cashier=cashier,
        )
    assert exc.value.http_status == 422
    await db_session.rollback()


# ------------------------------ HTTP layer ------------------------------


async def _seed_role_user(db_session: AsyncSession, role_code: str, branch_id: uuid.UUID) -> str:
    """A user with `role_code` and a REAL membership of `branch_id`.

    The membership is what makes a branch-scoped test about permission rather than about
    a user nobody has assigned yet: without it every branch route answers E-AUTH-006 and
    the status code would be right for the wrong reason.
    """
    from pharmaos_api.models import UserBranch
    from pharmaos_api.security.passwords import hash_password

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
    db_session.add(UserBranch(user_id=user.id, branch_id=branch_id))
    await db_session.commit()
    return username


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """This file runs under the REAL branch rule for every test, not only the converted ones.

    The compatibility shim grants every new user every branch. With that in force a test
    cannot tell "this cashier may sell in this branch" from "every user may touch every
    branch", and an explicit membership row would collide with the one the shim inserted.
    Declaring the whole file strict is the honest form: each test states the memberships it
    needs, and the isolation assertions mean what they say.
    """


async def _login(client: httpx.AsyncClient, username: str) -> str:
    r = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "T3st@user!"}
    )
    assert r.status_code == 200, r.text
    return str(r.json()["data"]["csrf_token"])


async def test_scan_endpoint_returns_all_sellable_levels(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    ids = await make_pos_med(db_session)

    r = await client.get("/api/v1/pos/scan", params={"barcode": ids["barcode"]})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["packaging_id"] == ids["strip_id"]  # barcode-linked level wins
    assert data["controlled_substance"] is False
    assert data["available_quantity"] is None
    levels = data["levels"]
    assert [x["level"] for x in levels] == [1, 2, 3]
    assert [x["id"] for x in levels] == [ids["box_id"], ids["strip_id"], ids["tablet_id"]]
    assert [Decimal(x["smallest_unit_factor"]) for x in levels] == [
        Decimal(30),
        Decimal(10),
        Decimal(1),
    ]
    assert next(x for x in levels if x["is_default_sale"])["selling_price"] == "30.00"


async def test_pos_name_search_finds_catalog_item_without_stock(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """POS search starts from the catalog, so zero-stock items remain selectable."""
    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    ids = await make_pos_med(db_session)
    # Deterministic: every _make_pos_med shares one Arabic name, and the QA database
    # accumulates them across runs while /pos/search is capped (LIMIT 50, ordered by
    # trade name) - a bare "نقطة" search could push THIS row off the page. Give the
    # row a unique Arabic name and search for exactly that.
    tag = uuid.uuid4().hex[:10]
    await db_session.execute(
        text("UPDATE medications SET trade_name_ar = :n WHERE id = CAST(:i AS uuid)").bindparams(
            n=f"دواء نقطة {tag}", i=ids["med_id"]
        )
    )
    await db_session.commit()

    response = await client.get(
        "/api/v1/pos/search",
        params={"branch_id": str(branch.id), "search": f"نقطة {tag}"},
    )
    assert response.status_code == 200, response.text
    row = next(item for item in response.json()["data"] if item["medication_id"] == ids["med_id"])
    assert row["cached_quantity"] in ("0", "0.000")
    assert Decimal(row["available_quantity"]) == Decimal(0)
    assert row["shelf_location"] is None

    # The three fields a cashier chooses WITH, added 2026-12-16 after the row shipped
    # without a price: the price is the server's default-sale level (the seeded med's
    # strip at 30.00, not the box at 90.00 or the tablet at 3.50), and the two identity
    # fields are NULL here because this row genuinely has none on file. NULL is the
    # case that has to be asserted as hard as the populated one: a row with no
    # strength must say nothing, not inherit the strength of the row above it.
    assert row["price"] == "30.00"
    assert row["strength"] is None
    assert row["scientific_name"] is None

    # And when the catalogue does know, the values reach the response unchanged.
    await db_session.execute(
        text(
            "UPDATE medications SET strength = :s, scientific_name = :i WHERE id = CAST(:m AS uuid)"
        ).bindparams(s="500mg", i="Paracetamol", m=ids["med_id"])
    )
    await db_session.commit()
    response = await client.get(
        "/api/v1/pos/search",
        params={"branch_id": str(branch.id), "search": f"نقطة {tag}"},
    )
    assert response.status_code == 200, response.text
    row = next(item for item in response.json()["data"] if item["medication_id"] == ids["med_id"])
    assert row["strength"] == "500mg"
    assert row["scientific_name"] == "Paracetamol"


async def test_scan_endpoint_resolves_gs1_datamatrix(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    gtin = f"0624{uuid.uuid4().int % 10**10:010d}"
    ids = await make_pos_med(db_session, gtin=gtin)

    code = f"01{gtin}1728063010LOT7"  # AI01 GTIN + AI17 expiry + AI10 batch
    r = await client.get("/api/v1/pos/scan", params={"barcode": code})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["medication_id"] == ids["med_id"]
    assert data["packaging_id"] == ids["strip_id"]  # default sale level
    assert len(data["levels"]) == 3

    # Unknown GTIN inside a valid GS1 string -> 404 (unknown code).
    missing = await client.get(
        "/api/v1/pos/scan", params={"barcode": f"01{'06249999999999'}17280630"}
    )
    assert missing.status_code == 404


async def test_pos_sale_api_unit_switch_and_cache_invariant(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """Cashier sells through the API with a unit switch; the derived cache stays
    consistent because stock entered through receive_stock (canonical path)."""
    seller_name = await _seed_role_user(db_session, "cashier", branch.id)
    # A sale belongs to that person's drawer, and this seller is a cashier role,
    # not the file's `cashier` fixture, so the autouse drawer does not cover them.
    seller = (
        await db_session.execute(select(User).where(User.username == seller_name))
    ).scalar_one()
    await open_drawer(db_session, seller, branch.id)
    csrf = await _login(client, seller_name)
    ids = await make_pos_med(db_session)
    await inventory_service.receive_stock(
        db_session,
        actor=cashier,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=f"RCV-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal(100),
        purchase_price=Decimal("2.00"),
    )
    # The sale runs in the request's own transaction; stock a service only flushed
    # is invisible to it (services no longer commit).
    await db_session.commit()

    r = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": f"test-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": [
                {"barcode": ids["barcode"], "packaging_id": ids["tablet_id"], "quantity": "4"},
                {"medication_id": ids["med_id"], "packaging_id": ids["strip_id"], "quantity": "1"},
            ],
            "payment_method": "cash",
        },
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["total"] == "44.00"  # 4x3.50 + 1x30.00
    assert data["payment_method"] == "cash"
    assert data["invoice_number"].startswith("INV-")

    # 100 - 4 - 10 = 86 tablets; cache invariant intact through the API path.
    cached = (
        await db_session.execute(
            text(
                "SELECT cached_quantity FROM branch_inventory "
                "WHERE branch_id = :b AND medication_id = CAST(:m AS uuid)"
            ).bindparams(b=branch.id, m=ids["med_id"])
        )
    ).scalar_one()
    assert Decimal(cached) == Decimal(86)
    assert await inventory_service.drift_check(db_session, branch.id) == []


async def test_pos_sale_forbidden_for_viewer(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    csrf = await _login(client, await _seed_role_user(db_session, "viewer", branch.id))
    ids = await make_pos_med(db_session)
    r = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": f"test-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": [{"barcode": ids["barcode"], "quantity": "1"}],
            "payment_method": "cash",
        },
    )
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "E-AUTH-002"


async def test_pos_scan_and_stock_report_sellable_quantity(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    in_stock = await make_pos_med(db_session)
    empty = await make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, in_stock["med_id"], 45)
    # Expired batch must not count toward sellable stock.
    db_session.add(
        MedicationBatch(
            branch_id=branch.id,
            medication_id=uuid.UUID(in_stock["med_id"]),
            batch_number=f"EXP-{uuid.uuid4().hex[:6]}",
            expiry_date=pharmacy_today() - dt.timedelta(days=1),
            quantity=Decimal(50),
            purchase_price=Decimal("2.00"),
        )
    )
    await db_session.commit()

    scan_resp = await client.get(
        "/api/v1/pos/scan",
        params={"barcode": in_stock["barcode"], "branch_id": str(branch.id)},
    )
    assert scan_resp.status_code == 200, scan_resp.text
    assert Decimal(scan_resp.json()["data"]["available_quantity"]) == Decimal(45)

    stock_resp = await client.get(
        "/api/v1/pos/stock",
        params=[
            ("branch_id", str(branch.id)),
            ("medication_ids", in_stock["med_id"]),
            ("medication_ids", empty["med_id"]),
        ],
    )
    assert stock_resp.status_code == 200, stock_resp.text
    stock_data = stock_resp.json()["data"]
    # Each line is a record whose `state` says what the figure is; the expired batch does
    # not count toward the sellable 45, and a drug with no batch row is never_counted
    # rather than a zero.
    in_stock_line = stock_data[in_stock["med_id"]]
    assert in_stock_line["state"] == "counted"
    assert Decimal(in_stock_line["quantity"]) == Decimal(45)
    assert stock_data[empty["med_id"]] == {"state": "never_counted"}


async def test_a_four_decimal_sale_quantity_is_a_422_not_a_500(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The wire contract for a quantity finer than the ledger stores.

    Before SaleLineIn carried decimal_places=3 this answered 500 E-SYS-001, which a
    cashier reads as "the till is broken". It must be a validation refusal naming the
    field, and it must leave no invoice behind.
    """
    seller_name = await _seed_role_user(db_session, "cashier", branch.id)
    # A sale belongs to that person's drawer, and this seller is a cashier role,
    # not the file's `cashier` fixture, so the autouse drawer does not cover them.
    seller = (
        await db_session.execute(select(User).where(User.username == seller_name))
    ).scalar_one()
    await open_drawer(db_session, seller, branch.id)
    csrf = await _login(client, seller_name)
    ids = await make_pos_med(db_session)
    await inventory_service.receive_stock(
        db_session,
        actor=cashier,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=f"RCV-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal(10),
        purchase_price=Decimal("2.00"),
    )

    r = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": f"test-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": [{"barcode": ids["barcode"], "quantity": "0.0004"}],
            "payment_method": "cash",
        },
    )
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] != "E-SYS-001"

    count = (
        await db_session.execute(
            text("SELECT COUNT(*) FROM invoices WHERE branch_id = :b").bindparams(b=branch.id)
        )
    ).scalar_one()
    assert count == 0


async def test_a_total_that_moved_under_the_cart_is_refused(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The sale request carries no prices (the server prices at submit, which is
    right), so a price that moved under a full cart used to post silently at the
    new total while the cashier had already taken the old one: it surfaced only at
    the drawer count. The client now sends the total it showed; a mismatch is a
    409 with both numbers so the till can re-price and re-confirm."""
    from pharmaos_api.errors import ApiError

    ids = await make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 500)
    branch_id = branch.id
    cashier_id = cashier.id

    def line() -> SaleLine:
        return SaleLine(
            quantity=Decimal(1),
            barcode=ids["barcode"],
            packaging_id=uuid.UUID(ids["box_id"]),
        )

    with pytest.raises(ApiError) as raised:
        await sales_service.create_sale(
            db_session,
            branch_id=branch_id,
            lines=[line()],
            cashier=cashier,
            expected_total=Decimal("1.00"),
        )
    assert "total changed" in str(raised.value).lower()
    await db_session.rollback()

    fresh_cashier = await db_session.get(User, cashier_id)
    assert fresh_cashier is not None
    invoice = await sales_service.create_sale(
        db_session, branch_id=branch_id, lines=[line()], cashier=fresh_cashier
    )
    assert invoice.total > Decimal("0.00")
    confirmed = await sales_service.create_sale(
        db_session,
        branch_id=branch_id,
        lines=[line()],
        cashier=fresh_cashier,
        expected_total=invoice.total,
    )
    assert confirmed.total == invoice.total


async def test_a_timezone_change_between_two_sales_cannot_split_the_number_from_the_day(
    db_session: AsyncSession, branch: Branch, cashier: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The December probe, run: change the device zone between two sales.

    The defect it caught was two clocks for one document - the invoice number's day
    resolved in Python from settings.device_timezone, the day reports group by taken
    from created_at at the connection's zone, which keeps the OLD zone after the setting
    changes. That produced INV-20261221-0008 followed by INV-20261220-0001 on the same
    calendar day, and every report from then on disagreed with the numbers.

    Two zones far enough apart that their calendar dates differ for most of the day, so
    a second clock would show up rather than hide behind a coincidence.
    """
    ids = await make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 20)

    # A DAY THAT IS NOT THE HOST'S, so a second clock cannot hide behind a coincidence: the
    # machine running this test is in EET, which is the same calendar date as Cairo for most of
    # the day, and a first version of this test passed against a deliberately broken number
    # allocator for exactly that reason.
    sentinel = dt.date(2026, 3, 1)
    monkeypatch.setattr(sales_service, "pharmacy_today", lambda *a, **k: sentinel)

    from pharmaos_api.config import get_settings

    invoices = []
    for zone in ("Africa/Cairo", "Pacific/Kiritimati"):
        monkeypatch.setattr(get_settings(), "device_timezone", zone)
        invoices.append(
            await sales_service.create_sale(
                db_session,
                branch_id=branch.id,
                lines=[SaleLine(quantity=Decimal(1), barcode=ids["barcode"])],
                cashier=cashier,
            )
        )

    for invoice in invoices:
        assert invoice.business_day == sentinel, invoice.business_day
        # The number carries the stored day, not a day computed somewhere else.
        assert invoice.invoice_number.split("-")[1] == invoice.business_day.strftime("%Y%m%d"), (
            f"{invoice.invoice_number} does not carry the stored business_day "
            f"{invoice.business_day.isoformat()}"
        )
    # And the two documents are still consecutive in the same series, whatever the zone did.
    assert invoices[1].invoice_number.endswith("0002"), invoices[1].invoice_number
