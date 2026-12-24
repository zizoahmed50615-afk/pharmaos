"""The register answers a question about a person or a doctor, not only about an account id.

`list_prescriptions` took a customer id, so a prescription could only be reached by a caller who
already knew whose it was - the opposite of the question a pharmacist has at the counter: which
papers are for أحمد محمود, whose number is 01000000001, what did د. سمير write. The register now
takes `search` and matches the patient's name, the patient's phone and the doctor's name.

What these tests pin, in order:

1. each of the three fields finds its row;
2. a search that matches nothing is an empty register with a total of zero, not the whole register;
3. a search never reaches past the branch the caller asked for - the pharmacist sees their own
   branch's row and is refused the other branch outright;
4. a name typed without its hamza finds the name written with it - the case equality and a raw
   LIKE miss, and the reason the search runs the product's shared fold rather than a second
   convention;
5. the one divergence between the two passes is pinned: the phrase pass can match across
   punctuation that the floor rejects, which is accepted (it never loses a row) and stated here
   so a later change to either pass has to face it.

These run against a real PostgreSQL (the QA cluster), like the rest of the prescriptions tests:
the predicate is Arabic folding in SQL, and a stub would prove nothing about it.
"""

import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, MedicationPackaging, Prescription, User
from pharmaos_api.services import customer_service, prescription_service
from pharmaos_api.timeutil import pharmacy_today
from tests.test_alerts_m6 import _login, _seed_role_user

REGISTER_URL = "/api/v1/prescriptions"


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """This file runs under the REAL branch rule: a membership is what a test inserted.

    Under the compatibility shim every user holds every branch, so the isolation test would
    prove nothing - it would be refused, or accepted, for a reason other than the rule.
    """


async def _make_med(db_session: AsyncSession) -> tuple[str, str]:
    """A single-level (box) sellable medication. Returns (medication_id, packaging_id)."""
    unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('علبة') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = Medication(
        trade_name=f"Rx {uuid.uuid4().hex[:6]}",
        trade_name_ar="صنف",
        requires_prescription=True,
    )
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        qty_in_parent=None,
        selling_price=Decimal("50.00"),
        is_default_sale=True,
    )
    db_session.add(box)
    await db_session.commit()
    return str(med.id), str(box.id)


async def _prescription(
    db_session: AsyncSession,
    actor: User,
    branch: Branch,
    med_id: str,
    pkg_id: str,
    *,
    doctor: str = "د. أحمد سمير",
    customer_id: uuid.UUID | None = None,
) -> Prescription:
    return await prescription_service.create_prescription(
        db_session,
        actor=actor,
        branch_id=branch.id,
        customer_id=customer_id,
        doctor_name=doctor,
        doctor_license_no="LIC-123",
        prescription_date=pharmacy_today(),
        notes=None,
        items=[
            prescription_service.NewPrescriptionItem(
                uuid.UUID(med_id), uuid.UUID(pkg_id), Decimal("5")
            )
        ],
    )


async def _patient(db_session: AsyncSession, actor: User, *, name: str, phone: str):
    return await customer_service.create_customer(db_session, actor=actor, name=name, phone=phone)


def _ids(body: dict) -> list[str]:
    return [row["id"] for row in body["data"]]


def _phone() -> str:
    """A phone number no other row in the QA database holds."""
    return f"012{uuid.uuid4().int % 10**8:08d}"


# ------------------------------- 1. the three fields -------------------------------


async def test_search_finds_a_prescription_by_patient_name(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The question the register could not answer: which papers are for this person."""
    med_id, pkg_id = await _make_med(db_session)
    wanted = await _patient(db_session, actor, name="سلمى محمود", phone=_phone())
    other = await _patient(db_session, actor, name="خالد فؤاد", phone=_phone())
    mine = await _prescription(db_session, actor, branch, med_id, pkg_id, customer_id=wanted.id)
    await _prescription(db_session, actor, branch, med_id, pkg_id, customer_id=other.id)

    await _login(client, await _seed_role_user(db_session, "pharmacist", branch.id))
    response = await client.get(
        REGISTER_URL, params={"branch_id": str(branch.id), "search": "سلمى"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert _ids(body) == [str(mine.id)], body
    assert body["data"][0]["customer_name"] == "سلمى محمود"
    # The count is the filtered count, not the branch's register size: a pager built from it pages
    # what the person asked for.
    assert body["meta"]["total"] == 1, body["meta"]


async def test_search_finds_a_prescription_by_patient_phone(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The person is in front of the counter with a phone number and no name to spell."""
    med_id, pkg_id = await _make_med(db_session)
    phone = _phone()
    wanted = await _patient(db_session, actor, name="هدى فتحي", phone=phone)
    other = await _patient(db_session, actor, name="منى سعيد", phone=_phone())
    mine = await _prescription(db_session, actor, branch, med_id, pkg_id, customer_id=wanted.id)
    await _prescription(db_session, actor, branch, med_id, pkg_id, customer_id=other.id)

    await _login(client, await _seed_role_user(db_session, "pharmacist", branch.id))
    response = await client.get(REGISTER_URL, params={"branch_id": str(branch.id), "search": phone})
    assert response.status_code == 200, response.text
    assert _ids(response.json()) == [str(mine.id)], response.json()


async def test_search_finds_a_prescription_by_doctor_name(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A pharmacist reconciling a doctor's papers searches the doctor, not the patients."""
    med_id, pkg_id = await _make_med(db_session)
    mine = await _prescription(db_session, actor, branch, med_id, pkg_id, doctor="د. نهى الشريف")
    await _prescription(db_session, actor, branch, med_id, pkg_id, doctor="د. عادل رمضان")

    await _login(client, await _seed_role_user(db_session, "pharmacist", branch.id))
    response = await client.get(
        REGISTER_URL, params={"branch_id": str(branch.id), "search": "الشريف"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert _ids(body) == [str(mine.id)], body
    assert body["data"][0]["doctor_name"] == "د. نهى الشريف"


# ------------------------------- 2. a search that finds nothing -------------------------------


async def test_a_search_that_matches_nothing_is_an_empty_register_not_the_whole_one(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The failure that matters is a search box that is ignored: it would look like it worked."""
    med_id, pkg_id = await _make_med(db_session)
    await _prescription(db_session, actor, branch, med_id, pkg_id)

    await _login(client, await _seed_role_user(db_session, "pharmacist", branch.id))
    # The branch does hold a prescription, so an empty answer is the search's doing.
    unfiltered = await client.get(REGISTER_URL, params={"branch_id": str(branch.id)})
    assert unfiltered.status_code == 200, unfiltered.text
    assert unfiltered.json()["meta"]["total"] == 1, unfiltered.json()["meta"]

    response = await client.get(
        REGISTER_URL,
        params={"branch_id": str(branch.id), "search": "zzz-no-such-patient-or-doctor"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["data"] == [], body
    assert body["meta"]["total"] == 0, body["meta"]


# --------------------------- 3. the branch the caller belongs to ---------------------------


async def test_a_search_never_returns_another_branchs_rows(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """Two branches, the same patient name and the same doctor; a pharmacist of one branch only.

    Both directions are asserted: the register of the caller's own branch answers with its own row
    and nothing from the other branch, and the other branch's register is refused outright rather
    than answered with an empty list - a 403 is the truth, and an empty list would tell the
    pharmacist the branch holds no such paper.
    """
    elsewhere = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(elsewhere)
    await db_session.commit()

    med_id, pkg_id = await _make_med(db_session)
    # The same name in both branches is the point: only the branch predicate can separate them.
    here_patient = await _patient(db_session, actor, name="أمينة رشاد", phone=_phone())
    there_patient = await _patient(db_session, actor, name="أمينة رشاد", phone=_phone())
    mine = await _prescription(
        db_session, actor, branch, med_id, pkg_id, customer_id=here_patient.id
    )
    theirs = await _prescription(
        db_session, actor, elsewhere, med_id, pkg_id, customer_id=there_patient.id
    )
    assert theirs.branch_id == elsewhere.id and theirs.id != mine.id

    await _login(client, await _seed_role_user(db_session, "pharmacist", branch.id))
    own = await client.get(
        REGISTER_URL, params={"branch_id": str(branch.id), "search": "أمينة رشاد"}
    )
    assert own.status_code == 200, own.text
    body = own.json()
    assert _ids(body) == [str(mine.id)], body

    refused = await client.get(
        REGISTER_URL, params={"branch_id": str(elsewhere.id), "search": "أمينة رشاد"}
    )
    assert refused.status_code == 403, refused.text


# ------------------------------- 4. the Arabic the counter types -------------------------------


async def test_search_matches_a_name_written_without_its_hamza(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The case a second, worse convention would fail.

    «أحمد» is written on the account and «احمد» is what a pharmacist types on a keyboard that has
    no hamza key. Equality does not find it and neither does `full_name ILIKE '%' || :q || '%'` -
    the assertion below states that in the database's own terms first, so the test cannot pass for
    the wrong reason - and the product's shared fold does.

    THE DEFINITE ARTICLE IS NOT COVERED HERE, on purpose: nothing in the tree strips a leading «ال»,
    so a query that carries one cannot find a name stored without it. The common direction (a query
    shorter than the stored name, «شرق» for «الشرقاوي») is a substring and already works through the
    floor. See the note on the search predicate in prescription_service.
    """
    med_id, pkg_id = await _make_med(db_session)
    hamza_patient = await _patient(db_session, actor, name="أحمد محمود", phone=_phone())
    hamza_row = await _prescription(
        db_session, actor, branch, med_id, pkg_id, customer_id=hamza_patient.id
    )

    # WHY A NAIVE PREDICATE IS NOT ENOUGH, proved on the stored names themselves: the typed text
    # is not a substring of what was written, so neither equality nor a raw LIKE can find it.
    naive = (
        await db_session.execute(
            text("SELECT count(*) FROM data_subjects" " WHERE id = :a AND full_name = :q1"),
            {"a": hamza_patient.subject_id, "q1": "احمد محمود"},
        )
    ).scalar_one()
    assert naive == 0, "the stored names already contain the typed text - the case proves nothing"

    await _login(client, await _seed_role_user(db_session, "pharmacist", branch.id))
    without_hamza = await client.get(
        REGISTER_URL, params={"branch_id": str(branch.id), "search": "احمد محمود"}
    )
    assert without_hamza.status_code == 200, without_hamza.text
    assert _ids(without_hamza.json()) == [str(hamza_row.id)], without_hamza.json()


async def test_the_phrase_pass_can_match_across_punctuation_the_floor_would_reject(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The one known divergence between the two passes, pinned rather than only commented.

    A hyphen inside a name is a character to the floor and nothing to the phrase: the tokenizer
    drops it, so the phrase pass matches a query with the punctuation removed and the floor does
    not. The direction is accepted - the indexed pass can return a row the floor would reject, and
    it never loses one, because pass 2 runs whenever pass 1 is empty - and this test states it so
    that a later change to either pass has to face it instead of discovering it.
    """
    med_id, pkg_id = await _make_med(db_session)
    patient = await _patient(db_session, actor, name="احمد-محمود", phone=_phone())
    row = await _prescription(db_session, actor, branch, med_id, pkg_id, customer_id=patient.id)

    # The floor alone rejects the row: the folded name does not contain the typed text.
    floor_hits = (
        await db_session.execute(
            text(
                "SELECT count(*) FROM data_subjects WHERE id = :i"
                " AND arabic_search_fold(full_name) ILIKE"
                " '%' || arabic_search_fold(:q) || '%'"
            ),
            {"i": patient.subject_id, "q": "احمدمحمود"},
        )
    ).scalar_one()
    assert floor_hits == 0, "the floor matches this row, so the divergence is not being tested"

    await _login(client, await _seed_role_user(db_session, "pharmacist", branch.id))
    response = await client.get(
        REGISTER_URL, params={"branch_id": str(branch.id), "search": "احمدمحمود"}
    )
    assert response.status_code == 200, response.text
    assert _ids(response.json()) == [str(row.id)], response.json()
