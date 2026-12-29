"""The EPTTS location code: a branch can hold it, and a dispense is not reported without it.

THE GAP THIS CLOSES, MEASURED ON 2026-12-24. Grepping the whole tree for `eptts`, `location_code`
and `eda_location` returned one hit: a docstring. `tt_events` keys an event to `branch_id` and the
pack serial, and `tt_service._build_payload` carried gtin, serial, batch, expiry, invoice and
occurred_at - no location, because there was nowhere to store one. So the authority's requirement
that a dispense be "linked to the dispensing location code" (EDREX:GL.CIP/PPMA.001 §11) had no
field, no validation and no refusal behind it: the product would have reported dispenses with the
site silently missing and nothing in the tree could have said so.

WHAT IS ASSERTED, AND THE CASE THAT FAILS WITHOUT THE FIX:

  - a branch with no code does not report a dispense. Before this change the same drain answered
    reported=1 and marked the event 'reported' with the location absent; now it reports 0, leaves
    the event pending, leaves its attempt count at 0, and writes the sentence a pharmacist can act
    on into last_error - which the system-health screen already prints.
  - a code entered AFTER the dispense is the code that is reported, and it reaches the payload the
    adapter is given. Freezing it at enqueue would have left every pre-registration dispense
    permanently unreportable, which is the data gap the launch plan's own gate forbids.
  - the code is 13 digits and nothing more. EDA's own worked example (6285555000009, and the GTIN
    06285555100010 printed beside it, EDREX:NP.CIP.004 Appendix A) fails the GS1 mod-10 check digit,
    so the last test here asserts that such a code is ACCEPTED. A check-digit validator is the
    obvious improvement, and it would refuse the authority's own sample file.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.config import get_settings
from pharmaos_api.models import (
    Branch,
    Medication,
    MedicationBarcode,
    MedicationPackaging,
    Role,
    Settings,
    TtEvent,
    User,
)
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import inventory_service, sales_service
from pharmaos_api.services.compliance import tt_service
from pharmaos_api.services.config_service import _refused_by_eda_location_code_index
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today

#: A batch date in the pharmacy's own calendar, not the host's: naive-today.ratchet.json is a gate.
FUTURE = pharmacy_today() + dt.timedelta(days=400)

#: The GLN EDA prints in its own Phase 1 CSV example (EDREX:NP.CIP.004 Appendix A).
EDA_EXAMPLE_GLN = "6285555000009"

#: Branches this file created, so the settings rows it leaves behind cannot change another file's
#: answer - and, since 20261224000200, so a code set here cannot collide with a code another test
#: in this file sets: the unique index is over the whole settings table, not over one branch.
_CREATED: list[uuid.UUID] = []


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture(autouse=True)
def _eda_reporting_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """THIS FILE TESTS THE NEXT GATE, SO IT SWITCHES THE FIRST ONE ON.

    EDA dispense reporting is OFF by default (AppSettings, 0cb9bcbd): a pharmacy that has not
    switched it on must report nothing, and that default has its own test in
    test_eda_dispense_reporting.py. Every test here is about what happens one gate later - a
    branch with reporting ON and no EPTTS location code - and since the flag arrived they have
    been draining straight into the disabled branch, which is why four of them went red without
    a line of their own changing.
    """
    monkeypatch.setattr(get_settings(), "eda_tt_reporting_enabled", True)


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
    _CREATED.append(b.id)
    return b


def _gtin() -> str:
    return f"{uuid.uuid4().int % 10**14:014d}"


def _gln() -> str:
    """A 13-digit location code of this test's own.

    The unique index over settings.eda_location_code is real, so two tests sharing one
    constant would collide with each other instead of testing the thing they are about. The
    tests that are ABOUT the digits use EDA_EXAMPLE_GLN and clean up after themselves.
    """
    return f"628{uuid.uuid4().int % 10**10:010d}"


async def _make_med(db_session: AsyncSession, *, gtin: str) -> tuple[str, str]:
    unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('علبة') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = Medication(trade_name=f"T {uuid.uuid4().hex[:6]}", trade_name_ar="صنف", gtin=gtin)
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        selling_price=Decimal("50.00"),
        is_default_sale=True,
    )
    db_session.add(box)
    await db_session.flush()
    bc = f"625{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=box.id, barcode=bc))
    await db_session.commit()
    return str(med.id), bc


async def _receive(db_session, actor, branch, med_id, *, gtin, serials):  # type: ignore[no-untyped-def]
    await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=uuid.UUID(med_id),
        batch_number=f"B-{uuid.uuid4().hex[:6]}",
        expiry_date=FUTURE,
        quantity=Decimal(len(serials) or 10),
        purchase_price=Decimal("1.00"),
        gtin=gtin,
        serials=serials,
    )


async def _dispense_one(db_session, actor, branch) -> TtEvent:  # type: ignore[no-untyped-def]
    """Receive one serialized pack and sell it, so a 'dispense' event is queued."""
    g = _gtin()
    med_id, bc = await _make_med(db_session, gtin=g)
    serial = f"D-{uuid.uuid4().hex[:8]}"
    await _receive(db_session, actor, branch, med_id, gtin=g, serials=[serial])
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=bc)],
        cashier=actor,
        serials=[serial],
    )
    return (
        await db_session.execute(
            select(TtEvent).where(TtEvent.branch_id == branch.id, TtEvent.event_type == "dispense")
        )
    ).scalar_one()


async def _set_code(db_session: AsyncSession, branch: Branch, code: str | None) -> None:
    row = (
        await db_session.execute(select(Settings).where(Settings.branch_id == branch.id))
    ).scalar_one_or_none()
    if row is None:
        row = Settings(branch_id=branch.id, pharmacy_name="صيدلية النور")
        db_session.add(row)
    row.eda_location_code = code
    await db_session.commit()


async def test_a_dispense_without_a_location_code_is_not_reported(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The case that fails without the fix: before it, this drain answered reported=1."""
    event = await _dispense_one(db_session, actor, branch)
    assert event.status == "pending"

    result = await tt_service.drain(db_session, branch_id=branch.id, actor=actor)

    # The fixture RECEIVES the pack before selling it, and a receive queues its own track-and-trace
    # event, so the drain sees two pending events and refuses both - EDA needs the location on the
    # receive as well. Asserting a count of 1 here counted the receive as if it did not exist; what
    # the product must be held to is that every event it processed was refused, and none reported.
    assert result["reported"] == 0, result
    assert result["failed"] == 0, result
    assert result["blocked_location_code"] == result["processed"], result
    assert result["blocked_location_code"] >= 1, result
    refreshed = (
        await db_session.execute(select(TtEvent).where(TtEvent.id == event.id))
    ).scalar_one()
    assert refreshed.status == "pending"
    # Not attempted: nothing was sent, so nothing may look like it was tried and rejected.
    assert refreshed.report_attempts == 0
    assert refreshed.payload is None
    assert refreshed.last_error is not None


async def test_the_refusal_names_the_setting_and_who_supplies_it(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A generic "report failed" is what this sentence exists to replace.

    The person reading it is a manager on the system-health screen, and the two things they need
    are the name of the field to fill and who can give them the value. Both are asserted by the
    words, not by the presence of an error.
    """
    event = await _dispense_one(db_session, actor, branch)
    await tt_service.drain(db_session, branch_id=branch.id, actor=actor)

    sentence = (
        await db_session.execute(select(TtEvent.last_error).where(TtEvent.id == event.id))
    ).scalar_one()
    assert sentence is not None
    # THE SCREEN'S WORDS, NOT THE COLUMN'S. This assertion used to demand the literal
    # `eda_location_code`, which is a column in `settings` and not a field any pharmacist opens.
    # What the sentence must name is where in the product to fix it, and it does.
    assert "Settings under the EPTTS location code" in sentence
    assert "EPTTS location code" in sentence
    assert "account owner" in sentence
    # The part that decides whether someone starts improvising: nothing was sent, nothing was lost.
    assert "Nothing has been sent to EDA" in sentence
    assert sentence == tt_service._LOCATION_CODE_SENTENCE


async def test_a_code_entered_after_the_dispense_is_what_gets_reported(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """Read at report time, so a pharmacy that registers after selling is not left with a gap."""
    event = await _dispense_one(db_session, actor, branch)
    await tt_service.drain(db_session, branch_id=branch.id, actor=actor)

    await _set_code(db_session, branch, _gln())
    result = await tt_service.drain(db_session, branch_id=branch.id, actor=actor)

    # Same population as above: the receive's event is reportable now that the branch has a code,
    # so every processed event reports and none is blocked.
    assert result["reported"] == result["processed"], result
    assert result["reported"] >= 1, result
    assert result["blocked_location_code"] == 0, result
    refreshed = (
        await db_session.execute(select(TtEvent).where(TtEvent.id == event.id))
    ).scalar_one()
    assert refreshed.status == "reported"
    assert refreshed.last_error is None


async def test_the_location_code_reaches_the_payload_the_adapter_is_given(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The value has to be in the event, not merely in the settings row it was read from."""
    code = _gln()
    await _set_code(db_session, branch, code)
    event = await _dispense_one(db_session, actor, branch)

    await tt_service.drain(db_session, branch_id=branch.id, actor=actor)

    payload = (
        await db_session.execute(select(TtEvent.payload).where(TtEvent.id == event.id))
    ).scalar_one()
    assert payload is not None
    assert payload["location_code"] == code
    # The frozen facts are still the frozen facts: adding the location changed nothing else.
    assert payload["serial_number"] == event.serial_number
    assert payload["gtin"] == event.gtin


async def test_the_settings_screen_stores_the_code_and_reads_it_back(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The whole chain: request model, validation, persistence, and the GET a screen renders.

    The tree has lost this chain before - seven ETA columns were accepted by the request model,
    validated, and dropped by the write loop - so the row and the response are asserted together.
    """
    csrf = await _login(client, await _admin(db_session))
    branch = await _branch(db_session)

    saved = await _put(client, csrf, branch, eda_location_code=EDA_EXAMPLE_GLN)
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["eda_location_code"] == EDA_EXAMPLE_GLN

    fetched = await client.get(f"/api/v1/branches/{branch.id}/settings")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["data"]["eda_location_code"] == EDA_EXAMPLE_GLN

    row = (
        await db_session.execute(select(Settings).where(Settings.branch_id == branch.id))
    ).scalar_one()
    assert row.eda_location_code == EDA_EXAMPLE_GLN


@pytest.mark.parametrize(
    "value",
    ["62855550000", "62855550000090", "62855550000a", "6285555 000009"],
)
async def test_a_location_code_that_is_not_thirteen_digits_is_refused(
    client: httpx.AsyncClient, db_session: AsyncSession, value: str
) -> None:
    """Refused at the form, with the sentence that says where the value comes from.

    A code stored wrong is worse than a code not stored: the report goes out with the wrong site and
    the authority rejects the whole file, which is atomic - the pharmacy finds out days later.
    """
    csrf = await _login(client, await _admin(db_session))
    branch = await _branch(db_session)

    response = await _put(client, csrf, branch, eda_location_code=value)

    assert response.status_code == 422, response.text
    message = response.json()["error"]["message"]
    assert "13 digits" in message, response.text
    assert "EPTTS" in message, response.text
    details = response.json()["error"]["details"]
    assert [entry["loc"] for entry in details] == [["body", "eda_location_code"]]


async def test_arabic_indic_digits_are_the_code(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """A code typed on an Arabic keyboard is the code; the glyphs are the keyboard's business."""
    csrf = await _login(client, await _admin(db_session))
    branch = await _branch(db_session)

    response = await _put(client, csrf, branch, eda_location_code="٦٢٨٥٥٥٥٠٠٠٠٠٩")

    assert response.status_code == 200, response.text
    assert response.json()["data"]["eda_location_code"] == EDA_EXAMPLE_GLN


async def test_eda_s_own_example_code_is_accepted_though_it_fails_the_gs1_check_digit(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The regression guard on the "obvious improvement".

    The GS1 mod-10 check digit is the first thing anyone would add here, and EDA's own worked
    example fails it (6285555000009, EDREX:NP.CIP.004 Appendix A). A validator that enforced the
    digit would refuse the authority's sample file and, worse, could refuse a real code issued to a
    real site. This test states the decision, so adding the digit later fails here and has to be
    argued rather than slipped in.
    """
    csrf = await _login(client, await _admin(db_session))
    branch = await _branch(db_session)

    response = await _put(client, csrf, branch, eda_location_code=EDA_EXAMPLE_GLN)

    assert response.status_code == 200, response.text
    assert response.json()["data"]["eda_location_code"] == EDA_EXAMPLE_GLN


async def test_two_branches_cannot_hold_the_same_location_code(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """One code is one site. The second branch gets a sentence, not a 500 from the index."""
    csrf = await _login(client, await _admin(db_session))
    first = await _branch(db_session)
    second = await _branch(db_session)

    assert (await _put(client, csrf, first, eda_location_code=EDA_EXAMPLE_GLN)).status_code == 200

    response = await _put(client, csrf, second, eda_location_code=EDA_EXAMPLE_GLN)

    assert response.status_code == 422, response.text
    message = response.json()["error"]["message"]
    assert "already registered to another branch" in message, response.text


@pytest.mark.parametrize(
    ("constraint", "names_the_index"),
    [
        ("uq_settings_eda_location_code", True),
        ("uq_settings_branch", False),
        (None, False),
    ],
)
def test_only_the_location_code_index_earns_the_location_code_sentence(
    constraint: str | None, names_the_index: bool
) -> None:
    """The sentence is about one constraint, and it is only said for that one.

    A settings save has a second way to collide: uq_settings_branch refuses a second row for a
    branch, which is what two admins saving at the same moment looks like. A bare
    `except IntegrityError` answered that with "This EPTTS location code is already registered to
    another branch", sending the person who hit it to check a field that is not the problem. The
    refusal now names the index; anything else re-raises.
    """

    orig = SimpleNamespace(
        args=('duplicate key value violates unique constraint "x"',),
        **({} if constraint is None else {"constraint_name": constraint}),
    )

    error = IntegrityError("UPDATE settings", {}, orig)

    assert _refused_by_eda_location_code_index(error) is names_the_index


# --------------------------- API helpers ---------------------------


@pytest.fixture(autouse=True)
async def _leave_no_settings_behind(db_session: AsyncSession):
    yield
    from sqlalchemy import delete

    for branch_id in _CREATED:
        await db_session.execute(delete(Settings).where(Settings.branch_id == branch_id))
    await db_session.commit()
    _CREATED.clear()


async def _admin(db_session: AsyncSession) -> dict[str, str]:
    role = (await db_session.execute(select(Role).where(Role.code == "super_admin"))).scalar_one()
    username = f"super_admin_eda_{uuid.uuid4().hex[:8]}"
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


async def _branch(db_session: AsyncSession) -> Branch:
    branch = Branch(name=f"صيدلية {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(branch)
    await db_session.commit()
    _CREATED.append(branch.id)
    return branch


async def _put(
    client: httpx.AsyncClient, csrf: str, branch: Branch, **values: object
) -> httpx.Response:
    body: dict[str, object] = {"pharmacy_name": "صيدلية النور"}
    body.update(values)
    return await client.put(
        f"/api/v1/branches/{branch.id}/settings",
        headers={"X-CSRF-Token": csrf},
        json=body,
    )
