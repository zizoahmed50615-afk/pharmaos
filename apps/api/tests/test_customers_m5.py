"""Customer management + loyalty (P2-M5): PII encrypted at rest (AES-256-GCM),
Arabic-name / phone search, the CRUD permission tiers, and the minimal loyalty
system — points accrue atomically on a sale, manual adjust cannot go negative,
and the derived balance always equals the ledger sum.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    Branch,
    Medication,
    MedicationBarcode,
    MedicationPackaging,
    Role,
    User,
)
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import customer_service, inventory_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture(autouse=True)
async def _drawer(db_session: AsyncSession, actor, branch) -> None:
    """A sale belongs to an open drawer (17 Dec): open one for every test here."""
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, actor, branch.id)


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture(autouse=True)
async def _memberships_are_explicit(strict_branches: None, db_session: AsyncSession) -> None:
    """This file runs under the REAL branch rule for every test.

    Under the compatibility shim every new user holds every branch, so a 403 only ever proved
    that a user with no branch is refused. Each test states the memberships it needs, so the
    permission verdicts and the isolation assertions mean what they say.
    """
    yield
    # End any transaction this test left open BEFORE strict_branches puts the permissive world
    # back. The fixture no longer takes a table lock (the shim reads a session setting), but a
    # connection still inside a transaction is not idle, so it is not recycled, and it would
    # carry the strict setting into the next test.
    await db_session.rollback()


async def _make_sellable_med(db_session: AsyncSession) -> tuple[str, str]:
    """Strip-barcode med (10 tablets/strip @ 30.00). Returns (med_id, barcode)."""
    unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('شريط') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = Medication(trade_name=f"M5Med {uuid.uuid4().hex[:6]}", trade_name_ar="دواء للبيع")
    db_session.add(med)
    await db_session.flush()
    strip = MedicationPackaging(
        medication_id=med.id,
        level=2,
        unit_id=unit_id,
        name_ar="شريط",
        qty_in_parent=Decimal(10),
        selling_price=Decimal("30.00"),
        is_default_sale=True,
    )
    db_session.add(strip)
    await db_session.flush()
    barcode = f"625{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=strip.id, barcode=barcode))
    await db_session.commit()
    return str(med.id), barcode


# ------------------------------ PII encryption ------------------------------


async def test_pii_encrypted_at_rest_and_roundtrip(db_session: AsyncSession, actor: User) -> None:
    # UNIQUE PER RUN, BECAUSE A RETRY RE-RUNS THIS TEST IN THE SAME DATABASE. It used a fixed phone
    # and national ID, and the gate's sweep retried its chunk - run 52709068560, "5 chunk(s) needed
    # more than one attempt: chunk(s) 62, 75, 102, 103, 177 - a retry is a repair, not a proof" - so
    # the second attempt met the row the first one wrote and failed with "A customer with this phone
    # or national ID already exists" from customer_service.py:254. A red that reads like a privacy
    # failure and is the test's own leftover is the worst kind: it teaches a reader to distrust the
    # sentence.
    digits = f"{uuid.uuid4().int % 10**10:010d}"
    national_id = f"2990{digits}"  # 14 digits, the shape the national ID column expects
    phone = f"010{digits[:8]}"
    customer = await customer_service.create_customer(
        db_session,
        actor=actor,
        name="أحمد محمد",
        phone=phone,
        national_id=national_id,
        insurance_number="INS-77812",
    )
    # The stored column is ciphertext bytes — never the plaintext.
    raw = (
        await db_session.execute(
            text(
                "SELECT s.national_id_encrypted FROM data_subjects s "
                "JOIN customers c ON c.subject_id = s.id WHERE c.id = :i"
            ).bindparams(i=customer.id)
        )
    ).scalar_one()
    raw_bytes = bytes(raw)
    assert national_id.encode() not in raw_bytes
    assert len(raw_bytes) > 12  # nonce + ciphertext + tag

    # A read WITHOUT the permission does not decrypt at all, and says so - the flag is about the
    # caller, not about this response (customer_service.detail).
    withheld = customer_service.detail(customer)
    assert withheld["national_id"] is None and withheld["insurance_number"] is None
    assert withheld["identifiers_withheld"] is True

    # An authorized detail read decrypts back to the originals.
    view = customer_service.detail(customer, reveal_pii=True, may_reveal=True)
    assert view["national_id"] == national_id
    assert view["insurance_number"] == "INS-77812"
    # name + phone stay plaintext (searchable).
    # THE PHONE IS ASSERTED AGAINST THE VARIABLE, NOT A LITERAL. When the identifiers
    # became unique per run (so a retried chunk cannot collide with its own leftover), this
    # line still compared against the old fixed number, and the failure read
    # "assert ('\u0623\u062d...' == '\u0623\u062d...')" - which looks like the NAME not
    # surviving the round trip. It was the phone; the name matched all along.
    assert view["name"] == "أحمد محمد" and view["phone"] == phone


async def test_update_reencrypts_and_can_clear(db_session: AsyncSession, actor: User) -> None:
    customer = await customer_service.create_customer(
        db_session, actor=actor, name="سعاد", national_id="11111111111111"
    )
    await customer_service.update_customer(
        db_session, actor=actor, customer=customer, updates={"national_id": "22222222222222"}
    )
    revealed = {"reveal_pii": True, "may_reveal": True}
    assert customer_service.detail(customer, **revealed)["national_id"] == "22222222222222"
    # Clearing with an empty string nulls the ciphertext.
    await customer_service.update_customer(
        db_session, actor=actor, customer=customer, updates={"national_id": ""}
    )
    assert customer.subject.national_id_encrypted is None
    assert customer_service.detail(customer, **revealed)["national_id"] is None


async def test_search_by_arabic_name_and_phone(db_session: AsyncSession, actor: User) -> None:
    tag = uuid.uuid4().hex[:6]
    # A digit-only phone token distinct from the names, so a phone search matches
    # exactly one customer (a shared token would trigram-cross-match the names).
    phone = f"0111{uuid.uuid4().int % 10**7:07d}"
    await customer_service.create_customer(
        db_session, actor=actor, name=f"مصطفى {tag}", phone=phone
    )
    await customer_service.create_customer(db_session, actor=actor, name=f"خالد {tag}")

    by_name, total_name = await customer_service.list_customers(db_session, search=f"مصطفى {tag}")
    assert total_name >= 1 and any(f"مصطفى {tag}" == r["name"] for r in by_name)

    by_phone, total_phone = await customer_service.list_customers(db_session, search=phone)
    assert total_phone == 1 and by_phone[0]["name"] == f"مصطفى {tag}"
    # List view never leaks PII.
    assert "national_id" not in by_phone[0]


async def test_search_finds_the_same_person_however_the_till_types_it(
    db_session: AsyncSession, actor: User
) -> None:
    """The three ways a counter spells one customer, and the one that must find nobody.

    The search is a disjunction whose arms are indexed, so what it MATCHES is the thing that can
    break while the plan looks perfect. These are the cases the old trigram arm was supposed to
    cover and did not, because pg_trgm produces no trigrams for Arabic on the collation the
    device ships.
    """
    tag = uuid.uuid4().hex[:6]
    phone = f"0122{uuid.uuid4().int % 10**7:07d}"
    await customer_service.create_customer(db_session, actor=actor, name=f"أحمد {tag}", phone=phone)
    await customer_service.create_customer(db_session, actor=actor, name=f"سعاد {tag}")

    # The pack says أحمد; the counter types احمد. Folding is what makes those one person.
    plain, plain_total = await customer_service.list_customers(db_session, search=f"احمد {tag}")
    assert plain_total >= 1 and any(row["name"] == f"أحمد {tag}" for row in plain)

    # The phone is a digit run: "0122 123 4567" and "01221234567" are the same search, and the
    # answer is one person, not every customer whose name contains a digit.
    spaced = f"{phone[:4]} {phone[4:7]} {phone[7:]}"
    for typed in (phone, spaced):
        found, total = await customer_service.list_customers(db_session, search=typed)
        assert total == 1, (typed, total)
        assert found[0]["name"] == f"أحمد {tag}"

    # A name that matches nobody returns nobody. This is the arm that used to be able to turn
    # into "match every row" once the phone was reduced to digits.
    none, none_total = await customer_service.list_customers(db_session, search="زززززز")
    assert none_total == 0 and none == []


# ------------------------------ loyalty accrual ------------------------------


async def _receive(db_session: AsyncSession, actor: User, branch: Branch, med_id: str) -> None:
    await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=uuid.UUID(med_id),
        batch_number=f"B-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal(100),
        purchase_price=Decimal("2.00"),
    )


async def test_sale_accrues_loyalty_points_atomically(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    med_id, barcode = await _make_sellable_med(db_session)
    await _receive(db_session, actor, branch, med_id)
    customer = await customer_service.create_customer(db_session, actor=actor, name="زبون وفيّ")

    # 2 strips x 30.00 = 60.00 total -> 60 points (1 point / EGP).
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],
        cashier=actor,
        customer_id=customer.id,
    )
    assert invoice.customer_id == customer.id
    assert invoice.total == Decimal("60.00")

    await db_session.refresh(customer)
    assert customer.loyalty_points == 60
    # Balance equals the ledger sum (ledger is truth).
    assert await customer_service.recompute_points(db_session, customer.id) == 60
    txns, total = await customer_service.list_loyalty(db_session, customer_id=customer.id)
    assert total == 1 and txns[0]["txn_type"] == "earn" and txns[0]["points_delta"] == 60

    # And the sale appears in the customer's purchase history.
    history = await customer_service.customer_history(db_session, customer_id=customer.id)
    assert len(history) == 1 and history[0]["invoice_number"] == invoice.invoice_number


async def test_redeem_points_discounts_sale(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """C3: redeeming points applies a 10 pts = 1 EGP discount, consumes the points, then the
    customer earns on the amount actually paid — all atomic with the sale."""
    med_id, barcode = await _make_sellable_med(db_session)
    await _receive(db_session, actor, branch, med_id)
    customer = await customer_service.create_customer(db_session, actor=actor, name="مستبدِل")
    # Seed a balance with a first sale (2 x 30 = 60 -> 60 points).
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],
        cashier=actor,
        customer_id=customer.id,
    )
    await db_session.refresh(customer)
    assert customer.loyalty_points == 60

    # Second sale (gross 60) redeeming 60 points -> discount 6.00 (10 pts = 1 EGP), total 54.
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],
        cashier=actor,
        customer_id=customer.id,
        redeem_points=60,
    )
    assert invoice.discount_amount == Decimal("6.00")
    assert invoice.total == Decimal("54.00")
    # The base is what the customer paid, not the pre-discount shelf price: the
    # medicine is VAT-exempt here, so net == total and the invoice adds up.
    assert invoice.subtotal == Decimal("54.00")
    assert invoice.subtotal + invoice.tax_amount == invoice.total

    # Balance: 60 - 60 redeemed + 54 earned on the paid amount = 54.
    await db_session.refresh(customer)
    assert customer.loyalty_points == 54
    assert await customer_service.recompute_points(db_session, customer.id) == 54

    # A discount is audited (invoice.discount_applied).
    audited = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM audit_logs WHERE action = 'invoice.discount_applied' "
                "AND entity_id = :i"
            ).bindparams(i=invoice.id)
        )
    ).scalar_one()
    assert audited == 1


async def test_redeem_requires_customer(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    med_id, barcode = await _make_sellable_med(db_session)
    await _receive(db_session, actor, branch, med_id)
    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
            cashier=actor,
            redeem_points=5,
        )
    assert exc.value.code == ErrorCode.VALIDATION_FAILED


async def test_redeem_over_balance_rolls_back(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    med_id, barcode = await _make_sellable_med(db_session)
    await _receive(db_session, actor, branch, med_id)
    customer = await customer_service.create_customer(db_session, actor=actor, name="بلا رصيد")
    # The customer exists before the sale is attempted, as it does in production:
    # one request created it and committed. Without this commit the rollback below
    # would discard it and refresh() would fail on a detached instance.
    await db_session.commit()
    # No points yet; redeeming 10 (also within the 30.00 sale) must be refused.
    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
            cashier=actor,
            customer_id=customer.id,
            redeem_points=10,
        )
    assert exc.value.code == ErrorCode.VALIDATION_FAILED
    await db_session.rollback()
    await db_session.refresh(customer)
    assert customer.loyalty_points == 0
    count = (
        await db_session.execute(
            text("SELECT COUNT(*) FROM invoices WHERE customer_id = :c").bindparams(c=customer.id)
        )
    ).scalar_one()
    assert count == 0


async def test_sale_with_unknown_customer_rolls_back(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    med_id, barcode = await _make_sellable_med(db_session)
    await _receive(db_session, actor, branch, med_id)
    ghost = uuid.uuid4()

    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
            cashier=actor,
            customer_id=ghost,
        )
    assert exc.value.code == ErrorCode.VALIDATION_FAILED
    await db_session.rollback()
    # Atomicity: nothing persisted for that ghost customer.
    count = (
        await db_session.execute(
            text("SELECT COUNT(*) FROM invoices WHERE customer_id = :c").bindparams(c=ghost)
        )
    ).scalar_one()
    assert count == 0


async def test_manual_adjust_cannot_go_negative(db_session: AsyncSession, actor: User) -> None:
    customer = await customer_service.create_customer(db_session, actor=actor, name="حساب نقاط")
    await customer_service.adjust_points(
        db_session, actor=actor, customer=customer, points_delta=50, reason="ترحيل يدوي"
    )
    assert customer.loyalty_points == 50

    # The guard raises from pure Python BEFORE any write — the session stays
    # clean and the balance is untouched (no rollback needed).
    with pytest.raises(ApiError) as exc:
        await customer_service.adjust_points(
            db_session, actor=actor, customer=customer, points_delta=-100, reason="خصم"
        )
    assert exc.value.code == ErrorCode.VALIDATION_FAILED
    assert customer.loyalty_points == 50

    await customer_service.adjust_points(
        db_session, actor=actor, customer=customer, points_delta=-30, reason="استبدال"
    )
    assert customer.loyalty_points == 20
    assert await customer_service.recompute_points(db_session, customer.id) == 20


# ------------------------------ API layer + permissions ------------------------------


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


async def test_crud_permission_tiers(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    # cashier holds customers.create -> can register a walk-in customer.
    cashier_csrf = await _login(client, await _seed_user(db_session, "cashier", branch.id))
    # A UNIQUE PERSON PER RUN. The phone and the national ID are unique in the schema, and the
    # create commits, so a hard-coded pair makes the second run of this test answer 409 against the
    # customer the first run left behind - a test that cannot run twice says nothing about the code
    # the second time.
    suffix = uuid.uuid4().int
    phone = "012" + str(suffix % 10**8).zfill(8)
    # A national ID is not free text: it carries a birth date, and the boundary reads it. Two
    # digits of century/decade, then YYMMDD, then a governorate, a serial and a check digit.
    born = dt.date(1970, 1, 1) + dt.timedelta(days=suffix % 12000)
    national_id = (
        f"3{born:%y%m%d}" + str(suffix % 100).zfill(2) + str(suffix % 10000).zfill(4) + "1"
    )
    cashier_cookies = dict(client.cookies)
    created = await client.post(
        "/api/v1/customers",
        headers={"X-CSRF-Token": cashier_csrf},
        json={"name": "عميل الكاشير", "phone": phone, "national_id": national_id},
    )
    assert created.status_code == 200, created.text
    cid = created.json()["data"]["id"]
    # NOT decrypted on the write echo for a cashier: the identifier is withheld from a caller
    # without `customers.identifiers.view`, and a create is not a reveal. The echo says so rather
    # than leaving a blank that reads as a lost field.
    assert created.json()["data"]["national_id"] is None
    assert created.json()["data"]["identifiers_withheld"] is True

    # data_entry lacks customers.create.
    de_csrf = await _login(client, await _seed_user(db_session, "data_entry", branch.id))
    forbidden = await client.post(
        "/api/v1/customers", headers={"X-CSRF-Token": de_csrf}, json={"name": "x"}
    )
    assert forbidden.status_code == 403 and forbidden.json()["error"]["code"] == "E-AUTH-002"

    # cashier can VIEW but NOT edit (customers.edit excludes cashier).
    # AND IT HAS TO BE THE CASHIER ASKING. The client is one cookie jar, so the data_entry login
    # above
    # replaced the cashier's session; the two assertions below were being answered by data_entry,
    # which
    # happens to fail them the same way - a test measuring the wrong actor and passing.
    client.cookies.clear()
    client.cookies.update(cashier_cookies)
    detail = await client.get(f"/api/v1/customers/{cid}")
    assert detail.status_code == 200 and detail.json()["data"]["name"] == "عميل الكاشير"
    cashier_edit = await client.patch(
        f"/api/v1/customers/{cid}",
        headers={"X-CSRF-Token": cashier_csrf},
        json={"name": "محاولة"},
    )
    assert cashier_edit.status_code == 403

    # pharmacist can edit.
    ph_csrf = await _login(client, await _seed_user(db_session, "pharmacist", branch.id))
    ok_edit = await client.patch(
        f"/api/v1/customers/{cid}",
        headers={"X-CSRF-Token": ph_csrf},
        json={"phone": "01099999999"},
    )
    assert ok_edit.status_code == 200 and ok_edit.json()["data"]["phone"] == "01099999999"

    # delete is super_admin only: pharmacist forbidden, super_admin ok.
    ph_delete = await client.delete(f"/api/v1/customers/{cid}", headers={"X-CSRF-Token": ph_csrf})
    assert ph_delete.status_code == 403
    sa_csrf = await _login(client, await _seed_user(db_session, "super_admin", branch.id))
    sa_delete = await client.delete(f"/api/v1/customers/{cid}", headers={"X-CSRF-Token": sa_csrf})
    assert sa_delete.status_code == 200 and sa_delete.json()["data"]["deleted"] is True


async def test_loyalty_endpoints(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    sa_csrf = await _login(client, await _seed_user(db_session, "super_admin", branch.id))
    cid = (
        await client.post(
            "/api/v1/customers", headers={"X-CSRF-Token": sa_csrf}, json={"name": "نقاط API"}
        )
    ).json()["data"]["id"]

    adjust = await client.post(
        f"/api/v1/customers/{cid}/loyalty",
        headers={"X-CSRF-Token": sa_csrf},
        json={"points_delta": 120, "reason": "رصيد افتتاحي"},
    )
    assert adjust.status_code == 200 and adjust.json()["data"]["loyalty_points"] == 120

    ledger = await client.get(f"/api/v1/customers/{cid}/loyalty")
    assert ledger.status_code == 200
    body = ledger.json()["data"]
    assert body["balance"] == 120 and body["transactions"][0]["txn_type"] == "adjust"

    # CSRF is mandatory on the mutation.
    no_csrf = await client.post(
        f"/api/v1/customers/{cid}/loyalty", json={"points_delta": 5, "reason": "x"}
    )
    assert no_csrf.status_code == 403 and no_csrf.json()["error"]["code"] == "E-AUTH-004"


async def test_a_retried_loyalty_adjustment_awards_the_points_once(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """A DOUBLE-CLICK AWARDS THE POINTS TWICE.

    adjust_loyalty appends a ledger row and moves the balance on every call, and the route threw
    away the Idempotency-Key the client has sent since e0e1f568: 120 points become 240 on the books
    and the customer's history carries two rows for one act. Same shape as the write-offs, because
    it is the same defect - the movement is the effect, so the key has to live on it.
    """
    sa_csrf = await _login(client, await _seed_user(db_session, "super_admin", branch.id))
    cid = (
        await client.post(
            "/api/v1/customers", headers={"X-CSRF-Token": sa_csrf}, json={"name": "نقاط مكررة"}
        )
    ).json()["data"]["id"]
    url = f"/api/v1/customers/{cid}/loyalty"
    body = {"points_delta": 120, "reason": "رصيد افتتاحي"}
    headers = {"X-CSRF-Token": sa_csrf, "Idempotency-Key": "loyalty-adjust-0001"}

    first = await client.post(url, headers=headers, json=body)
    assert first.status_code == 200, first.text
    assert first.json()["data"]["loyalty_points"] == 120

    retry = await client.post(url, headers=headers, json=body)
    assert retry.status_code == 200, retry.text
    assert retry.json()["data"]["loyalty_points"] == 120, "the retry awarded the points twice"

    ledger = await client.get(url)
    assert ledger.status_code == 200, ledger.text
    rows = ledger.json()["data"]["transactions"]
    assert len(rows) == 1, "the retry wrote a ledger row of its own"

    # THE SAME KEY FOR A DIFFERENT AMOUNT IS A CONFLICT, not a second award.
    conflict = await client.post(
        url, headers=headers, json={"points_delta": 60, "reason": "رصيد افتتاحي"}
    )
    assert conflict.status_code == 409, conflict.text

    # AND AN ADJUSTMENT WITH NO KEY STILL WORKS - the positive control in this same test: the guard
    # refuses a retry, not the endpoint.
    plain = await client.post(
        url, headers={"X-CSRF-Token": sa_csrf}, json={"points_delta": 30, "reason": "ترحيل يدوي"}
    )
    assert plain.status_code == 200, plain.text
    assert plain.json()["data"]["loyalty_points"] == 150
