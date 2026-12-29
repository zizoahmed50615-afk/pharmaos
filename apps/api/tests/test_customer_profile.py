"""The customer profile: one page, every layer, and the erasure that outranks all of it.

These tests are the contract for the 22 Dec customer module:

* the profile read returns invoices WITH their lines, prescriptions WITH what was dispensed
  against them, returns, the ledger balance, the clinical record and the last interaction -
  each one a separate claim, because a page that shows five of six looks finished;
* an erased person's profile carries no identifier and no history, and says when it was
  erased. That is the PDPL constraint the page must survive, and it is asserted on the
  RESPONSE rather than on the screen, because a screen that hides a field the API still
  sends has leaked it to anyone with a browser console;
* the erasure deletes the clinical record (allergies, conditions) rather than hiding it;
* duplicates are refused with the candidates that matched, and a shared phone can be
  acknowledged by the person at the counter;
* a national ID is findable by exact search without ever being stored in the clear;
* the write paths are gated by the permission that names them, and a refusal says which.

Every test states its own data. Nothing here depends on another test's rows.
"""

import re
import uuid
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Role, User
from pharmaos_api.security.passwords import hash_password

# Unique per run: the QA database is reused, and a test that only passes on a clean one is a
# test that fails the second time somebody runs the suite.
_RUN = uuid.uuid4().int % 10_000_000
NATIONAL_ID = f"3010512{_RUN:07d}"


def _nid(n: int) -> str:
    """A valid 14-digit national ID nobody else in this run uses.

    A test that shares the number with another test is a test that only passes in isolation:
    the second account is refused for the right reason and the wrong test fails.
    """
    return f"3010512{(_RUN + n) % 10_000_000:07d}"


def _p(n: int) -> str:
    """A phone number nobody else in this run uses."""
    return f"010{_RUN:07d}{n:02d}"


# ------------------------------- fixtures -------------------------------


async def _user_with_role(db_session: AsyncSession, code: str) -> tuple[str, str]:
    role = (await db_session.execute(select(Role).where(Role.code == code))).scalar_one()
    username = f"prof_{uuid.uuid4().hex[:10]}"
    password = "T3st@user!"
    user = User(
        username=username,
        full_name="مستخدم اختبار",
        password_hash=hash_password(password),
        role_id=role.id,
    )
    db_session.add(user)
    await db_session.flush()
    # A USER WITH NO BRANCH IS NOT A FORBIDDEN USER, but a customer belongs to one. The
    # fixture states the membership the counter has, so a 403 in a test means a permission
    # verdict and not an unassigned account.
    branch = (
        await db_session.execute(select(text("id")).select_from(text("branches")).limit(1))
    ).scalar_one_or_none()
    if branch is None:
        await db_session.execute(
            text(
                "INSERT INTO branches (name, country_code, currency_code) "
                "VALUES ('فرع الاختبار', 'EG', 'EGP')"
            )
        )
        branch = (
            await db_session.execute(select(text("id")).select_from(text("branches")).limit(1))
        ).scalar_one()
    await db_session.execute(
        text(
            "INSERT INTO user_branches (user_id, branch_id) VALUES (:u, :b) "
            "ON CONFLICT DO NOTHING"
        ),
        {"u": user.id, "b": branch},
    )
    await db_session.commit()
    return username, password


@pytest.fixture
async def admin(client: httpx.AsyncClient, db_session: AsyncSession):
    username, password = await _user_with_role(db_session, "super_admin")
    response = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return client, response.json()["data"]["csrf_token"]


@pytest.fixture
async def cashier(client: httpx.AsyncClient, db_session: AsyncSession):
    username, password = await _user_with_role(db_session, "cashier")
    response = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return client, response.json()["data"]["csrf_token"]


def _h(csrf: str) -> dict[str, str]:
    return {"X-CSRF-Token": csrf}


async def _make_customer(client, csrf, **body) -> dict:
    payload = {"name": "سيف الدين محمود", **body}
    response = await client.post("/api/v1/customers", json=payload, headers=_h(csrf))
    assert response.status_code in (200, 201), response.text
    return response.json()["data"]


async def _seller_id(db_session: AsyncSession) -> uuid.UUID:
    """The person a directly-inserted invoice names as its seller (20261222000200)."""
    row = await db_session.execute(select(text("id")).select_from(text("users")).limit(1))
    return row.scalar_one()


async def _branch_id(db_session: AsyncSession) -> uuid.UUID:
    row = await db_session.execute(select(text("id")).select_from(text("branches")).limit(1))
    found = row.scalar_one_or_none()
    if found is not None:
        return found
    await db_session.execute(
        text(
            "INSERT INTO branches (name, country_code, currency_code) "
            "VALUES ('فرع الاختبار', 'EG', 'EGP')"
        )
    )
    await db_session.commit()
    return (
        await db_session.execute(select(text("id")).select_from(text("branches")).limit(1))
    ).scalar_one()


# ------------------------- the profile's contents -------------------------


async def test_the_profile_returns_the_invoice_lines_not_only_the_invoice_header(
    admin, db_session: AsyncSession
) -> None:
    """The old /history answered six columns and no medicine. A pharmacist asking "what did
    he take" could not answer it from the screen, and the data was there the whole time."""
    client, csrf = admin
    customer = await _make_customer(client, csrf, phone=_p(11))
    branch = await _branch_id(db_session)
    seller_id = await _seller_id(db_session)

    medication_id = uuid.uuid4()
    packaging_id = uuid.uuid4()
    invoice_id = uuid.uuid4()
    await db_session.execute(
        text(
            "INSERT INTO medications (id, trade_name, trade_name_ar) "
            "VALUES (:id, :name, :name_ar)"
        ),
        {
            "id": medication_id,
            "name": f"Amoxicillin 500mg {_RUN}",
            "name_ar": f"أموكسيسيلين {_RUN}",
        },
    )
    await db_session.execute(
        text(
            "INSERT INTO medication_packaging (id, medication_id, level, unit_id, name_ar, "
            "selling_price, is_default_sale) "
            "SELECT :id, :med, 1, (SELECT id FROM units LIMIT 1), 'علبة', 45.00, TRUE"
        ),
        {"id": packaging_id, "med": medication_id},
    )
    await db_session.execute(
        text(
            "INSERT INTO invoices (id, branch_id, invoice_number, business_day, currency_code, "
            "subtotal, total, payment_method, customer_id, created_at, created_by) "
            "VALUES (:id, :branch, :number, CURRENT_DATE, 'EGP', 90.00, 90.00, 'cash', "
            "        :customer, NOW(), :seller)"
        ),
        {
            "id": invoice_id,
            "branch": branch,
            "number": f"INV-T-{uuid.uuid4().hex[:8]}",
            "customer": uuid.UUID(customer["id"]),
            # A SALE NAMES ITS SELLER AND ITS MONEY (20261222000200). A row inserted straight into
            # `invoices` used to be enough for a read that only looks at the header; since that
            # migration the schema refuses an invoice with no seller and, at commit, an invoice
            # whose tenders do not sum to its total. The fixture follows the rule rather than the
            # rule being loosened for the fixture.
            "seller": seller_id,
        },
    )
    await db_session.execute(
        text(
            "INSERT INTO payments (branch_id, invoice_id, amount, method, created_by) "
            "VALUES (:branch, :invoice, 90.00, 'cash', :seller)"
        ),
        {"branch": branch, "invoice": invoice_id, "seller": seller_id},
    )
    await db_session.execute(
        text(
            # sold_name is NOT NULL on a migrated database (20261223000800): a sale line records
            # the name it was sold under, and this fixture is a sale line.
            "INSERT INTO invoice_items (branch_id, invoice_id, medication_id, packaging_id, "
            "quantity, qty_smallest, unit_price, line_total, unit_cost, line_no, "
            "       unbatched_quantity, sold_name) "
            "VALUES (:branch, :invoice, :med, :pkg, 2, 2, 45.00, 90.00, 12.50, 1, 2, "
            "        (SELECT COALESCE(NULLIF(btrim(m.trade_name_ar), ''), m.trade_name) "
            "           FROM medications m WHERE m.id = :med))"
        ),
        {
            "branch": branch,
            "invoice": invoice_id,
            "med": medication_id,
            "pkg": packaging_id,
        },
    )
    await db_session.commit()

    response = await client.get(f"/api/v1/customers/{customer['id']}/profile")
    assert response.status_code == 200, response.text
    profile = response.json()["data"]
    assert len(profile["invoices"]) == 1
    line = profile["invoices"][0]["lines"][0]
    assert line["name"] == f"أموكسيسيلين {_RUN}"
    assert line["quantity"] == "2.000"
    assert profile["last_interaction_at"] is not None


async def test_the_profile_reports_the_credit_position_from_the_ledger(
    admin, db_session: AsyncSession
) -> None:
    """The balance is the ledger's sum, not a column somebody remembers to update."""
    client, csrf = admin
    customer = await _make_customer(client, csrf, phone=_p(12))
    branch = await _branch_id(db_session)
    response = await client.put(
        f"/api/v1/customers/{customer['id']}/credit-limit",
        json={"credit_limit": "500.00"},
        headers=_h(csrf),
    )
    assert response.status_code in (200, 204), response.text
    await db_session.execute(
        text(
            # A COLLECTION IS THE NEGATIVE DIRECTION: the customer paid 120 against the
            # account, so the balance is -120 and 120 more credit is available. The sign
            # convention is the ledger's own (chk_ledger_entry_sign), not the screen's.
            "INSERT INTO customer_ledger_entries (branch_id, customer_id, entry_type, "
            "business_day, amount, method) "
            "VALUES (:branch, :customer, 'collection', CURRENT_DATE, -120.00, 'cash')"
        ),
        {"branch": branch, "customer": uuid.UUID(customer["id"])},
    )
    await db_session.commit()

    profile = (await client.get(f"/api/v1/customers/{customer['id']}/profile")).json()["data"]
    assert profile["account"]["balance"] == "-120.00"
    assert profile["account"]["credit_limit"] == "500.00"
    assert profile["account"]["available_credit"] == "620.00"


# ------------------------------- erasure -------------------------------


async def test_an_erased_person_has_no_identifier_and_no_history_on_the_profile(
    admin, db_session: AsyncSession
) -> None:
    """The hard constraint: nothing identifying, and the page says why it is empty.

    Asserted on the response body, not the screen. A page that hides a name the API still
    returns has published it to every client that asks.
    """
    client, csrf = admin
    customer = await _make_customer(client, csrf, phone=_p(13), national_id=_nid(1), notes="ملاحظة")
    flag = await client.post(
        f"/api/v1/customers/{customer['id']}/clinical",
        json={"kind": "allergy", "label": "البنسلين", "severity": "severe"},
        headers=_h(csrf),
    )
    assert flag.status_code == 200, flag.text

    erased = await client.post(
        f"/api/v1/subjects/{customer['subject_id']}/erasure",
        json={"channel": "in_person", "reference": "طلب موقّع"},
        headers=_h(csrf),
    )
    assert erased.status_code == 200, erased.text

    profile = (await client.get(f"/api/v1/customers/{customer['id']}/profile")).json()["data"]
    assert profile["is_anonymised"] is True
    assert profile["erased_at"] is not None
    assert profile["customer"].get("name") is None
    assert profile["customer"].get("phone") is None
    # Omitted, not blanked (response_model_exclude_none): the field is absent, which is the
    # honest answer, and the flag says why nothing was decrypted.
    assert profile["customer"].get("national_id") is None
    assert profile["customer"].get("notes") is None
    assert profile["invoices"] == []
    assert profile["prescriptions"] == []
    assert profile["returns"] == []
    # THE WARNING OUTLIVES THE ERASURE (plan 4.2, decided 30 Dec 2026): the flag is still on the
    # closed account, as a marker with no severity and no detail, and the answer says the identity
    # was erased so the screen can present it as a warning rather than as a diagnosis.
    assert profile["clinical"]["identity_erased"] is True
    assert [f["label"] for f in profile["clinical"]["allergies"]] == [
        "حساسية مسجَّلة — هوية ممنوحة"
    ]
    assert all(
        f.get("severity") is None and f.get("note") is None
        for f in profile["clinical"]["allergies"]
    )
    assert profile["clinical"]["conditions"] == []
    assert profile["loyalty"]["transactions"] == []
    assert profile.get("last_interaction_at") is None


async def test_the_erasure_keeps_the_allergy_as_a_warning_without_a_name(
    admin, db_session: AsyncSession
) -> None:
    """THE FLAG STAYS AND THE PERSON IN IT GOES (plan 4.2, decided 30 Dec 2026).

    This test used to assert the opposite - the rows were deleted, on the reasoning that an
    allergy is not an invoice and has no retention basis. That reasoning loses the half that
    matters at the counter: the flag is what stops the next sale from handing over the drug that
    harmed this person, and a right to be forgotten does not erase a warning that prevents harm.
    So the row survives as a marker, and what is asserted here is both halves: the warning is
    still on the closed account, and it names nobody.
    """
    client, csrf = admin
    customer = await _make_customer(client, csrf, phone=_p(14))
    await client.post(
        f"/api/v1/customers/{customer['id']}/clinical",
        json={"kind": "allergy", "label": "بنسلين", "severity": "severe", "note": "طفح جلدي"},
        headers=_h(csrf),
    )
    erased = await client.post(
        f"/api/v1/subjects/{customer['subject_id']}/erasure",
        json={"channel": "in_person"},
        headers=_h(csrf),
    )
    assert erased.status_code == 200, erased.text
    assert erased.json()["data"]["identifiers_scrubbed"]["clinical_flags"] >= 1
    rows = (
        await db_session.execute(
            text(
                "SELECT kind, label, severity, note FROM customer_clinical_flags "
                "WHERE customer_id = :cid"
            ),
            {"cid": uuid.UUID(customer["id"])},
        )
    ).all()
    assert len(rows) == 1, "the safety warning was deleted with the identity"
    kind, label, severity, note = rows[0]
    assert kind == "allergy"
    assert label == "حساسية مسجَّلة — هوية ممنوحة"
    assert severity is None and note is None, "the detail survived the erasure"

    # AND IT IS STILL READABLE AT THE COUNTER: the closed account shows the warning, and the
    # person's name is gone from the same answer.
    profile = (await client.get(f"/api/v1/customers/{customer['id']}/profile")).json()["data"]
    assert profile["is_anonymised"] is True
    assert profile["clinical"]["identity_erased"] is True
    assert [f["label"] for f in profile["clinical"]["allergies"]] == [
        "حساسية مسجَّلة — هوية ممنوحة"
    ]
    assert profile["customer"].get("name") is None


async def test_no_health_data_can_be_attached_to_an_erased_person(
    admin, db_session: AsyncSession
) -> None:
    client, csrf = admin
    customer = await _make_customer(client, csrf, phone=_p(15))
    await client.post(
        f"/api/v1/subjects/{customer['subject_id']}/erasure",
        json={"channel": "in_person"},
        headers=_h(csrf),
    )
    response = await client.post(
        f"/api/v1/customers/{customer['id']}/clinical",
        json={"kind": "allergy", "label": "البنسلين"},
        headers=_h(csrf),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "E-PRV-002"


# ---------------------------- duplicates ----------------------------


async def test_a_second_account_on_the_same_phone_is_refused_with_the_candidate(
    admin,
) -> None:
    """A duplicate halves the loyalty balance and the medicine history. The refusal names
    the account that already holds the number, so the pharmacist can open it instead."""
    client, csrf = admin
    first = await _make_customer(client, csrf, name="منى عبد الرحمن", phone=_p(16))
    response = await client.post(
        "/api/v1/customers",
        json={"name": "مني عبدالرحمن", "phone": _p(16)},
        headers=_h(csrf),
    )
    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == "E-CUS-001"
    candidates = error["details"]["candidates"]
    assert [c["id"] for c in candidates] == [first["id"]]
    assert "phone" in candidates[0]["matched_on"]
    # THE PANEL ASKS "WHICH OF THESE IS THE REAL ONE". A name and a phone cannot answer it
    # when two people share a household phone; the date the account was last used can. The key
    # is always present so the panel has one shape, and it is null for an account never used.
    assert "last_visit_at" in candidates[0]
    assert candidates[0]["last_visit_at"] is None


async def test_a_shared_phone_can_be_acknowledged_by_the_person_at_the_counter(
    admin, db_session: AsyncSession
) -> None:
    """A mother and her son share one phone, and refusing the second account forever would
    be wrong. Allowing it silently would be worse: the second account is the one that halves
    a loyalty balance, so the trail must show that somebody at the counter chose it, and
    against which candidate."""
    client, csrf = admin
    mother = await _make_customer(client, csrf, name="أم أحمد", phone=_p(17))
    response = await client.post(
        "/api/v1/customers",
        json={"name": "أحمد ابنها", "phone": _p(17), "acknowledge_duplicate": True},
        headers=_h(csrf),
    )
    assert response.status_code in (200, 201), response.text
    son = response.json()["data"]
    assert son["id"] != mother["id"], "acknowledging must create the account, not return the first"

    rows = (
        (
            await db_session.execute(
                text("SELECT action, metadata FROM audit_logs WHERE entity_id = :cid"),
                {"cid": uuid.UUID(son["id"])},
            )
        )
        .mappings()
        .all()
    )
    override = next((r for r in rows if r["action"] == "customer.duplicate_overridden"), None)
    assert (
        override is not None
    ), f"an acknowledged duplicate left no trail: {[r['action'] for r in rows]}"
    assert str(mother["id"]) in override["metadata"]["candidate_ids"]
    assert "phone" in override["metadata"]["matched_on"]
    # and the plain create row is there too: the override is a second fact, not a replacement
    assert "customer.created" in [r["action"] for r in rows]


async def test_the_duplicate_candidate_carries_the_last_visit_from_an_invoice(
    admin, db_session: AsyncSession
) -> None:
    """The date comes from the invoice table, not from the customer row: a customer row
    records when it was made, which is the one date that never helps identify the person
    standing at the counter."""
    client, csrf = admin
    existing = await _make_customer(client, csrf, name="سلمى فتحي", phone=_p(88))
    branch = await _branch_id(db_session)
    seller_id = await _seller_id(db_session)
    await db_session.execute(
        text(
            "INSERT INTO invoices (id, branch_id, invoice_number, business_day, currency_code, "
            "subtotal, total, payment_method, customer_id, created_at, created_by) "
            "VALUES (:id, :branch, :number, DATE '2026-12-01', 'EGP', 0.00, 0.00, 'cash', "
            "        :customer, TIMESTAMP '2026-12-01 11:20:00', :seller)"
        ),
        {
            "id": uuid.uuid4(),
            "branch": branch,
            "number": f"INV-D-{uuid.uuid4().hex[:8]}",
            "customer": uuid.UUID(existing["id"]),
            "seller": seller_id,
        },
    )
    await db_session.commit()

    response = await client.post(
        "/api/v1/customers",
        json={"name": "سلمي فتحي", "phone": _p(88)},
        headers=_h(csrf),
    )
    assert response.status_code == 409, response.text
    candidate = response.json()["error"]["details"]["candidates"][0]
    assert candidate["last_visit_at"] is not None
    assert candidate["last_visit_at"].startswith("2026-12-01")


async def test_a_second_account_on_the_same_national_id_is_refused(admin) -> None:
    client, csrf = admin
    await _make_customer(client, csrf, name="سيف", phone=_p(18), national_id=_nid(2))
    response = await client.post(
        "/api/v1/customers",
        json={"name": "سيف تاني", "phone": _p(19), "national_id": _nid(2)},
        headers=_h(csrf),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "E-CUS-001"


async def test_a_national_id_is_findable_without_being_stored_in_the_clear(
    admin, db_session: AsyncSession
) -> None:
    """The number is encrypted with a random nonce, so no index can match it; the keyed
    digest is what makes the counter's search work. The stored digest must not be the
    number, and the search must find the person by the fourteen digits."""
    client, csrf = admin
    customer = await _make_customer(
        client, csrf, name="هدى مصطفى", phone=_p(20), national_id=_nid(3)
    )
    stored = (
        await db_session.execute(
            text("SELECT national_id_lookup_hash FROM data_subjects WHERE id = :sid"),
            {"sid": uuid.UUID(customer["subject_id"])},
        )
    ).scalar_one()
    assert stored is not None
    assert _nid(3) not in stored

    found = await client.get("/api/v1/customers", params={"search": _nid(3)})
    assert found.status_code == 200
    ids = [row["id"] for row in found.json()["data"]]
    assert customer["id"] in ids


# --------------------------- clinical record ---------------------------


async def test_a_clinical_flag_is_added_listed_and_removed(admin) -> None:
    client, csrf = admin
    customer = await _make_customer(client, csrf, phone=_p(21))
    added = await client.post(
        f"/api/v1/customers/{customer['id']}/clinical",
        json={"kind": "allergy", "label": "البنسلين", "severity": "severe", "note": "طفح"},
        headers=_h(csrf),
    )
    assert added.status_code == 200, added.text
    flag = added.json()["data"]
    profile = (await client.get(f"/api/v1/customers/{customer['id']}/profile")).json()["data"]
    assert [f["label"] for f in profile["clinical"]["allergies"]] == ["البنسلين"]
    assert profile["clinical"]["conditions"] == []

    removed = await client.delete(
        f"/api/v1/customers/{customer['id']}/clinical/{flag['id']}", headers=_h(csrf)
    )
    assert removed.status_code == 200, removed.text
    profile = (await client.get(f"/api/v1/customers/{customer['id']}/profile")).json()["data"]
    assert profile["clinical"]["allergies"] == []


async def test_a_condition_cannot_carry_a_severity(admin) -> None:
    """`severity` is an allergy's field. A condition with "severe" is a value the screen
    would have to render and nobody could interpret."""
    client, csrf = admin
    customer = await _make_customer(client, csrf, phone=_p(22))
    response = await client.post(
        f"/api/v1/customers/{customer['id']}/clinical",
        json={"kind": "condition", "label": "ربو", "severity": "severe"},
        headers=_h(csrf),
    )
    assert response.status_code == 422


# ----------------------------- permissions -----------------------------


async def test_a_cashier_may_read_the_profile_but_not_write_the_clinical_record(
    cashier,
) -> None:
    """`customers.view` is every role; `customers.edit` is not. The refusal names the
    permission rather than a bare 403, because the next step is asking someone for it."""
    client, csrf = cashier
    customer = await _make_customer(client, csrf, phone=_p(23))
    read = await client.get(f"/api/v1/customers/{customer['id']}/profile")
    assert read.status_code == 200, read.text
    write = await client.post(
        f"/api/v1/customers/{customer['id']}/clinical",
        json={"kind": "allergy", "label": "البنسلين"},
        headers=_h(csrf),
    )
    assert write.status_code == 403
    assert write.json()["error"]["code"] == "E-AUTH-002"


# ----------------------------- performance -----------------------------


async def test_the_profile_read_does_not_grow_a_query_per_section(
    admin, db_session: AsyncSession
) -> None:
    """Six sections, one query each plus their lines - a page whose cost is the number of
    sections, never the number of rows. This is a shape assertion, not a benchmark: the
    moment somebody moves a section into a loop over invoices, this fails."""
    from sqlalchemy import event

    client, csrf = admin
    customer = await _make_customer(client, csrf, phone=_p(24))

    counted = {"n": 0}

    def _count(*_args, **_kwargs) -> None:
        counted["n"] += 1

    event.listen(db_session.bind.sync_engine, "before_cursor_execute", _count)
    try:
        response = await client.get(f"/api/v1/customers/{customer['id']}/profile")
    finally:
        event.remove(db_session.bind.sync_engine, "before_cursor_execute", _count)
    assert response.status_code == 200, response.text
    # 22, and the two over the old 20 are attributable rather than absorbed: the profile gained two
    # sections in the customer lane - the clinical flags (list_clinical_flags, one statement) and
    # the invoice cancellation state (one statement) - and each is a single statement, not one per
    # row. That is a budget for queries the route has to make. An N+1 would show up here as growth
    # with the row count, which is why the fixture builds one customer and this stays a
    # shape assertion.
    assert counted["n"] <= 22, f"profile used {counted['n']} statements"


# --------------------------- the key must exist ---------------------------


def _without_field_key(monkeypatch: pytest.MonkeyPatch):
    """Make the device look like one whose field key is gone, and leave every other secret."""
    from pharmaos_api.security import keystore

    real = keystore.get_secret

    def _get(name: str) -> str | None:
        return None if name == keystore.ENCRYPTION_KEY_NAME else real(name)

    monkeypatch.setattr(keystore, "get_secret", _get)
    # Returned so a test can put the key back WITHOUT monkeypatch.undo(), which would also
    # undo the autouse licence patch and turn the next request into E-LIC-007.
    return real


async def test_a_missing_field_key_refuses_to_store_a_national_id(
    admin, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A READ PATH MUST NEVER CREATE A SECRET, and neither may a write that depends on it.

    With the device key gone, `ensure_encryption_key` would mint a new one and the row would
    be written into a digest space that matches nothing already stored - the person becomes
    unfindable and the next registration creates the duplicate. The write is refused instead,
    with a code that says what is missing, and no customer row is left behind.
    """
    client, csrf = admin
    phone = _p(30)
    real = _without_field_key(monkeypatch)
    response = await client.post(
        "/api/v1/customers",
        json={"name": "بلا مفتاح", "phone": phone, "national_id": _nid(4)},
        headers=_h(csrf),
    )
    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "E-CUS-002"

    from pharmaos_api.security import keystore as _ks

    monkeypatch.setattr(_ks, "get_secret", real)
    found = await client.get("/api/v1/customers", params={"search": phone})
    assert found.status_code == 200, found.text
    assert found.json()["data"] == []


async def test_a_missing_field_key_refuses_a_national_id_search_rather_than_answering_empty(
    admin, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty list is an ANSWER: "this person is not on file". With the key gone that answer
    is a lie, and the pharmacist registers the person again. The search refuses instead."""
    client, csrf = admin
    _without_field_key(monkeypatch)
    response = await client.get("/api/v1/customers", params={"search": _nid(5)})
    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "E-CUS-002"


# ------------------- the identifiers are their own permission -------------------


@pytest.fixture
async def pharmacist(client: httpx.AsyncClient, db_session: AsyncSession):
    username, password = await _user_with_role(db_session, "pharmacist")
    response = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return client, response.json()["data"]["csrf_token"]


async def test_a_cashier_serves_the_customer_without_holding_their_identifiers(
    admin, db_session: AsyncSession
) -> None:
    """The record is device-wide; the national ID is not.

    A cashier can open the profile, ring up the sale and see the history, and the response
    carries neither the national ID nor the insurance number - they are ABSENT, not blank, and
    `identifiers_withheld` says why. A pharmacist holds `customers.identifiers.view` and gets
    them.
    """
    admin_client, admin_csrf = admin
    created = await _make_customer(
        admin_client, admin_csrf, phone=_p(31), national_id=_nid(6), insurance_number="INS-1"
    )
    # A SECOND CLIENT: the shared `client` fixture is one browser, and logging the cashier in on
    # it would replace the admin's session cookies mid-test.
    from pharmaos_api.main import create_app

    cashier_name, cashier_password = await _user_with_role(db_session, "cashier")
    transport = httpx.ASGITransport(app=create_app(license_scheduler=False))
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as cashier_client:
        login = await cashier_client.post(
            "/api/v1/auth/login", json={"username": cashier_name, "password": cashier_password}
        )
        assert login.status_code == 200, login.text
        as_cashier = await cashier_client.get(f"/api/v1/customers/{created['id']}/profile")
    assert as_cashier.status_code == 200, as_cashier.text
    customer_block = as_cashier.json()["data"]["customer"]
    assert "national_id" not in customer_block
    assert "insurance_number" not in customer_block
    assert customer_block["identifiers_withheld"] is True

    as_admin = await admin_client.get(f"/api/v1/customers/{created['id']}/profile")
    admin_block = as_admin.json()["data"]["customer"]
    # A PERMITTED READ STILL CARRIES NOTHING. The flag flips to False because this caller CAN
    # reveal; the numbers arrive only from the reveal call below, which is the one that is audited.
    assert "national_id" not in admin_block
    assert admin_block["identifiers_withheld"] is False
    reveal = await admin_client.post(
        f"/api/v1/customers/{created['id']}/identifiers/reveal", headers=_h(admin_csrf)
    )
    assert reveal.status_code == 200, reveal.text
    assert reveal.json()["data"]["national_id"] == _nid(6)
    assert reveal.json()["data"]["insurance_number"] == "INS-1"


async def test_a_page_view_is_not_a_reveal_and_the_reveal_is_audited(
    admin, db_session: AsyncSession
) -> None:
    """Two claims, because either one alone leaves the trail lying.

    Opening the profile and the detail writes NO reveal row: a pharmacist looking up a phone
    number has not asked to see a national number, and a trail written on every page view cannot
    answer who asked. The reveal call writes exactly one row, and it names the fields, so "who saw
    this person's national ID, and when" is answerable from the row itself.
    """
    client, csrf = admin
    created = await _make_customer(client, csrf, phone=_p(32), national_id=_nid(7))

    async def _reveal_rows() -> list:
        return (
            (
                await db_session.execute(
                    text(
                        "SELECT action, metadata FROM audit_logs "
                        "WHERE action = 'customer.identifiers_revealed' AND entity_id = :cid"
                    ),
                    {"cid": uuid.UUID(created["id"])},
                )
            )
            .mappings()
            .all()
        )

    await client.get(f"/api/v1/customers/{created['id']}/profile")
    await client.get(f"/api/v1/customers/{created['id']}")
    assert (
        await _reveal_rows() == []
    ), "a read wrote a reveal row; the trail no longer means anything"

    revealed = await client.post(
        f"/api/v1/customers/{created['id']}/identifiers/reveal", headers=_h(csrf)
    )
    assert revealed.status_code == 200, revealed.text
    rows = await _reveal_rows()
    assert len(rows) == 1
    assert rows[0]["metadata"]["surface"] == "customer_identifiers_reveal"
    assert sorted(rows[0]["metadata"]["fields"]) == ["insurance_number", "national_id"]


async def test_a_reveal_of_an_erased_person_is_refused(admin, db_session: AsyncSession) -> None:
    """The case where answering would undo the deletion request the customer asked for."""
    client, csrf = admin
    created = await _make_customer(client, csrf, phone=_p(36), national_id=_nid(8))
    erased = await client.post(
        f"/api/v1/subjects/{created['subject_id']}/erasure",
        json={"channel": "in_person", "reference": "طلب موقّع"},
        headers=_h(csrf),
    )
    assert erased.status_code == 200, erased.text

    response = await client.post(
        f"/api/v1/customers/{created['id']}/identifiers/reveal", headers=_h(csrf)
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "E-CUS-004"
    assert "national_id" not in response.text

    rows = (
        (
            await db_session.execute(
                text(
                    "SELECT metadata FROM audit_logs "
                    "WHERE action = 'customer.identifiers_reveal_refused' AND entity_id = :cid"
                ),
                {"cid": uuid.UUID(created["id"])},
            )
        )
        .mappings()
        .all()
    )
    assert [r["metadata"]["reason"] for r in rows] == ["erased"]


async def test_the_reveal_is_rate_limited_and_the_refusal_is_recorded(
    admin, db_session: AsyncSession
) -> None:
    """Twenty reveals in a minute from one actor is a finding, not traffic. The refusal is on the
    record too: a limiter that refuses in silence is indistinguishable from a client bug."""
    from pharmaos_api.routers.customers import REVEAL_LIMIT_PER_MINUTE

    client, csrf = admin
    created = await _make_customer(client, csrf, phone=_p(37), national_id=_nid(9))
    statuses = []
    for _ in range(REVEAL_LIMIT_PER_MINUTE + 1):
        answer = await client.post(
            f"/api/v1/customers/{created['id']}/identifiers/reveal", headers=_h(csrf)
        )
        statuses.append(answer.status_code)
    assert statuses[:REVEAL_LIMIT_PER_MINUTE] == [200] * REVEAL_LIMIT_PER_MINUTE
    assert statuses[-1] == 429
    rows = (
        (
            await db_session.execute(
                text(
                    "SELECT metadata FROM audit_logs "
                    "WHERE action = 'customer.identifiers_reveal_refused' AND entity_id = :cid"
                ),
                {"cid": uuid.UUID(created["id"])},
            )
        )
        .mappings()
        .all()
    )
    assert [r["metadata"]["reason"] for r in rows] == ["rate_limited"]


async def test_the_reveal_has_no_bulk_form_and_a_second_id_in_the_body_is_ignored(
    admin, db_session: AsyncSession
) -> None:
    """ONE CUSTOMER, BY ID, and there is no list form to grow into.

    Two claims in one test. A GET on the reveal path answers 405: it is a POST-only action, so it
    cannot be reached by a link, a prefetch, an <img> or a browser retry. And a body carrying
    another customer's id is IGNORED rather than served - the route takes its subject from the
    path and never from the payload, which is the shape that keeps "reveal these forty people"
    from being a request somebody can send by accident. Ignored is the DESIGNED behaviour here,
    not an accident: the endpoint reads no body at all, and this test is what will fail if
    somebody later teaches it to.
    """
    client, csrf = admin
    mine = await _make_customer(client, csrf, phone=_p(38), national_id=_nid(10))
    other = await _make_customer(client, csrf, phone=_p(39), national_id=_nid(11))

    read = await client.get(f"/api/v1/customers/{mine['id']}/identifiers/reveal")
    assert read.status_code == 405, read.text

    reveal = await client.post(
        f"/api/v1/customers/{mine['id']}/identifiers/reveal",
        json={"customer_id": other["id"], "customer_ids": [other["id"]], "national_id": _nid(11)},
        headers=_h(csrf),
    )
    assert reveal.status_code == 200, reveal.text
    data = reveal.json()["data"]
    assert data["national_id"] == _nid(10), "the path decides whose identifiers are revealed"
    assert _nid(11) not in (data["national_id"] or "")


async def test_creating_editing_and_deleting_a_customer_are_audited(
    admin, db_session: AsyncSession
) -> None:
    """The three mutations the module used to perform in silence."""
    client, csrf = admin
    created = await _make_customer(client, csrf, phone=_p(33))
    patched = await client.patch(
        f"/api/v1/customers/{created['id']}",
        json={"phone": _p(34)},
        headers=_h(csrf),
    )
    assert patched.status_code == 200, patched.text
    deleted = await client.delete(f"/api/v1/customers/{created['id']}", headers=_h(csrf))
    assert deleted.status_code == 200, deleted.text

    rows = (
        (
            await db_session.execute(
                text(
                    "SELECT action, metadata FROM audit_logs WHERE entity_id = :cid "
                    "ORDER BY created_at"
                ),
                {"cid": uuid.UUID(created["id"])},
            )
        )
        .mappings()
        .all()
    )
    actions = [row["action"] for row in rows]
    assert "customer.created" in actions
    assert "customer.updated" in actions
    assert "customer.deleted" in actions
    updated = next(row for row in rows if row["action"] == "customer.updated")
    assert "phone" in updated["metadata"]["fields"]
    # THE VALUES NEVER REACH THE TRAIL: an audit row is not a copy of the PII the erasure removes.
    assert _p(34) not in str(updated["metadata"])


async def test_a_second_save_from_a_stale_form_is_refused(admin) -> None:
    """Two people at one counter: the second save must not silently overwrite the first."""
    client, csrf = admin
    created = await _make_customer(client, csrf, phone=_p(35))
    first = await client.patch(
        f"/api/v1/customers/{created['id']}",
        json={"notes": "الملاحظة الأولى", "expected_sync_version": created["sync_version"]},
        headers=_h(csrf),
    )
    assert first.status_code == 200, first.text
    stale = await client.patch(
        f"/api/v1/customers/{created['id']}",
        json={"notes": "الملاحظة الثانية", "expected_sync_version": created["sync_version"]},
        headers=_h(csrf),
    )
    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["code"] == "E-CUS-003"
    assert stale.json()["error"]["details"]["sync_version"] > created["sync_version"]


def test_no_two_modules_ask_for_the_same_phone_slot() -> None:
    """_p(n) is a GLOBAL name: one _RUN per process, one namespace, every module that imports it.

    Two modules asking for the same slot build the same phone number, and the second customer is
    refused with E-CUS-001 "a customer with this phone or national ID already exists" - a failure
    that reads like the product's duplicate check firing and is one fixture colliding with another
    (24 Dec 2026: test_customer_balance_totals and this file both asked for slot 32). The slots are
    per-module by convention now, and this is the test that keeps the convention.
    """
    here = Path(__file__).resolve().parent
    slots: dict[str, set[str]] = {}
    for path in sorted(here.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"\b_p\((\d+)\)", text):
            slots.setdefault(match.group(1), set()).add(path.name)
    shared = {slot: sorted(names) for slot, names in slots.items() if len(names) > 1}
    assert not shared, (
        "two modules ask for the same phone slot, so they build the same number: "
        f"{shared}. Give one of them a slot of its own."
    )
