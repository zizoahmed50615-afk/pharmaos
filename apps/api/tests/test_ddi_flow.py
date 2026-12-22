"""End-to-end DB + API tests for DDI-M5/M7: ack tokens, re-auth, create_sale interlock, audit."""

import datetime as dt
import logging
import shutil
import uuid
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.config import get_settings
from pharmaos_api.models import (
    Branch,
    DdiAckToken,
    DdiAuditLog,
    DdiIngredient,
    Medication,
    MedicationBatch,
    MedicationIngredient,
    MedicationPackaging,
    Role,
    User,

    UserBranch,
)
from pharmaos_api.security.passwords import hash_password

FUTURE = (dt.date.today() + dt.timedelta(days=365)).isoformat()
DATASET_DIR = str(Path(__file__).resolve().parent / "fixtures" / "ddi_runtime")


async def _seed_user(
    db_session: AsyncSession, role_code: str, branch_id: uuid.UUID | None = None
) -> tuple[User, str]:
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    username = f"{role_code}_{uuid.uuid4().hex[:8]}"
    password = "T3st@user!"
    user = User(
        username=username,
        full_name=f"م {role_code}",
        password_hash=hash_password(password),
        role_id=role.id,
    )
    db_session.add(user)
    await db_session.flush()
    if branch_id is not None:
        # THE MEMBERSHIP IS THE POINT. Under the strict branch world a user holds exactly the branches a
        # test grants, so a seed that creates the user and no membership measures E-AUTH-006 rather than
        # the thing the test is about.
        db_session.add(UserBranch(user_id=user.id, branch_id=branch_id))
    await db_session.commit()
    return user, password


async def _login(client: httpx.AsyncClient, username: str, password: str) -> str:
    r = await client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["data"]["csrf_token"]


async def _seed_med_with_ingredient(
    db_session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    name: str,
    ingredient_id: str,
    ingredient_name: str,
) -> tuple[Medication, MedicationPackaging]:
    existing_ing = (
        await db_session.execute(
            select(DdiIngredient).where(DdiIngredient.ingredient_id == ingredient_id)
        )
    ).scalar_one_or_none()
    if existing_ing is None:
        db_session.add(
            DdiIngredient(
                ingredient_id=ingredient_id,
                name=ingredient_name,
                identity_status="rxnorm_observed",
            )
        )
        await db_session.flush()

    med = Medication(trade_name=f"{name} {uuid.uuid4().hex[:6]}", is_active=True)
    db_session.add(med)
    await db_session.flush()

    box_unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES (:name) "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar = EXCLUDED.name_ar "
                "RETURNING id"
            ).bindparams(name="علبة")
        )
    ).scalar_one()

    pkg = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=box_unit_id,
        name_ar="علبة",
        qty_in_parent=None,
        selling_price=Decimal("50.00"),
        is_default_sale=True,
    )
    db_session.add(pkg)
    db_session.add(
        MedicationIngredient(
            medication_id=med.id,
            ingredient_id=ingredient_id,
            # A reviewed mapping, which from 20261216000100 can only be one a
            # pharmacist made: the database refuses 'reviewed' from any other
            # source, so a fixture that wants one has to stand in for the person.
            mapping_status="reviewed",
            mapping_source="manual_pharmacist_review",
        )
    )
    db_session.add(
        MedicationBatch(
            branch_id=branch_id,
            medication_id=med.id,
            batch_number=f"B-{uuid.uuid4().hex[:6]}",
            expiry_date=dt.date.fromisoformat(FUTURE),
            quantity=Decimal("100.000"),
            purchase_price=Decimal("25.00"),
            status="active",
        )
    )
    await db_session.commit()
    return med, pkg


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.mark.asyncio
async def test_ddi_sale_requires_ack_and_consumes_token_once(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "ddi_dataset_dir", DATASET_DIR)
    monkeypatch.setattr(get_settings(), "ddi_test_mode", False)

    user, password = await _seed_user(db_session, "pharmacist", branch.id)
    csrf = await _login(client, user.username, password)
    # A sale belongs to an open drawer (17 Dec); this user's, on this branch.
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, user, branch.id)
    headers = {"X-CSRF-Token": csrf}

    # Moderate pair: Metformin (ing_rxcui_6809) + Topiramate (ing_rxcui_38404)
    med1, pkg1 = await _seed_med_with_ingredient(
        db_session,
        branch_id=branch.id,
        name="Glucophage",
        ingredient_id="ing_rxcui_6809",
        ingredient_name="metformin",
    )
    med2, pkg2 = await _seed_med_with_ingredient(
        db_session,
        branch_id=branch.id,
        name="Topamax",
        ingredient_id="ing_rxcui_38404",
        ingredient_name="topiramate",
    )

    basket = [
        {"medication_id": str(med1.id), "packaging_id": str(pkg1.id), "quantity": "1"},
        {"medication_id": str(med2.id), "packaging_id": str(pkg2.id), "quantity": "1"},
    ]

    # 1. Sale without ack token -> E-DDI-001
    r_no_ack = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"test-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": basket,
            "payment_method": "cash",
            "tendered": "100",
        },
    )
    assert r_no_ack.status_code == 409
    assert r_no_ack.json()["error"]["code"] == "E-DDI-001"

    # 2. Pre-check -> returns moderate alert + check_hash
    r_chk = await client.post(
        "/api/v1/pos/ddi-check",
        headers=headers,
        json={"branch_id": str(branch.id), "basket_items": basket},
    )
    assert r_chk.status_code == 200
    chk_data = r_chk.json()["data"]
    assert len(chk_data["alerts"]) == 1
    assert chk_data["alerts"][0]["severity"] == "moderate"

    # 3. Fast ack -> issues single-use token
    r_ack = await client.post(
        "/api/v1/pos/ddi-ack",
        headers=headers,
        json={
            "branch_id": str(branch.id),
            "fingerprint_kind": "full_check",
            "fingerprint": chk_data["check_hash"],
            "kind": "alerts_ack",
            "highest_severity": "moderate",
            "decisions": [
                {
                    "interaction_id": chk_data["alerts"][0]["interaction_id"],
                    "severity": "moderate",
                }
            ],
            "dataset_version": chk_data["dataset_version"],
        },
    )
    assert r_ack.status_code == 200
    token = r_ack.json()["data"]["token"]

    # 4. Mutated basket -> E-DDI-002 (and token NOT consumed on rollback)
    mutated_basket = [
        {"medication_id": str(med1.id), "packaging_id": str(pkg1.id), "quantity": "2"},
        {"medication_id": str(med2.id), "packaging_id": str(pkg2.id), "quantity": "1"},
    ]
    r_mut = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"test-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": mutated_basket,
            "payment_method": "cash",
            "tendered": "200",
            "ddi_ack_token": token,
        },
    )
    assert r_mut.status_code == 409
    assert r_mut.json()["error"]["code"] == "E-DDI-002"

    # 5. Original basket with same token -> 200 OK & token consumed
    r_sale = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"test-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": basket,
            "payment_method": "cash",
            "tendered": "100",
            "ddi_ack_token": token,
        },
    )
    assert r_sale.status_code == 200, r_sale.text

    # 6. Reusing consumed token -> E-DDI-006
    r_reuse = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"test-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": basket,
            "payment_method": "cash",
            "tendered": "100",
            "ddi_ack_token": token,
        },
    )
    assert r_reuse.status_code == 409
    assert r_reuse.json()["error"]["code"] == "E-DDI-006"


@pytest.mark.asyncio
async def test_ddi_high_severity_requires_reauth_and_writes_audit(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "ddi_dataset_dir", DATASET_DIR)
    monkeypatch.setattr(get_settings(), "ddi_test_mode", False)

    user, password = await _seed_user(db_session, "pharmacist", branch.id)
    csrf = await _login(client, user.username, password)
    # A sale belongs to an open drawer (17 Dec); this user's, on this branch.
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, user, branch.id)
    headers = {"X-CSRF-Token": csrf}

    # High pair: Bisoprolol (ing_rxcui_19484) + Albuterol (ing_rxcui_435)
    med1, pkg1 = await _seed_med_with_ingredient(
        db_session,
        branch_id=branch.id,
        name="Concor",
        ingredient_id="ing_rxcui_19484",
        ingredient_name="bisoprolol",
    )
    med2, pkg2 = await _seed_med_with_ingredient(
        db_session,
        branch_id=branch.id,
        name="Ventolin",
        ingredient_id="ing_rxcui_435",
        ingredient_name="albuterol",
    )
    basket = [
        {"medication_id": str(med1.id), "packaging_id": str(pkg1.id), "quantity": "1"},
        {"medication_id": str(med2.id), "packaging_id": str(pkg2.id), "quantity": "1"},
    ]

    r_chk = await client.post(
        "/api/v1/pos/ddi-check",
        headers=headers,
        json={"branch_id": str(branch.id), "basket_items": basket},
    )
    assert r_chk.status_code == 200
    chk_data = r_chk.json()["data"]
    assert chk_data["alerts"][0]["severity"] == "high"

    # Fast ack rejected for high severity -> 403 E-DDI-003
    r_fast = await client.post(
        "/api/v1/pos/ddi-ack",
        headers=headers,
        json={
            "branch_id": str(branch.id),
            "fingerprint_kind": "full_check",
            "fingerprint": chk_data["check_hash"],
            "kind": "alerts_ack",
            "highest_severity": "high",
            "decisions": [],
        },
    )
    assert r_fast.status_code == 403
    assert r_fast.json()["error"]["code"] == "E-DDI-003"

    # Wrong password on re-verify -> 401 E-DDI-005
    decision = {
        "interaction_id": chk_data["alerts"][0]["interaction_id"],
        "reason_code": "benefit_outweighs_risk",
    }
    r_bad = await client.post(
        "/api/v1/auth/re-verify",
        headers=headers,
        json={
            "branch_id": str(branch.id),
            "password": "wrong-password",
            "fingerprint_kind": "full_check",
            "fingerprint": chk_data["check_hash"],
            "decisions": [decision],
        },
    )
    assert r_bad.status_code == 401
    assert r_bad.json()["error"]["code"] == "E-DDI-005"

    # Valid re-verify -> token issued -> sale completes
    r_ok = await client.post(
        "/api/v1/auth/re-verify",
        headers=headers,
        json={
            "branch_id": str(branch.id),
            "password": password,
            "fingerprint_kind": "full_check",
            "fingerprint": chk_data["check_hash"],
            "decisions": [decision],
            "dataset_version": chk_data["dataset_version"],
        },
    )
    assert r_ok.status_code == 200
    token = r_ok.json()["data"]["token"]

    r_sale = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"test-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": basket,
            "payment_method": "cash",
            "tendered": "100",
            "ddi_ack_token": token,
        },
    )
    assert r_sale.status_code == 200, r_sale.text

    audit_events = {
        row.event_type
        for row in (
            await db_session.execute(select(DdiAuditLog).where(DdiAuditLog.branch_id == branch.id))
        )
        .scalars()
        .all()
    }
    assert {
        "DDI_ALERTS_SHOWN",
        "DDI_REAUTH_FAILED",
        "DDI_DECISION_RECORDED",
        "DDI_ACK_ISSUED",
    } <= audit_events

    token_row = (
        await db_session.execute(
            select(DdiAckToken).where(DdiAckToken.fingerprint == chk_data["check_hash"])
        )
    ).scalar_one()
    assert token_row.consumed_at is not None
    assert str(token_row.consumed_invoice_id) == r_sale.json()["data"]["invoice_id"]


@pytest.mark.asyncio
async def test_import_backfill_and_manual_ingredient_linking_resolve_ddi(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pharmaos_api.services import catalog_io_service, ddi_service

    monkeypatch.setattr(get_settings(), "ddi_dataset_dir", DATASET_DIR)
    monkeypatch.setattr(get_settings(), "ddi_test_mode", False)

    admin, password = await _seed_user(db_session, "super_admin", branch.id)
    csrf = await _login(client, admin.username, password)
    # A sale belongs to an open drawer (17 Dec); this user's, on this branch.
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, admin, branch.id)
    headers = {"X-CSRF-Token": csrf}

    # 1. Import bisoprolol + salbutamol via catalog import — must auto-link DDI ingredients.
    # The two Arabic names carry a run-unique suffix: this test used to create rows with fixed
    # names and then count every medication holding those names, so it passed on a fresh database
    # and failed on the second run against the same one. Same assertion, scoped to this run.
    suffix = uuid.uuid4().hex[:6]
    ar_bisoprolol = f"بيسو تيست {suffix}"
    ar_salbutamol = f"سالبو تيست {suffix}"
    import_report = await catalog_io_service.import_catalog(
        db_session,
        actor=admin,
        branch_id=branch.id,
        dry_run=False,
        rows=[
            {
                "trade_name_en": f"BisoproTest {uuid.uuid4().hex[:6]}",
                "trade_name_ar": ar_bisoprolol,
                "scientific_name": "Bisoprolol Fumarate",
                "price_egp": "50.00",
            },
            {
                "trade_name_en": f"SalbuTest {uuid.uuid4().hex[:6]}",
                "trade_name_ar": ar_salbutamol,
                "scientific_name": "Salbutamol",
                "price_egp": "40.00",
            },
        ],
    )
    # The ddi-check below runs in the request's own transaction; an import that was
    # only flushed is invisible to it, and the check would answer check_completed
    # False about medications that do exist. Services no longer commit.
    await db_session.commit()
    assert import_report["aborted"] is False
    assert import_report["created"] == 2

    meds = (
        (
            await db_session.execute(
                select(Medication).where(
                    Medication.trade_name_ar.in_([ar_bisoprolol, ar_salbutamol]),
                    Medication.is_deleted.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(meds) == 2

    r_chk = await client.post(
        "/api/v1/pos/ddi-check",
        headers=headers,
        json={
            "branch_id": str(branch.id),
            "medication_ids": [str(m.id) for m in meds],
        },
    )
    assert r_chk.status_code == 200, r_chk.text
    chk_data = r_chk.json()["data"]
    assert chk_data["check_completed"] is True
    assert chk_data["status"] == "interaction_warning"
    assert chk_data["unidentified"] == []
    assert len(chk_data["alerts"]) == 1
    assert chk_data["alerts"][0]["ingredient_a_name"] == "bisoprolol"
    assert chk_data["alerts"][0]["ingredient_b_name"] == "albuterol"

    # 2. Unmapped medication shows readable name in unidentified, then manual linking fixes it.
    unmapped = Medication(
        trade_name=f"MysteryMed {uuid.uuid4().hex[:6]}",
        trade_name_ar="دواء غير مربوط",
        is_active=True,
    )
    db_session.add(unmapped)
    await db_session.commit()

    r_unmapped = await client.post(
        "/api/v1/pos/ddi-check",
        headers=headers,
        json={"branch_id": str(branch.id), "medication_ids": [str(unmapped.id)]},
    )
    assert r_unmapped.status_code == 200
    unmapped_data = r_unmapped.json()["data"]
    assert unmapped_data["status"] == "check_failed_or_incomplete"
    assert unmapped_data["unidentified"][0]["name"] == "دواء غير مربوط"

    r_search = await client.get("/api/v1/catalog/ddi-ingredients?search=bisoprolol")
    assert r_search.status_code == 200
    assert any(item["ingredient_id"] == "ing_rxcui_19484" for item in r_search.json()["data"])

    r_put = await client.put(
        f"/api/v1/medications/{unmapped.id}/ingredients",
        headers=headers,
        json={"ingredient_ids": ["ing_rxcui_19484"]},
    )
    assert r_put.status_code == 200, r_put.text
    assert r_put.json()["data"][0]["ingredient_id"] == "ing_rxcui_19484"

    r_detail = await client.get(f"/api/v1/medications/{unmapped.id}")
    assert r_detail.status_code == 200
    assert r_detail.json()["data"]["ingredients"][0]["ingredient_id"] == "ing_rxcui_19484"

    # 3. Boot backfill heals pre-existing unmapped medications with scientific_name.
    legacy_med = Medication(
        trade_name=f"LegacyAlbuterol {uuid.uuid4().hex[:6]}",
        scientific_name="Salbutamol",
        is_active=True,
    )
    db_session.add(legacy_med)
    await db_session.commit()

    summary = await ddi_service.backfill_ddi_catalog_and_mappings(db_session)
    # Same reason as the import above: the next ddi-check is a request, and the
    # mappings it needs exist only if they are committed.
    await db_session.commit()
    assert summary["mappings_created"] >= 1

    r_after = await client.post(
        "/api/v1/pos/ddi-check",
        headers=headers,
        json={
            "branch_id": str(branch.id),
            "medication_ids": [str(unmapped.id), str(legacy_med.id)],
        },
    )
    assert r_after.status_code == 200
    after_data = r_after.json()["data"]
    assert after_data["check_completed"] is True
    assert after_data["status"] == "interaction_warning"
    assert len(after_data["alerts"]) == 1


@pytest.mark.asyncio
async def test_a_manifest_with_a_byte_order_mark_still_loads(tmp_path: Path) -> None:
    """The shipped manifest carried a BOM and the reader refused it.

    The installer wrote resources\\ddi\\manifest.json through Windows PowerShell's
    `Set-Content -Encoding UTF8`, which prefixes a byte-order mark. json.loads
    rejects a BOM, the DDI check runs inside every sale, and run 49296640735
    answered 500 "Unexpected error." to the first sale on a fresh install.
    """
    from pharmaos_api.services.ddi_service import DdiDataset

    dataset = tmp_path / "ddi_runtime"
    shutil.copytree(DATASET_DIR, dataset)
    manifest = dataset / "manifest.json"
    manifest.write_bytes(b"\xef\xbb\xbf" + manifest.read_bytes())
    assert manifest.read_bytes()[:3] == b"\xef\xbb\xbf"

    loaded = DdiDataset.load(dataset)
    assert loaded.dataset_id


@pytest.mark.asyncio
async def test_a_sale_completes_against_a_manifest_with_a_bom(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The sale the rehearsal makes, through the endpoint it calls, with the BOM.

    Asserted at the till and not at the import: the response and the arithmetic a
    cashier checks. Every other test leaves ddi_dataset_dir empty, so the DDI check
    takes its "not configured" branch and no test has ever read a manifest from the
    installed layout - which is the hole this defect sat in.
    """
    dataset = tmp_path / "ddi_runtime"
    shutil.copytree(DATASET_DIR, dataset)
    manifest = dataset / "manifest.json"
    manifest.write_bytes(b"\xef\xbb\xbf" + manifest.read_bytes())

    monkeypatch.setattr(get_settings(), "ddi_dataset_dir", str(dataset))
    monkeypatch.setattr(get_settings(), "ddi_test_mode", False)

    user, password = await _seed_user(db_session, "pharmacist", branch.id)
    csrf = await _login(client, user.username, password)
    # A sale belongs to an open drawer (17 Dec); this user's, on this branch.
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, user, branch.id)
    headers = {"X-CSRF-Token": csrf}

    med, pkg = await _seed_med_with_ingredient(
        db_session,
        branch_id=branch.id,
        name="Paracetamol",
        ingredient_id="ing_rxcui_161",
        ingredient_name="acetaminophen",
    )

    response = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"test-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": [{"medication_id": str(med.id), "packaging_id": str(pkg.id), "quantity": "2"}],
            "payment_method": "cash",
            "tendered": "100",
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert Decimal(str(data["total"])) == Decimal("100.00")
    assert data["invoice_number"]


@pytest.mark.asyncio
async def test_an_unhandled_error_carries_an_id_that_is_in_the_log(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A 500 the pharmacist cannot describe is its own defect.

    The response keeps its generic message and leaks nothing, and the one thing it
    adds - an incident id - is the same string the log line carries, so the counter
    and the log can be joined.
    """
    user, password = await _seed_user(db_session, "pharmacist", branch.id)

    med, pkg = await _seed_med_with_ingredient(
        db_session,
        branch_id=branch.id,
        name="Ibuprofen",
        ingredient_id="ing_rxcui_5640",
        ingredient_name="ibuprofen",
    )

    def _boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("rehearsal: forced failure inside the sale")

    monkeypatch.setattr("pharmaos_api.services.ddi_service.check_basket", _boom)

    # A client that returns the response instead of re-raising: the fixture's
    # transport raises an unhandled exception out of the request, which is right for
    # every other test and hides the handler under test here.
    from pharmaos_api.main import create_app

    app = create_app(license_scheduler=False)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as raw:
        csrf = await _login(raw, user.username, password)
        from tests.drawer_support import open_drawer

        await open_drawer(db_session, user, branch.id)
        raw_headers = {"X-CSRF-Token": csrf}
        with caplog.at_level(logging.ERROR):
            response = await raw.post(
                "/api/v1/pos/sale",
                headers={**raw_headers, "Idempotency-Key": f"test-{uuid.uuid4().hex}"},
                json={
                    "branch_id": str(branch.id),
                    "lines": [
                        {"medication_id": str(med.id), "packaging_id": str(pkg.id), "quantity": "1"}
                    ],
                    "payment_method": "cash",
                    "tendered": "100",
                },
            )

    assert response.status_code == 500, response.text
    body = response.json()["error"]
    assert body["code"] == "E-SYS-001"
    assert body["message"] == "Unexpected error."
    incident_id = body["details"]["incident_id"]
    assert len(incident_id) == 12
    assert incident_id in caplog.text
    # Nothing about the internals travels with it.
    assert "RuntimeError" not in response.text
    assert "forced failure" not in response.text


async def _ddi_rejection_rows() -> int:
    """`DDI_ACK_REJECTED` rows as PostgreSQL holds them, on a connection of its own."""
    from pharmaos_api.db import get_session_factory

    async with get_session_factory()() as fresh:
        return int(
            (
                await fresh.execute(
                    text("SELECT count(*) FROM ddi_audit_log WHERE event_type = 'DDI_ACK_REJECTED'")
                )
            ).scalar_one()
        )


@pytest.mark.asyncio
async def test_a_refused_ack_leaves_the_refusal_on_the_record(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both ACK refusals are written before the 409, so both have to outlive it.

    `record_ddi_audit` has had `survives_failure` for exactly this since the four
    re-auth events were made to use it; the two ACK refusals were left on the request's
    session, so the row that says "this sale was stopped for an unacknowledged
    interaction" was rolled back by the very 409 it describes. A pharmacist reviewing a
    refused sale afterwards found nothing at all.

    Counted through a second connection, before and after each refusal.
    """
    monkeypatch.setattr(get_settings(), "ddi_dataset_dir", DATASET_DIR)
    monkeypatch.setattr(get_settings(), "ddi_test_mode", False)

    user, password = await _seed_user(db_session, "pharmacist")
    # Strict branch world (the suite default since 22 Dec): a user holds exactly the
    # branches a test grants, so this pharmacist needs the branch the sale is on.
    await db_session.execute(
        text(
            "INSERT INTO user_branches (user_id, branch_id) VALUES (:u, :b)"
            " ON CONFLICT (user_id, branch_id) DO NOTHING"
        ).bindparams(u=user.id, b=branch.id)
    )
    await db_session.commit()
    csrf = await _login(client, user.username, password)
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, user, branch.id)
    headers = {"X-CSRF-Token": csrf}

    med1, pkg1 = await _seed_med_with_ingredient(
        db_session,
        branch_id=branch.id,
        name="Glucophage",
        ingredient_id="ing_rxcui_6809",
        ingredient_name="metformin",
    )
    med2, pkg2 = await _seed_med_with_ingredient(
        db_session,
        branch_id=branch.id,
        name="Topamax",
        ingredient_id="ing_rxcui_38404",
        ingredient_name="topiramate",
    )
    basket = [
        {"medication_id": str(med1.id), "packaging_id": str(pkg1.id), "quantity": "1"},
        {"medication_id": str(med2.id), "packaging_id": str(pkg2.id), "quantity": "1"},
    ]
    sale_body = {
        "branch_id": str(branch.id),
        "lines": basket,
        "payment_method": "cash",
        "tendered": "100",
    }

    before = await _ddi_rejection_rows()
    missing = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"test-{uuid.uuid4().hex}"},
        json=sale_body,
    )
    assert missing.status_code == 409, missing.text
    assert missing.json()["error"]["code"] == "E-DDI-001"
    assert (
        await _ddi_rejection_rows() == before + 1
    ), "the missing-token refusal was not recorded: its row rolled back with the 409"

    # A token that does not exist, is expired or was already consumed: the second
    # refusal, same audit event, a different reason.
    before = await _ddi_rejection_rows()
    bogus = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"test-{uuid.uuid4().hex}"},
        json={**sale_body, "ddi_ack_token": "not-a-real-token"},
    )
    assert bogus.status_code == 409, bogus.text
    assert bogus.json()["error"]["code"] == "E-DDI-006"
    assert (
        await _ddi_rejection_rows() == before + 1
    ), "the invalid-token refusal was not recorded: its row rolled back with the 409"
