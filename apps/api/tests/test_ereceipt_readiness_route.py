"""GET /api/v1/pos/ereceipt-readiness: what the till is told, and the list the refusal gives.

The route landed so a cashier can be told what a branch is missing before the tax authority
refuses a receipt. Until this file existed nothing had ever called it - not a test, not a running
app - and the notice on the POS screen reads it, so its payload had only ever been read by eye.

The assertion that matters is the equality one. `config_service.eta_submission_gaps` is meant to be
the ONE definition of "ready": `require_eta_submission_available` raises a 422 whose body names that
list, and this route returns the same list. If the two ever drift, the notice tells the cashier one
thing while the refusal says another, and the copy the user is looking at is the notice. Nothing
tested that until here.

What is asserted, and why it matters: a branch that has never enrolled is NOT ready. The route
used to short-circuit that case (`pos.py`, "Not enrolled is not a fault: an ordinary receipt is a
legal receipt for this branch") and answer `ready: true` with an empty list. The premise is wrong -
the Egyptian Tax Authority requires an e-receipt for a pharmacy - so the case now returns the same
gap list the refusal names, and `enrolled` is what tells a screen to word it as an invitation to
register rather than as a repair.
"""

from __future__ import annotations

import pathlib
import sys
import uuid

import httpx
import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Branch, Role, Settings, User
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import config_service

# The device half of ETA enrollment (two keystore entries plus the seven non-secret settings) is
# provisioned by the fixture the M10 tests already own, so there is one definition of a provisioned
# device rather than a second copy that can drift. Same reasoning as test_eta_seller_block_heals,
# including the path insert that makes a sibling module importable.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_ereceipt_m10 import eta_device  # noqa: E402,F401  (pytest fixture)


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """This file runs under the REAL branch rule for every test.

    Under the compatibility shim every new user holds every branch, so a 403 only ever proved
    that a user with no branch is refused. Each test states the memberships it needs, so the
    permission verdicts and the isolation assertions mean what they say.
    """


READINESS = "/api/v1/pos/ereceipt-readiness"

#: The seller block ETA's receipt schema requires, minus the columns a test wants missing.
SELLER_BLOCK = {
    "eta_branch_code": "0",
    "eta_activity_code": "4772",
    "eta_address_country": "EG",
    "eta_address_governate": "الشرقية",
    "eta_address_region_city": "الزقازيق",
    "eta_address_street": "شارع الجيش",
    "eta_address_building_number": "12",
}

#: The six gaps an enrolled branch with an empty seller block is told about, in the order
#: `config_service.eta_submission_gaps` builds them (seller fields first, then the address). One
#: definition, because four tests assert the same list and a copy that drifted would let the
#: equality test pass against a different list than the one the notice shows.
SELLER_BLOCK_GAPS = (
    "eta_branch_code (seller.branchCode)",
    "eta_activity_code (seller.activityCode)",
    "eta_address_governate (seller.branchAddress.governate)",
    "eta_address_region_city (seller.branchAddress.regionCity)",
    "eta_address_street (seller.branchAddress.street)",
    "eta_address_building_number (seller.branchAddress.buildingNumber)",
)


def _six_seller_block_gaps(branch_name: str) -> list[str]:
    return [f"seller block, branch {branch_name}: {item}" for item in SELLER_BLOCK_GAPS]


#: Branches this file created, so the rows it leaves behind cannot change another file's answer.
#: test_config.py's tax-profile test revalidates EVERY enrolled branch in the country, and an
#: enrolled branch with an empty seller block makes it fail - E-VAL-005 instead of the E-VAL-003 it
#: asserts - because the loop reaches this file's branch first. Measured: that test passes alone on
#: a fresh database and failed when this file had run before it in the same one. A test that leaves
#: the exact state another test asserts against is a defect in the test.
_CREATED: list[uuid.UUID] = []


@pytest.fixture(autouse=True)
async def _leave_no_enrolled_branches_behind(db_session: AsyncSession):
    yield
    # The settings row is what the other file's query selects on (`Settings.eta_enrolled`), and it
    # is the only thing this teardown has to remove: a branch row is referenced by audit entries and
    # is harmless on its own. Deleting the branch was tried and refused by a foreign key, which is
    # the database saying the same thing.
    for branch_id in _CREATED:
        await db_session.execute(delete(Settings).where(Settings.branch_id == branch_id))
    await db_session.commit()
    _CREATED.clear()


async def _branch(db_session: AsyncSession, *, settings: dict[str, object] | None) -> Branch:
    """A branch, with a settings row when one is asked for and none at all when it is not."""
    branch = Branch(name=f"صيدلية {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(branch)
    await db_session.flush()
    if settings is not None:
        db_session.add(Settings(branch_id=branch.id, **settings))
    await db_session.commit()
    _CREATED.append(branch.id)
    return branch


async def _enrolled_with_empty_seller_block(db_session: AsyncSession) -> Branch:
    """The state the notice exists for: enrolled, and the six seller-block columns still empty.

    Written straight into the row because it is the state an enrolled branch ends up in after
    something degrades - the keystore is rebuilt, the licence changes, a column is cleared - and the
    enrollment path only checks the block at the moment it is saved. test_ereceipt_m10's
    test_a_legacy_enrolled_row_with_a_broken_field_still_sells_and_says_why relies on the same
    state being reachable.
    """
    return await _branch(
        db_session,
        settings={
            "pharmacy_name": "صيدلية النور",
            "tax_registration_no": "123456789",
            "eta_enrolled": True,
            "show_qr_code": True,
        },
    )


@pytest.fixture
def _device_credentials_put_back():
    """Delete the keystore entries for one test, then put back what was there.

    The keystore is session-wide, so a test that deletes ETA_CLIENT_SECRET and ETA_PRESHARED_KEY
    without restoring them leaves every later enrolled branch in the session judged unready for a
    reason this file caused. Measured: test_config.py's tax-profile test revalidates every enrolled
    branch and failed with E-VAL-005 once this file had run - the device gaps it found were the ones
    this test removed.
    """
    from pharmaos_api.security import keystore

    names = ("ETA_CLIENT_SECRET", "ETA_PRESHARED_KEY")
    saved = {name: keystore.get_secret(name) for name in names}
    yield
    for name, value in saved.items():
        if value is None:
            keystore.delete_secret(name)
        else:
            keystore.set_secret(name, value)


async def _role_user(
    db_session: AsyncSession, role_code: str, branch_id: uuid.UUID | None = None
) -> dict[str, str]:
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    username = f"{role_code}_ready_{uuid.uuid4().hex[:8]}"
    password = "T3st@user!"
    db_session.add(
        User(
            username=username,
            full_name=f"مستخدم {role_code}",
            password_hash=hash_password(password),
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
    return {"username": username, "password": password}


async def _login(client: httpx.AsyncClient, user: dict[str, str]) -> str:
    response = await client.post(
        "/api/v1/auth/login",
        json={"username": user["username"], "password": user["password"]},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["csrf_token"]


def _missing_from_refusal(message: str) -> list[str]:
    """The list `require_eta_submission_available` puts in its message, read back out.

    The message is one sentence and then "Missing: " and the items joined with "; ". No gap names a
    semicolon, so splitting on it recovers the list exactly, which is what the equality assertion
    compares.
    """
    assert "Missing: " in message, message
    return message.split("Missing: ", 1)[1].split("; ")


@pytest.mark.parametrize(
    ("has_settings_row", "also_missing"),
    [
        (False, ["tax_registration_no (seller.rin)", "pharmacy_name (seller.companyTradeName)"]),
        (True, []),
    ],
    ids=["no-settings-row", "not-enrolled"],
)
async def test_a_branch_that_has_not_enrolled_is_not_ready_and_is_told_what_is_missing(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    seeded_user: dict[str, str],
    eta_device: None,  # noqa: F811 - parameter shadows the pytest fixture eta_device (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    has_settings_row: bool,
    also_missing: list[str],
) -> None:
    """Not enrolled answers `enrolled: false, ready: false, missing: [the gaps]`.

    `ready: false` is the contract change: the route used to say a branch that had never enrolled
    was ready, on the premise that an ordinary receipt is a legal receipt for it. The Egyptian Tax
    Authority requires an e-receipt for a pharmacy, so the premise is wrong - until enrollment
    succeeds there is no compliant receipt to issue, and this list is what stands in the way.

    `enrolled` still separates the two cases, which is what lets the notice invite a branch to
    register instead of telling it what to repair.

    A branch with no settings row at all is missing the two seller-block fields that live on that
    row as well, which is why that case expects two more entries rather than the same six.
    """
    settings = (
        {
            "pharmacy_name": "صيدلية جديدة",
            "tax_registration_no": "123456789",
            "eta_enrolled": False,
        }
        if has_settings_row
        else None
    )
    branch = await _branch(db_session, settings=settings)
    await _login(client, seeded_user)

    response = await client.get(READINESS, params={"branch_id": str(branch.id)})

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["enrolled"] is False
    assert data["ready"] is False
    assert data["missing"] == [
        f"seller block, branch {branch.name}: {item}" for item in also_missing
    ] + _six_seller_block_gaps(branch.name)


async def test_an_enrolled_branch_with_an_empty_seller_block_names_the_six_columns(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    seeded_user: dict[str, str],
    eta_device: None,  # noqa: F811 - parameter shadows the pytest fixture eta_device (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The list is the content, not the status code: six named columns, ready false.

    The device credentials are provisioned by `eta_device`, so the only thing missing is the
    branch's own registration data. That is what makes the expected list exactly six entries: the
    country is not one of them, because `eta_address_country` falls back to the branch's country
    code (EG), and the device serial is not one either, because the licence fixture supplies a
    hardware id.
    """
    branch = await _enrolled_with_empty_seller_block(db_session)
    await _login(client, seeded_user)

    response = await client.get(READINESS, params={"branch_id": str(branch.id)})

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["enrolled"] is True
    assert data["ready"] is False
    assert data["missing"] == _six_seller_block_gaps(branch.name)


async def test_a_fully_provisioned_branch_is_ready_with_an_empty_list(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    seeded_user: dict[str, str],
    eta_device: None,  # noqa: F811 - parameter shadows the pytest fixture eta_device (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Both halves complete: ready true, and `missing` empty rather than absent or null.

    The notice treats an empty list and a missing key the same way, so this pins the key existing:
    a client that destructures `missing` must never be handed `undefined`.
    """
    branch = await _branch(
        db_session,
        settings={
            "pharmacy_name": "صيدلية النور",
            "tax_registration_no": "123456789",
            "eta_enrolled": True,
            "show_qr_code": True,
            **SELLER_BLOCK,
        },
    )
    await _login(client, seeded_user)

    response = await client.get(READINESS, params={"branch_id": str(branch.id)})

    assert response.status_code == 200, response.text
    assert response.json()["data"] == {"enrolled": True, "ready": True, "missing": []}


async def test_the_readiness_list_is_the_same_list_the_enrollment_refusal_names(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    seeded_user: dict[str, str],
    eta_device: None,  # noqa: F811 - parameter shadows the pytest fixture eta_device (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """THE assertion: one definition of "ready", checked against the refusal that raises it.

    Read the route, then make the enrollment save that refuses, and compare the two lists item for
    item. The comparison runs at both levels on purpose: the HTTP body is what the manager sees,
    and `require_eta_submission_available`'s own message is what any other caller of the refusal
    sees, so a drift introduced in either place fails here.

    A re-implementation of the checks inside the route - the exact thing the function was extracted
    to prevent - fails this test the moment it disagrees with the refusal, in either direction.
    """
    branch = await _enrolled_with_empty_seller_block(db_session)
    csrf = await _login(client, seeded_user)

    readiness = await client.get(READINESS, params={"branch_id": str(branch.id)})
    assert readiness.status_code == 200, readiness.text
    route_missing = readiness.json()["data"]["missing"]
    # Guard against a false pass: two empty lists are equal, and they would prove nothing.
    assert len(route_missing) == 6, route_missing

    refusal = await client.put(
        f"/api/v1/branches/{branch.id}/settings",
        headers={"X-CSRF-Token": csrf},
        json={
            "pharmacy_name": "صيدلية النور",
            "tax_registration_no": "123456789",
            "eta_enrolled": True,
            "show_qr_code": True,
        },
    )

    assert refusal.status_code == 422, refusal.text
    error = refusal.json()["error"]
    assert error["code"] == ErrorCode.ETA_SUBMISSION_UNAVAILABLE
    assert error["message"].startswith(
        "ETA e-receipt cannot be enabled for this branch until its setup is complete."
    )
    assert _missing_from_refusal(error["message"]) == route_missing

    # The same list, one layer down, for callers that never see an HTTP body.
    settings_row = await config_service.get_settings(db_session, branch.id)
    assert settings_row is not None
    with pytest.raises(ApiError) as raised:
        config_service.require_eta_submission_available(
            settings_row, country_code=branch.country_code, branch_name=branch.name
        )
    assert raised.value.code == ErrorCode.ETA_SUBMISSION_UNAVAILABLE
    assert _missing_from_refusal(raised.value.message) == route_missing


async def test_missing_device_credentials_are_named_by_the_route_and_the_refusal_alike(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    seeded_user: dict[str, str],
    _device_credentials_put_back: None,
) -> None:
    """The other half of the same function: the device, not the branch's registration data.

    This is the case a reinstall produces - the seller block is intact and the keystore is empty -
    and it is the half the notice gives its own sentence to, because the fix is activation rather
    than a settings form. It is also the half a seller-block-only test would miss entirely.

    No `eta_device` here: the two keystore entries are removed first, so the test does not depend on
    what an earlier file in the same session left in the dev keystore.
    """
    from pharmaos_api.security import keystore

    for entry in ("ETA_CLIENT_SECRET", "ETA_PRESHARED_KEY"):
        keystore.delete_secret(entry)

    branch = await _branch(
        db_session,
        settings={
            "pharmacy_name": "صيدلية النور",
            "tax_registration_no": "123456789",
            "eta_enrolled": True,
            "show_qr_code": True,
            **SELLER_BLOCK,
        },
    )
    csrf = await _login(client, seeded_user)

    readiness = await client.get(READINESS, params={"branch_id": str(branch.id)})
    assert readiness.status_code == 200, readiness.text
    data = readiness.json()["data"]
    assert data["ready"] is False
    route_missing = data["missing"]
    assert "keystore entry ETA_CLIENT_SECRET is not set" in route_missing
    assert "keystore entry ETA_PRESHARED_KEY is not set" in route_missing
    # The seller block is complete, so nothing from it may appear.
    assert not [item for item in route_missing if item.startswith("seller block")]

    refusal = await client.put(
        f"/api/v1/branches/{branch.id}/settings",
        headers={"X-CSRF-Token": csrf},
        json={
            "pharmacy_name": "صيدلية النور",
            "tax_registration_no": "123456789",
            "eta_enrolled": True,
            "show_qr_code": True,
        },
    )
    assert refusal.status_code == 422, refusal.text
    assert _missing_from_refusal(refusal.json()["error"]["message"]) == route_missing


async def test_not_enrolled_names_the_same_list_as_the_refusal(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    seeded_user: dict[str, str],
    eta_device: None,  # noqa: F811 - parameter shadows the pytest fixture eta_device (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Both answers agree for a branch that has not enrolled: one list, two places.

    This test used to record the opposite - the route said nothing was missing while the refusal
    named six - and it was the one place the two answers disagreed. With the short-circuit gone
    the equality holds here too, which is the reason `eta_submission_gaps` was extracted.
    """
    branch = await _branch(
        db_session,
        settings={
            "pharmacy_name": "صيدلية النور",
            "tax_registration_no": "123456789",
            "eta_enrolled": False,
        },
    )
    csrf = await _login(client, seeded_user)

    readiness = await client.get(READINESS, params={"branch_id": str(branch.id)})
    assert readiness.status_code == 200, readiness.text
    route_missing = readiness.json()["data"]["missing"]
    assert route_missing == _six_seller_block_gaps(branch.name)

    refusal = await client.put(
        f"/api/v1/branches/{branch.id}/settings",
        headers={"X-CSRF-Token": csrf},
        json={
            "pharmacy_name": "صيدلية النور",
            "tax_registration_no": "123456789",
            "eta_enrolled": True,
            "show_qr_code": True,
        },
    )

    assert refusal.status_code == 422, refusal.text
    assert _missing_from_refusal(refusal.json()["error"]["message"]) == route_missing


async def test_a_cashier_can_read_it_and_a_viewer_cannot(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    eta_device: None,  # noqa: F811 - parameter shadows the pytest fixture eta_device (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """`sales.create` is the guard, and it is the right one: the person at the counter holds it.

    Pinned because the obvious tightening - moving the route to settings.view - would take the
    sentence away from every cashier while leaving the route looking correct in a permission test
    written against a manager. A role without sales.create must still be refused.
    """
    branch = await _enrolled_with_empty_seller_block(db_session)

    await _login(client, await _role_user(db_session, "cashier", branch.id))
    cashier = await client.get(READINESS, params={"branch_id": str(branch.id)})
    assert cashier.status_code == 200, cashier.text
    assert cashier.json()["data"]["ready"] is False

    await _login(client, await _role_user(db_session, "viewer", branch.id))
    viewer = await client.get(READINESS, params={"branch_id": str(branch.id)})
    assert viewer.status_code == 403, viewer.text
    assert viewer.json()["error"]["code"] == ErrorCode.PERMISSION_DENIED
