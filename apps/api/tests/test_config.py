"""Branch & settings management (P1-M4): settings upsert, branch update,
settings.changed audit, the view/edit permission tiers, CSRF, and validation.
End-to-end over HTTP."""

import uuid
from decimal import Decimal

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Role, Settings, User, UserBranch
from pharmaos_api.routers.config import SettingsIn
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import config_service


def test_settings_tax_registration_number_allows_blank_or_exactly_nine_digits() -> None:
    for value in (None, "", "   "):
        settings = SettingsIn(pharmacy_name="صيدلية النور", tax_registration_no=value)
        assert settings.tax_registration_no is None

    settings = SettingsIn(pharmacy_name="صيدلية النور", tax_registration_no="123456789")
    assert settings.tax_registration_no == "123456789"
    arabic_digits = SettingsIn(pharmacy_name="صيدلية النور", tax_registration_no="١٢٣٤٥٦٧٨٩")
    assert arabic_digits.tax_registration_no == "123456789"
    mixed_digits = SettingsIn(pharmacy_name="صيدلية النور", tax_registration_no="12345٦٧٨٩")
    assert mixed_digits.tax_registration_no == "123456789"


@pytest.mark.parametrize(
    "value",
    ("12345678", "1234567890", "123-456-789", "12 3456789"),
)
def test_settings_tax_registration_number_rejects_non_nine_digit_values(value: str) -> None:
    with pytest.raises(ValidationError) as exc:
        SettingsIn(pharmacy_name="صيدلية النور", tax_registration_no=value)
    assert exc.value.errors()[0]["type"] == "tax_registration_format"


def test_eta_enrollment_preconditions_name_missing_rin_and_qr() -> None:
    from pharmaos_api.errors import ApiError

    with pytest.raises(ApiError) as rin:
        config_service.require_eta_enrollment_fields(tax_registration_no=None, show_qr_code=True)
    assert rin.value.code == "E-VAL-003"

    with pytest.raises(ApiError) as qr:
        config_service.require_eta_enrollment_fields(
            tax_registration_no="123456789", show_qr_code=False
        )
    assert qr.value.code == "E-VAL-004"


def test_enrollment_fails_closed_on_incomplete_provisioning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from pharmaos_api import config as app_config
    from pharmaos_api.errors import ApiError
    from pharmaos_api.security import keystore
    from pharmaos_api.services import compliance
    from pharmaos_api.services.compliance import ereceipt_service, eta_adapter

    app_settings = object()
    calls: dict[str, object] = {}

    def checklist(settings: object, *, read_secret) -> dict[str, object]:
        calls["settings"] = settings
        calls["read_secret"] = read_secret
        return {"complete": False, "missing": ["setting eta_api_url (env ETA_API_URL)"]}

    def seller_block_missing(settings: object, *, device_serial: str | None) -> list[str]:
        calls["seller_settings"] = settings
        calls["device_serial"] = device_serial
        return ["eta_address_street (seller.branchAddress.street)"]

    monkeypatch.setattr(app_config, "get_settings", lambda: app_settings)
    monkeypatch.setattr(keystore, "get_secret", lambda _name: None)
    monkeypatch.setattr(
        compliance,
        "eta_provisioning",
        SimpleNamespace(checklist=checklist),
        raising=False,
    )
    monkeypatch.setattr(eta_adapter, "seller_block_missing", seller_block_missing, raising=False)
    monkeypatch.setattr(ereceipt_service, "installation_device_id", lambda: "HWID-1")

    with pytest.raises(ApiError) as exc:
        config_service.require_eta_submission_available(
            SimpleNamespace(pharmacy_name="Cedar Pharmacy"),
            country_code="EG",
            branch_name="Cedar Pharmacy",
        )
    assert exc.value.code == "E-VAL-005"
    assert exc.value.message.endswith(
        "Missing: setting eta_api_url (env ETA_API_URL); "
        "seller block, branch Cedar Pharmacy: eta_address_street (seller.branchAddress.street)"
    )
    assert calls["settings"] is app_settings
    assert calls["read_secret"] is keystore.get_secret
    assert calls["device_serial"] == "HWID-1"


async def _seed_user(db_session: AsyncSession, role_code: str, branch_id: uuid.UUID) -> str:
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    username = f"{role_code}_{uuid.uuid4().hex[:8]}"
    user = User(
        username=username,
        full_name=f"مستخدم {role_code}",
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


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    """The branch the seeded users belong to: a seed cannot create a user without one."""
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _login(client: httpx.AsyncClient, username: str) -> str:
    r = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "T3st@user!"}
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]["csrf_token"]


async def _branch_id(db_session: AsyncSession) -> str:
    branch = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(branch)
    await db_session.commit()
    return str(branch.id)


@pytest.fixture
async def admin(client: httpx.AsyncClient, db_session: AsyncSession, branch):
    username = await _seed_user(db_session, "super_admin", branch.id)
    csrf = await _login(client, username)
    return client, csrf


async def test_a_field_sent_as_null_is_cleared_and_reads_back_empty(
    admin, db_session: AsyncSession
):
    """A manager can empty a field the form already filled in.

    `upsert_settings` skipped None, so a value could be overwritten and never removed:
    the settings screen could not clear the address, the logo or a seller-block field,
    and no screen-side change could fix it because the server declined to write the
    clear. A null in the body is that instruction, and it has to survive to the row.
    """
    client, csrf = admin
    bid = await _branch_id(db_session)

    stored = await client.put(
        f"/api/v1/branches/{bid}/settings",
        headers={"X-CSRF-Token": csrf},
        json={
            "pharmacy_name": "صيدلية النور",
            "address": "شارع الجمهورية 12",
            "license_number": "LIC-123",
        },
    )
    assert stored.status_code == 200, stored.text
    assert stored.json()["data"]["address"] == "شارع الجمهورية 12"

    cleared = await client.put(
        f"/api/v1/branches/{bid}/settings",
        headers={"X-CSRF-Token": csrf},
        json={"pharmacy_name": "صيدلية النور", "address": None},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"]["address"] is None

    # Read back from the API, not from the response it just built: an empty string would
    # read as filled in to every check that asks `if value`, so the row must hold NULL.
    read = await client.get(f"/api/v1/branches/{bid}/settings")
    assert read.status_code == 200, read.text
    assert read.json()["data"]["address"] is None
    assert read.json()["data"]["license_number"] == "LIC-123"

    row = (
        await db_session.execute(
            text("SELECT address FROM settings WHERE branch_id = CAST(:b AS uuid)").bindparams(
                b=bid
            )
        )
    ).scalar_one()
    assert row is None


async def test_a_field_the_put_does_not_mention_is_left_alone(admin, db_session: AsyncSession):
    """The other half of the same distinction: absent is not null.

    A partial update that mentions one field must not touch the rest. Before the request
    carried only what it sent, an omitted switch was rewritten to its default and an
    omitted text field was skipped - the same omission meant two different things
    depending on the field's type, which is how a settings save could quietly switch the
    QR code off.
    """
    client, csrf = admin
    bid = await _branch_id(db_session)

    stored = await client.put(
        f"/api/v1/branches/{bid}/settings",
        headers={"X-CSRF-Token": csrf},
        json={
            "pharmacy_name": "صيدلية النور",
            "license_number": "LIC-123",
            "show_qr_code": True,
            "paper_size": "A4",
            "max_discount_percent": "10.00",
        },
    )
    assert stored.status_code == 200, stored.text

    partial = await client.put(
        f"/api/v1/branches/{bid}/settings",
        headers={"X-CSRF-Token": csrf},
        json={"pharmacy_name": "صيدلية النور", "thank_you_message": "شكراً"},
    )
    assert partial.status_code == 200, partial.text
    data = partial.json()["data"]
    assert data["thank_you_message"] == "شكراً"
    assert data["license_number"] == "LIC-123"
    assert data["show_qr_code"] is True
    assert data["paper_size"] == "A4"
    assert data["max_discount_percent"] == 10.0


async def test_clearing_a_field_that_cannot_hold_null_is_refused_by_name(
    admin, db_session: AsyncSession
):
    """The request model refuses a null for a required field before it reaches the row.

    A 422 naming the field is the answer; a database error would be a 500 a manager reads
    as "the till is broken".
    """
    client, csrf = admin
    bid = await _branch_id(db_session)
    created = await client.put(
        f"/api/v1/branches/{bid}/settings",
        headers={"X-CSRF-Token": csrf},
        json={"pharmacy_name": "صيدلية النور"},
    )
    assert created.status_code == 200, created.text

    refused = await client.put(
        f"/api/v1/branches/{bid}/settings",
        headers={"X-CSRF-Token": csrf},
        json={"pharmacy_name": None},
    )
    assert refused.status_code == 422, refused.text

    kept = await client.get(f"/api/v1/branches/{bid}/settings")
    assert kept.json()["data"]["pharmacy_name"] == "صيدلية النور"


async def test_settings_upsert_creates_then_updates_and_audits(admin, db_session: AsyncSession):
    client, csrf = admin
    bid = await _branch_id(db_session)

    # create
    r = await client.put(
        f"/api/v1/branches/{bid}/settings",
        headers={"X-CSRF-Token": csrf},
        json={
            "pharmacy_name": "صيدلية النور",
            "license_number": "LIC-123",
            "paper_size": "80mm",
            "show_qr_code": True,
            "max_discount_percent": "10.00",
        },
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["pharmacy_name"] == "صيدلية النور"
    assert data["show_qr_code"] is True
    assert data["eta_enrolled"] is False
    assert data["max_discount_percent"] == 10.0  # a rate is a number on the wire

    # update (same branch -> upsert updates the same row)
    r2 = await client.put(
        f"/api/v1/branches/{bid}/settings",
        headers={"X-CSRF-Token": csrf},
        json={"pharmacy_name": "صيدلية النور", "thank_you_message": "شكراً", "paper_size": "A4"},
    )
    assert r2.status_code == 200
    assert r2.json()["data"]["paper_size"] == "A4"

    # exactly one settings row for the branch (upsert, not insert-twice)
    count = (
        await db_session.execute(
            text("SELECT COUNT(*) FROM settings WHERE branch_id = CAST(:b AS uuid)").bindparams(
                b=bid
            )
        )
    ).scalar_one()
    assert count == 1

    audits = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM audit_logs WHERE action='settings.changed' "
                "AND entity_type='settings'"
            )
        )
    ).scalar_one()
    assert audits >= 2  # create + update


async def test_eta_enrollment_save_refuses_blank_rin_with_specific_message(
    admin, db_session: AsyncSession
) -> None:
    client, csrf = admin
    bid = await _branch_id(db_session)
    response = await client.put(
        f"/api/v1/branches/{bid}/settings",
        headers={"X-CSRF-Token": csrf},
        json={
            "pharmacy_name": "صيدلية النور",
            "tax_registration_no": "",
            "eta_enrolled": True,
            "show_qr_code": True,
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "E-VAL-003"
    assert "9 digits" in response.json()["error"]["message"]


async def test_eta_enrollment_save_refuses_qr_off_with_specific_message(
    admin, db_session: AsyncSession
) -> None:
    client, csrf = admin
    bid = await _branch_id(db_session)
    response = await client.put(
        f"/api/v1/branches/{bid}/settings",
        headers={"X-CSRF-Token": csrf},
        json={
            "pharmacy_name": "صيدلية النور",
            "tax_registration_no": "123456789",
            "eta_enrolled": True,
            "show_qr_code": False,
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "E-VAL-004"
    assert "QR" in response.json()["error"]["message"]


async def test_eta_enrollment_save_refuses_until_the_seller_block_is_complete(
    admin, db_session: AsyncSession
) -> None:
    """Enrolling is refused while the branch has not filled in what ETA's receipt needs.

    The refusal must say WHICH field is missing in both names an operator meets: the settings
    column they can fill in, and the ETA field it feeds. It must also say which branch it is
    about, because a pharmacy with two branches has two of everything.

    Asserted as substance, not as a sentence: the wording is allowed to improve, and a test that
    pins it gets rewritten to fit the code instead of the other way round.
    """
    client, csrf = admin
    bid = await _branch_id(db_session)
    branch = (
        await db_session.execute(select(Branch).where(Branch.id == uuid.UUID(bid)))
    ).scalar_one()
    response = await client.put(
        f"/api/v1/branches/{bid}/settings",
        headers={"X-CSRF-Token": csrf},
        json={
            "pharmacy_name": "صيدلية النور",
            "tax_registration_no": "123456789",
            "eta_enrolled": True,
            "show_qr_code": True,
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "E-VAL-005"
    message = response.json()["error"]["message"]
    assert "eta_address_building_number" in message, message  # the column to fill in
    assert "branchAddress.buildingNumber" in message, message  # the ETA field it feeds
    assert branch.name in message or str(branch.id) in message, message  # which branch


async def test_country_profile_update_revalidates_every_active_enrollment(
    admin, db_session: AsyncSession
) -> None:
    client, csrf = admin
    bid = await _branch_id(db_session)
    branch = (
        await db_session.execute(select(Branch).where(Branch.id == uuid.UUID(bid)))
    ).scalar_one()
    settings = Settings(
        branch_id=branch.id,
        pharmacy_name="صيدلية النور",
        tax_registration_no=None,
        eta_enrolled=True,
        show_qr_code=True,
    )
    db_session.add(settings)
    await db_session.commit()
    profile_response = await client.get(f"/api/v1/branches/{bid}/tax-profile")
    profile_id = profile_response.json()["data"]["id"]
    response = await client.patch(
        f"/api/v1/tax-profiles/{profile_id}",
        headers={"X-CSRF-Token": csrf},
        json={"name": "VAT update", "vat_rate": "14", "einvoice_system": "eta_ereceipt"},
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "E-VAL-003"


async def test_invalid_tax_registration_number_returns_specific_error_code(
    admin, db_session: AsyncSession
) -> None:
    client, csrf = admin
    bid = await _branch_id(db_session)
    response = await client.put(
        f"/api/v1/branches/{bid}/settings",
        headers={"X-CSRF-Token": csrf},
        json={"pharmacy_name": "صيدلية النور", "tax_registration_no": "123-456-789"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "E-VAL-003"
    assert any(
        detail["loc"][-1] == "tax_registration_no" and detail["type"] == "tax_registration_format"
        for detail in response.json()["error"]["details"]
    )
    assert "123-456-789" not in response.text


async def test_branch_update_validates_and_audits(admin, db_session: AsyncSession):
    client, csrf = admin
    bid = await _branch_id(db_session)

    # unknown currency rejected
    bad = await client.patch(
        f"/api/v1/branches/{bid}",
        headers={"X-CSRF-Token": csrf},
        json={"currency_code": "ZZZ"},
    )
    assert bad.status_code == 422

    ok = await client.patch(
        f"/api/v1/branches/{bid}",
        headers={"X-CSRF-Token": csrf},
        json={"name": "الفرع الرئيسي"},
    )
    assert ok.status_code == 200
    assert ok.json()["data"]["name"] == "الفرع الرئيسي"

    audited = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM audit_logs WHERE action='settings.changed' "
                "AND entity_type='branch' AND entity_id=CAST(:b AS uuid)"
            ).bindparams(b=bid)
        )
    ).scalar_one()
    assert audited == 1


async def test_paper_size_and_discount_validation(admin, db_session: AsyncSession):
    client, csrf = admin
    bid = await _branch_id(db_session)
    r = await client.put(
        f"/api/v1/branches/{bid}/settings",
        headers={"X-CSRF-Token": csrf},
        json={"pharmacy_name": "x", "paper_size": "A3"},  # invalid
    )
    assert r.status_code == 422
    r2 = await client.put(
        f"/api/v1/branches/{bid}/settings",
        headers={"X-CSRF-Token": csrf},
        json={"pharmacy_name": "x", "max_discount_percent": "150"},  # > 100
    )
    assert r2.status_code == 422


async def test_branch_manager_can_view_not_edit(
    client: httpx.AsyncClient, db_session: AsyncSession, branch
):
    # THE MANAGER'S OWN BRANCH. _branch_id() makes a second, unrelated branch, so this test used to
    # ask a manager to read settings for a branch they do not hold - and expected 200. Under the
    # strict branch world that is a cross-branch read, refused with E-AUTH-002, and the test would
    # have failed the moment isolation became real. The claim it is named for is about the role on
    # its own branch, which is what it now asks.
    bid = str(branch.id)
    manager = await _seed_user(db_session, "branch_manager", branch.id)
    csrf = await _login(client, manager)

    # view allowed (settings.view)
    assert (await client.get("/api/v1/branches")).status_code == 200
    assert (await client.get(f"/api/v1/branches/{bid}/settings")).status_code == 200

    # edit denied (settings.edit is super_admin only)
    r = await client.put(
        f"/api/v1/branches/{bid}/settings",
        headers={"X-CSRF-Token": csrf},
        json={"pharmacy_name": "x"},
    )
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "E-AUTH-002"


async def test_cashier_cannot_view_settings(
    client: httpx.AsyncClient, db_session: AsyncSession, branch
):
    cashier = await _seed_user(db_session, "cashier", branch.id)
    await _login(client, cashier)
    assert (await client.get("/api/v1/branches")).status_code == 403


async def test_settings_edit_requires_csrf(admin, db_session: AsyncSession):
    client, _csrf = admin
    bid = await _branch_id(db_session)
    r = await client.put(f"/api/v1/branches/{bid}/settings", json={"pharmacy_name": "x"})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "E-AUTH-004"


async def test_a_partial_tax_profile_update_keeps_the_fields_it_did_not_send(
    admin, db_session: AsyncSession
) -> None:
    """Renaming a profile must not clear its e-invoice system or its medicine VAT rate.

    The route used to hand the service `model_dump()`, so a body carrying only `name` and
    `vat_rate` arrived with both optionals as None - absent and null were the same thing -
    and the write loop set them to None. On a country with no enrolled branch the 422 guard
    never fires, so the clear went through silently: a rename stopped the branch issuing
    e-receipts and stopped it applying its medicine VAT rate.

    The profile is made here rather than taken from the seed, because the seeded countries
    carry enrolled branches from other tests and the guard would answer instead of the write
    path - the test would then prove the guard, which is the defect's accidental protection,
    and not the thing that was broken.
    """
    client, csrf = admin
    probe = uuid.uuid4()
    await db_session.execute(text("DELETE FROM countries WHERE code = 'QQ'"))
    await db_session.execute(
        text(
            "INSERT INTO tax_profiles (id, name, vat_rate, medicine_vat_rate, einvoice_system) "
            "VALUES (:id, 'Partial PATCH probe', 14, 5, 'eta_ereceipt')"
        ),
        {"id": probe},
    )
    await db_session.execute(
        text(
            "INSERT INTO countries (code, name_ar, default_currency, tax_profile_id) "
            "VALUES ('QQ', 'بلد الفحص', 'EGP', :id)"
        ),
        {"id": probe},
    )
    await db_session.commit()
    try:
        partial = await client.patch(
            f"/api/v1/tax-profiles/{probe}",
            headers={"X-CSRF-Token": csrf},
            json={"name": "Partial PATCH renamed", "vat_rate": "14"},
        )
        assert partial.status_code == 200, partial.text
        data = partial.json()["data"]
        assert data["name"] == "Partial PATCH renamed", data
        assert data["einvoice_system"] == "eta_ereceipt", data
        assert data["medicine_vat_rate"] == 5.0, data
    finally:
        await db_session.execute(text("DELETE FROM countries WHERE code = 'QQ'"))
        await db_session.execute(text("DELETE FROM tax_profiles WHERE id = :id"), {"id": probe})
        await db_session.commit()


async def test_a_name_only_update_of_an_enrolled_profile_is_not_refused_as_disenrolment(
    admin, db_session: AsyncSession
) -> None:
    """A rename must not read as "you are switching e-invoice off".

    With the full `model_dump()` the service read `einvoice_system = None` out of a body that
    never mentioned it, so `proposed_system != ETA_SYSTEM` and every rename of an enrolled
    profile was refused with E-VAL-006, "the country e-invoice system is not ETA e-receipt" -
    the code that means the caller is removing e-invoice. The edit may still fail, but only
    for a reason that is true: this branch has no nine-digit tax registration number, which
    is E-VAL-003 and names the column to fill in.
    """
    client, csrf = admin
    bid = await _branch_id(db_session)
    profile = (await client.get(f"/api/v1/branches/{bid}/tax-profile")).json()["data"]
    assert profile["einvoice_system"] == "eta_ereceipt", profile

    branch = (
        await db_session.execute(select(Branch).where(Branch.id == uuid.UUID(bid)))
    ).scalar_one()
    db_session.add(
        Settings(
            branch_id=branch.id,
            pharmacy_name="صيدلية النور",
            tax_registration_no=None,
            eta_enrolled=True,
            show_qr_code=True,
        )
    )
    await db_session.commit()

    response = await client.patch(
        f"/api/v1/tax-profiles/{profile['id']}",
        headers={"X-CSRF-Token": csrf},
        json={"name": "VAT renamed", "vat_rate": str(profile["vat_rate"])},
    )
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] != "E-VAL-006", error  # not a disenrolment
    assert error["code"] == "E-VAL-003", error  # the honest reason: no nine-digit tax number


async def test_a_profile_that_is_not_enrolled_for_e_invoicing_can_be_read_and_edited(
    admin, db_session: AsyncSession
) -> None:
    """NOT-YET-ENROLLED IS THE NORMAL STATE ON DAY ONE, and this API could not render it.

    `TaxProfileData` declared `einvoice_system: str` while the column is nullable and
    `TaxProfileIn` accepts `str | None`, so a profile with no enrolment answered 500
    (ResponseValidationError) on GET or PATCH instead of 200 with null. Enrolment needs EDA
    credentials and takes time, and the pharmacy has to run before that lands, so the product has
    to be able to show a profile with no system.

    The population is made here and not taken from the seed: the seeded rows carry
    einvoice_system='eta_ereceipt' even where a test calls them non-enrolled, and a fabricated
    value in a compliance field is exactly what kept this defect invisible. medicine_vat_rate is
    non-null at 5 so the null under test is the one that used to break the response.
    """
    client, csrf = admin
    probe = uuid.uuid4()
    await db_session.execute(text("DELETE FROM countries WHERE code = 'QZ'"))
    await db_session.execute(
        text(
            "INSERT INTO tax_profiles (id, name, vat_rate, medicine_vat_rate, einvoice_system) "
            "VALUES (:id, 'Unenrolled probe', 14, 5, NULL)"
        ),
        {"id": probe},
    )
    await db_session.commit()
    try:
        edited = await client.patch(
            f"/api/v1/tax-profiles/{probe}",
            headers={"X-CSRF-Token": csrf},
            json={"name": "Unenrolled renamed", "vat_rate": "14"},
        )
        assert edited.status_code == 200, edited.text
        data = edited.json()["data"]
        assert data["einvoice_system"] is None, data
        assert data["medicine_vat_rate"] == 5.0, data
        assert data["name"] == "Unenrolled renamed", data

        stored = (
            await db_session.execute(
                text("SELECT einvoice_system, medicine_vat_rate FROM tax_profiles WHERE id = :id"),
                {"id": probe},
            )
        ).one()
        assert stored[0] is None, "a partial edit wrote an enrolment the caller never sent"
        assert Decimal(str(stored[1])) == Decimal("5"), stored
    finally:
        await db_session.execute(text("DELETE FROM countries WHERE code = 'QZ'"))
        await db_session.execute(text("DELETE FROM tax_profiles WHERE id = :id"), {"id": probe})
        await db_session.commit()
