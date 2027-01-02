"""The ETA seller block can be typed in, validated, saved, and read back.

The defect this closes: six columns on the settings row - the branch code, the activity code and
the four parts of the branch address - were read by the readiness checks and written by nothing.
`PUT /api/v1/branches/{id}/settings` accepted the field names and stored none of them (measured on
2026-12-17: 200, `stored eta_branch_code: None`), the request model had no such field, and the
settings screen carried only the enrolled checkbox. So `require_eta_submission_available` could
never pass for a branch a manager had configured, which means ETA enrollment could not succeed
outside a fixture that wrote the row directly.

The checks asserted here are the ones the authority states, not invented ones. Source for every
bound: receipt v1.2 (sdk.invoicing.eta.gov.eg/documents/receipt-v1-2/), seller and branchAddress -
`branchCode` String (50), `activityCode` String (10) drawn from the Activity Types list whose codes
are all four digits, `country` String (2) ISO 3166 and "Must be EG for internal business issuers",
`governate` String (100), `regionCity` String (100), `street` String (200), `buildingNumber`
String (100).
"""

from __future__ import annotations

import pathlib
import sys
import uuid

import httpx
import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ErrorCode
from pharmaos_api.models import Branch, Role, Settings, User
from pharmaos_api.security.passwords import hash_password

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_ereceipt_m10 import eta_device  # noqa: E402,F401  (pytest fixture)

#: What a manager copies off the eInvoicing portal for a real branch.
SELLER_BLOCK = {
    "eta_branch_code": "0",
    "eta_activity_code": "4772",
    "eta_address_country": "EG",
    "eta_address_governate": "الشرقية",
    "eta_address_region_city": "الزقازيق",
    "eta_address_street": "شارع الجيش",
    "eta_address_building_number": "12",
}


async def _admin(db_session: AsyncSession) -> dict[str, str]:
    role = (await db_session.execute(select(Role).where(Role.code == "super_admin"))).scalar_one()
    username = f"super_admin_eta_{uuid.uuid4().hex[:8]}"
    password = "T3st@user!"
    db_session.add(
        User(
            username=username,
            full_name="مدير النظام",
            password_hash=hash_password(password),
            role_id=role.id,
        )
    )
    await db_session.commit()
    return {"username": username, "password": password}


async def _login(client: httpx.AsyncClient, user: dict[str, str]) -> str:
    response = await client.post(
        "/api/v1/auth/login",
        json={"username": user["username"], "password": user["password"]},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["csrf_token"]


#: Branches this file created, so the settings rows it leaves behind cannot change another file's
#: answer. test_config.py's tax-profile test revalidates EVERY enrolled branch in the country, and a
#: branch that is enrolled with a complete seller block but no device credentials in THIS session's
#: keystore - which is what a leftover row from a previous run is - makes it fail with E-VAL-005
#: instead of the E-VAL-003 it asserts. Measured: it failed exactly that way with this file's
#: enrolled branch in the table.
_CREATED: list[uuid.UUID] = []


@pytest.fixture(autouse=True)
async def _leave_no_enrolled_branches_behind(db_session: AsyncSession):
    yield
    for branch_id in _CREATED:
        await db_session.execute(delete(Settings).where(Settings.branch_id == branch_id))
    await db_session.commit()
    _CREATED.clear()


async def _branch(db_session: AsyncSession) -> Branch:
    branch = Branch(name=f"صيدلية {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(branch)
    await db_session.commit()
    _CREATED.append(branch.id)
    return branch


async def _put(
    client: httpx.AsyncClient, csrf: str, branch: Branch, **values: object
) -> httpx.Response:
    body: dict[str, object] = {
        "pharmacy_name": "صيدلية النور",
        "tax_registration_no": "123456789",
        "show_qr_code": True,
    }
    body.update(values)
    return await client.put(
        f"/api/v1/branches/{branch.id}/settings",
        headers={"X-CSRF-Token": csrf},
        json=body,
    )


async def test_the_seller_block_is_stored_and_read_back(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The whole path: request model, validation, persistence, and the GET a screen renders.

    Written this way because the defect was not one broken function but a chain with a missing
    link in the middle: the request accepted the fields, the response omitted them, and the write
    loop dropped them. Asserting the row and the response together is what makes a break in any
    link visible, and the response is what the settings screen actually shows the manager.
    """
    csrf = await _login(client, await _admin(db_session))
    branch = await _branch(db_session)

    saved = await _put(client, csrf, branch, **SELLER_BLOCK)
    assert saved.status_code == 200, saved.text
    for column, value in SELLER_BLOCK.items():
        assert saved.json()["data"][column] == value, column

    fetched = await client.get(f"/api/v1/branches/{branch.id}/settings")
    assert fetched.status_code == 200, fetched.text
    for column, value in SELLER_BLOCK.items():
        assert fetched.json()["data"][column] == value, column

    row = (
        await db_session.execute(select(Settings).where(Settings.branch_id == branch.id))
    ).scalar_one()
    for column, value in SELLER_BLOCK.items():
        assert getattr(row, column) == value, column


async def test_a_complete_seller_block_lets_enrollment_succeed(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    eta_device: None,  # noqa: F811 - parameter shadows the pytest fixture eta_device (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The point of the whole change: a manager can now actually enroll a branch.

    Before this, the same PUT was refused with E-VAL-005 naming six columns that no endpoint could
    write, so enrollment was impossible for a real branch and only a fixture could produce an
    enrolled one. Here the seller block is typed in first and the enrollment save succeeds - and
    the readiness route then agrees that the branch can issue.
    """
    csrf = await _login(client, await _admin(db_session))
    branch = await _branch(db_session)

    blocked = await _put(client, csrf, branch, eta_enrolled=True)
    assert blocked.status_code == 422, blocked.text
    assert blocked.json()["error"]["code"] == ErrorCode.ETA_SUBMISSION_UNAVAILABLE
    assert "eta_branch_code" in blocked.json()["error"]["message"]

    typed_in = await _put(client, csrf, branch, **SELLER_BLOCK)
    assert typed_in.status_code == 200, typed_in.text

    enrolled = await _put(client, csrf, branch, eta_enrolled=True)
    assert enrolled.status_code == 200, enrolled.text
    assert enrolled.json()["data"]["eta_enrolled"] is True

    readiness = await client.get(
        "/api/v1/pos/ereceipt-readiness", params={"branch_id": str(branch.id)}
    )
    assert readiness.status_code == 200, readiness.text
    assert readiness.json()["data"] == {"enrolled": True, "ready": True, "missing": []}


@pytest.mark.parametrize("value", ["47720", "477", "47a2", "٤٧٧٢٢"])
async def test_the_activity_code_must_be_four_digits(
    client: httpx.AsyncClient, db_session: AsyncSession, value: str
) -> None:
    """ETA's Activity Types list is four-digit codes; anything else is a rejected document.

    The message names the list and the retail-pharmacy code, because "validation failed" leaves a
    manager with no idea what to type.
    """
    csrf = await _login(client, await _admin(db_session))
    branch = await _branch(db_session)

    response = await _put(client, csrf, branch, eta_activity_code=value)

    assert response.status_code == 422, response.text
    # The sentence a manager reads. A bare "Validation failed" tells them nothing about what to
    # type, so the validator's own words are the message, not a detail nothing renders.
    assert "four digits" in response.json()["error"]["message"], response.text
    details = response.json()["error"]["details"]
    assert [entry["loc"] for entry in details] == [["body", "eta_activity_code"]]


async def test_arabic_indic_digits_are_accepted_for_the_activity_code(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """A manager on an Arabic keyboard types ٤٧٧٢, and that is the same code as 4772.

    Refusing it would send them hunting for a problem in the value itself. The stored value is the
    ASCII form, because that is what the receipt sends to the authority.
    """
    csrf = await _login(client, await _admin(db_session))
    branch = await _branch(db_session)

    response = await _put(client, csrf, branch, eta_activity_code="٤٧٧٢")

    assert response.status_code == 200, response.text
    assert response.json()["data"]["eta_activity_code"] == "4772"


async def test_the_seller_address_country_must_be_eg_for_an_egyptian_branch(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """receipt v1.2: branchAddress.country "Must be EG for internal business issuers".

    The request model checks the shape (a two-letter ISO code); which country the branch may name
    is a fact about the branch, so the refusal comes from the service and says why.
    """
    csrf = await _login(client, await _admin(db_session))
    branch = await _branch(db_session)

    response = await _put(client, csrf, branch, eta_address_country="SA")

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == ErrorCode.VALIDATION_FAILED
    assert "EG" in response.json()["error"]["message"]


async def test_a_control_character_in_the_street_is_refused(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The seller block prints on every receipt, so the printer rule applies to it.

    A control character here would be an ESC/POS command on the paper, which is the reason the
    product refuses such text at the point it is stored rather than stripping it later.
    """
    csrf = await _login(client, await _admin(db_session))
    branch = await _branch(db_session)

    response = await _put(client, csrf, branch, eta_address_street="شارع\x07 الجيش")

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == ErrorCode.UNPRINTABLE_TEXT


async def test_a_blank_seller_field_is_stored_as_null(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """Blank means "not filled in yet", and that is NULL, not an empty string.

    Every readiness check asks `if value`, so an empty string would pass a check for a column
    nobody filled in - the one way a half-typed seller block could read as complete.
    """
    csrf = await _login(client, await _admin(db_session))
    branch = await _branch(db_session)

    response = await _put(client, csrf, branch, eta_address_street="   ")

    assert response.status_code == 200, response.text
    row = (
        await db_session.execute(select(Settings).where(Settings.branch_id == branch.id))
    ).scalar_one()
    await db_session.refresh(row)
    assert row.eta_address_street is None
