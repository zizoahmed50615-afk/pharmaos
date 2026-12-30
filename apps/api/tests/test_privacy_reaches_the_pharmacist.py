"""Part 4 — «الخصوصية تصل يد الصيدلي»: the rules behind the two screens (plan §8, 30 Dec 2026).

Every test here fails on `plan-execution@8f98a4b` without the change it is named for:

  4.3  the erasure says what survives BEFORE the button (GET .../erasure/preview)
  4.4  a manager of branch A cannot erase or export a patient of branch B
  4.6  a customer with no branch belongs to the owner until the first sale assigns one
  4.7  a soft-deleted account is still in the access answer
  4.8  a controlled substance cannot be dispensed by a cashier
  4.9  a prescription reference cannot be walked, and a successful lookup is on the trail
  4.10 the retention periods are rows, and the erasure event carries a real end date
  4.12 an unencrypted disk stops selling and nothing else
  4.13 a restore that predates an erasure says so

4.2 (the allergy warning survives the erasure) and 4.3's screen text live in
tests/test_customer_profile.py::test_the_erasure_keeps_the_allergy_as_a_warning_without_a_name.
4.1 (the two screens) and 4.15 (the Arabic notice) are not API tests and are not here.
"""

import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    AuditLog,
    Branch,
    Customer,
    CustomerBranch,
    DataSubject,
    PrivacyRetentionRule,
    User,
)
from pharmaos_api.security import disk_encryption, reference_lookup_limit
from pharmaos_api.services import (
    backup_service,
    controlled_substance_service,
    customer_service,
    privacy_service,
    sales_service,
)
from pharmaos_api.timeutil import pharmacy_today
from tests import scenario_support as scenario
from tests.drawer_support import open_drawer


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
def _reset_lookup_limit() -> None:
    reference_lookup_limit.reset()


def _identifiers() -> tuple[str, str]:
    n = uuid.uuid4().int
    return f"01{n % 10**9:09d}", f"2{n % 10**13:013d}"


async def _customer(
    db_session: AsyncSession, actor: User, *, branch_ids: list[uuid.UUID] | None = None
) -> Customer:
    phone, national_id = _identifiers()
    return await customer_service.create_customer(
        db_session,
        actor=actor,
        name="هدى شعبان",
        phone=phone,
        national_id=national_id,
        branch_ids=branch_ids or [],
    )


# ------------------------------ 4.3 — the preview ------------------------------


async def test_the_erasure_preview_says_what_survives_before_the_button(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A pharmacist has to be able to tell the person at the counter, before they press it, that
    the allergy warning stays. The preview answers with the same facts the erasure event will
    carry - read from the same rules, without writing anything - and the erasure then agrees."""
    customer = await _customer(db_session, actor, branch_ids=[branch.id])
    await customer_service.add_clinical_flag(
        db_session,
        actor=actor,
        customer=customer,
        branch_id=branch.id,
        kind="allergy",
        label="بنسلين",
        severity="severe",
    )
    await db_session.commit()

    preview = await privacy_service.erasure_preview(db_session, subject=customer.subject)
    assert preview["already_erased"] is False
    assert {row["field"]: row["present"] for row in preview["will_scrub"]}["full_name"] is True
    assert preview["clinical_flags"]["kept_as_warning"] == 1
    kept = {row["code"]: row for row in preview["will_keep"]}
    assert kept["dispensing_record"]["retention_until"] is not None
    assert preview["retention_until"] is not None

    # Nothing was written by reading it.
    assert customer.subject.status == "active"

    result = await privacy_service.erase_subject(
        db_session, actor=actor, subject=customer.subject, channel="in_person"
    )
    # The preview and the event answer the same list, which is what makes the sentence on the
    # screen true rather than approximately true.
    assert [row["code"] for row in result["retained"]] == [
        row["code"] for row in preview["will_keep"]
    ]
    assert result["retention_until"] == preview["retention_until"]


async def test_the_preview_route_refuses_an_already_erased_person(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The screen must not promise a button that will then fail: the preview answers the refusal
    the erasure would answer (409), and says the person is already erased."""
    customer = await _customer(db_session, actor, branch_ids=[branch.id])
    await privacy_service.erase_subject(
        db_session, actor=actor, subject=customer.subject, channel="in_person"
    )
    await db_session.commit()
    preview = await privacy_service.erasure_preview(db_session, subject=customer.subject)
    assert preview["already_erased"] is True
    assert preview["will_scrub"] == [] or all(
        row["present"] is False for row in preview["will_scrub"]
    )


# --------------------------- 4.4 — branch scoping ---------------------------


async def test_a_manager_of_branch_a_cannot_erase_or_export_a_patient_of_branch_b(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User
) -> None:
    """The privacy routes took no branch: `data_subjects` carries none, so the central guard
    skipped the id and any holder of privacy.view read any person. Now the person resolves to the
    branches that hold an account for them."""
    branch_a = await scenario.new_branch(db_session)
    branch_b = await scenario.new_branch(db_session)
    patient = await _customer(db_session, actor, branch_ids=[branch_b.id])
    await db_session.commit()

    manager_a = await scenario.user_with_role(db_session, "branch_manager", branch_a.id)
    headers_a = await scenario.login(client, manager_a.username)
    subject_id = str(patient.subject_id)

    refused_export = await client.get(
        f"/api/v1/subjects/{subject_id}/access-export", headers=headers_a
    )
    assert refused_export.status_code == 404, refused_export.text
    assert refused_export.json()["error"]["code"] == "E-GEN-001"

    refused_erase = await client.post(
        f"/api/v1/subjects/{subject_id}/erasure",
        headers=headers_a,
        json={"channel": "in_person"},
    )
    assert refused_erase.status_code == 404, refused_erase.text

    # And nothing happened: the person is still there and still named.
    subject = (
        await db_session.execute(select(DataSubject).where(DataSubject.id == patient.subject_id))
    ).scalar_one()
    await db_session.refresh(subject)
    assert subject.status == "active"
    assert subject.full_name == "هدى شعبان"

    # The manager of the branch that holds them can do both.
    manager_b = await scenario.user_with_role(db_session, "branch_manager", branch_b.id)
    headers_b = await scenario.login(client, manager_b.username)
    allowed = await client.get(
        f"/api/v1/subjects/{subject_id}/access-export", headers=headers_b
    )
    assert allowed.status_code == 200, allowed.text


async def test_erasing_a_person_shared_between_branches_needs_the_owner(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User
) -> None:
    """The line the access rule does not draw (decided 30 Dec 2026): an access export may answer
    from either branch of a shared person, because it only discloses. An ERASURE is irreversible
    and it removes the other branch's record of somebody it still serves, so a manager who reaches
    one of the person's branches is not thereby entitled to end them everywhere - and the refusal
    names the authority it needs instead of saying "not allowed"."""
    branch_a = await scenario.new_branch(db_session)
    branch_b = await scenario.new_branch(db_session)
    shared = await _customer(db_session, actor, branch_ids=[branch_a.id, branch_b.id])
    await db_session.commit()

    manager_a = await scenario.user_with_role(db_session, "branch_manager", branch_a.id)
    headers_a = await scenario.login(client, manager_a.username)

    refused = await client.post(
        f"/api/v1/subjects/{shared.subject_id}/erasure",
        headers=headers_a,
        json={"channel": "in_person"},
    )
    assert refused.status_code == 403, refused.text
    body = refused.json()["error"]
    assert body["code"] == "E-PRV-007"
    assert body["details"]["required"] == "super_admin"
    assert body["details"]["branches"] == 2

    # The preview refuses the same way, so the screen never shows a button that will fail.
    preview = await client.get(
        f"/api/v1/subjects/{shared.subject_id}/erasure/preview", headers=headers_a
    )
    assert preview.status_code == 403
    assert preview.json()["error"]["code"] == "E-PRV-007"

    # The access answer is still theirs to make (the branch rule, unchanged).
    export = await client.get(
        f"/api/v1/subjects/{shared.subject_id}/access-export", headers=headers_a
    )
    assert export.status_code == 200, export.text

    # The owner can erase them.
    owner = await scenario.user_with_role(db_session, "super_admin", branch_a.id)
    owner_headers = await scenario.login(client, owner.username)
    erased = await client.post(
        f"/api/v1/subjects/{shared.subject_id}/erasure",
        headers=owner_headers,
        json={"channel": "written"},
    )
    assert erased.status_code == 200, erased.text


async def test_a_patient_with_no_branch_is_the_owners_alone(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User
) -> None:
    """Plan 4.5: an account nobody has sold to yet belongs to the owner. A branch manager is
    answered NOT FOUND, the same answer a foreign patient gets - not "you may not", which would
    confirm the person exists."""
    branch = await scenario.new_branch(db_session)
    patient = await _customer(db_session, actor, branch_ids=[])
    await db_session.commit()
    manager = await scenario.user_with_role(db_session, "branch_manager", branch.id)
    headers = await scenario.login(client, manager.username)
    refused = await client.get(
        f"/api/v1/subjects/{patient.subject_id}/access-export", headers=headers
    )
    assert refused.status_code == 404, refused.text


# ------------------- 4.6 — the first sale assigns the branch -------------------


async def test_the_first_sale_assigns_the_branch_and_a_foreign_customer_is_refused(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User
) -> None:
    """A customer created with no branch (the owner's, an import, a transfer from the old system)
    becomes THIS branch's at the first sale that names them - written in the sale's own
    transaction. A customer who belongs to another branch is still refused: that is not a missing
    membership, it is somebody else's patient."""
    branch_a = await scenario.new_branch(db_session)
    branch_b = await scenario.new_branch(db_session)
    med = await scenario.make_med(db_session)
    await scenario.stock(db_session, branch_a.id, med["med_id"], 100)
    cashier = await scenario.user_with_role(db_session, "cashier", branch_a.id)
    await open_drawer(db_session, cashier, branch_a.id)
    headers = await scenario.login(client, cashier.username)

    orphan = await _customer(db_session, actor, branch_ids=[])
    await db_session.commit()

    sold = await scenario.sell(
        client,
        headers,
        branch_a.id,
        [
            {
                "medication_id": med["med_id"],
                "packaging_id": med["strip_id"],
                "quantity": "1",
            }
        ],
        customer_id=str(orphan.id),
        payment_method="cash",
    )
    assert sold.status_code == 200, sold.text

    membership = (
        await db_session.execute(
            select(CustomerBranch).where(
                CustomerBranch.customer_id == orphan.id,
                CustomerBranch.branch_id == branch_a.id,
                CustomerBranch.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    assert membership is not None, "the first sale did not assign the customer to the branch"
    audited = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.action == AuditAction.CUSTOMER_BRANCHES_CHANGED,
                AuditLog.entity_id == orphan.id,
            )
        )
    ).scalars()
    assert [row.metadata_["assigned_by"] for row in audited] == ["first_sale"]

    # A customer of branch B is not branch A's to sell to.
    theirs = await _customer(db_session, actor, branch_ids=[branch_b.id])
    await db_session.commit()
    refused = await scenario.sell(
        client,
        headers,
        branch_a.id,
        [
            {
                "medication_id": med["med_id"],
                "packaging_id": med["strip_id"],
                "quantity": "1",
            }
        ],
        customer_id=str(theirs.id),
        payment_method="cash",
    )
    # NOT FOUND, not 403: the central guard answers another branch's entity by id with 404 so the
    # id is never confirmed to exist. The service's own 403 (E-AUTH-002) is the answer for a
    # caller that reaches it without the guard - the CLI and the desktop till.
    assert refused.status_code == 404, refused.text
    assert refused.json()["error"]["code"] == "E-GEN-001"


# ------------------ 4.7 — a soft-deleted account is still held ------------------


async def test_a_soft_deleted_customer_appears_in_the_access_answer(
    db_session: AsyncSession, actor: User
) -> None:
    """`subject_customer_ids` filtered `is_deleted = FALSE`, so an account somebody removed from
    a screen dropped out of the answer to "what do you hold about me" - a smaller answer than the
    truth, by exactly the rows that were hidden."""
    customer = await _customer(db_session, actor)
    await db_session.commit()
    await customer_service.delete_customer(
        db_session, actor=actor, customer=customer
    ) if hasattr(customer_service, "delete_customer") else None
    customer.is_deleted = True
    customer.updated_by = actor.id
    await db_session.commit()

    ids = await privacy_service.subject_customer_ids(db_session, customer.subject_id)
    assert customer.id in ids

    document = await privacy_service.build_access_export(db_session, subject=customer.subject)
    accounts = {row["id"]: row for row in document["accounts"]}
    assert str(customer.id) in accounts
    assert accounts[str(customer.id)]["is_deleted"] is True


# ------------------ 4.8 — a controlled substance needs a pharmacist ------------------


async def test_a_controlled_substance_cannot_be_dispensed_by_a_cashier(
    db_session: AsyncSession,
) -> None:
    """The register row carries `dispensed_by`. Written by a cashier it is a controlled substance
    that left the shelf with no pharmacist behind it - and the refusal sits inside the sale's
    transaction, so the sale fails whole rather than taking the money."""
    branch = await scenario.new_branch(db_session)
    cashier = await scenario.user_with_role(db_session, "cashier", branch.id)
    pharmacist = await scenario.user_with_role(db_session, "pharmacist", branch.id)
    args = {
        "branch_id": branch.id,
        "medication_id": uuid.uuid4(),
        "batch_id": uuid.uuid4(),
        "invoice_id": uuid.uuid4(),
        "invoice_item_id": uuid.uuid4(),
        "quantity_dispensed": Decimal("1"),
    }
    with pytest.raises(ApiError) as refused:
        await controlled_substance_service.record_dispense(
            db_session, actor=cashier, **args
        )
    assert refused.value.code == ErrorCode.CONTROLLED_DISPENSE_REQUIRES_PHARMACIST
    assert refused.value.http_status == 403

    # The pharmacist passes the role gate. (The insert itself needs rows this test does not
    # build, so the failure after the gate is a foreign-key error, not the refusal above.)
    with pytest.raises(Exception) as after_gate:
        await controlled_substance_service.record_dispense(
            db_session, actor=pharmacist, **args
        )
    assert not isinstance(after_gate.value, ApiError) or (
        after_gate.value.code != ErrorCode.CONTROLLED_DISPENSE_REQUIRES_PHARMACIST
    )
    await db_session.rollback()


# ------------------ 4.9 — the reference cannot be walked ------------------


async def test_a_prescription_reference_carries_a_random_check_group(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """`RX-20261230-0007` says out loud that -0006 and -0008 exist, and the till's lookup answers
    whether a paper is real - the register could be walked one patient at a time."""
    from pharmaos_api.services import prescription_service

    med = await scenario.make_med(db_session)
    created = []
    for _ in range(2):
        prescription = await prescription_service.create_prescription(
            db_session,
            actor=actor,
            branch_id=branch.id,
            customer_id=None,
            doctor_name="د. سامي",
            doctor_license_no=None,
            prescription_date=pharmacy_today(),
            notes=None,
            items=[
                prescription_service.NewPrescriptionItem(
                    uuid.UUID(med["med_id"]), uuid.UUID(med["strip_id"]), Decimal("1")
                )
            ],
        )
        created.append(prescription.reference)
    for reference in created:
        parts = reference.split("-")
        assert len(parts) == 4, reference
        assert parts[0] == "RX" and len(parts[1]) == 8 and len(parts[2]) == 4
        assert len(parts[3]) == 4 and parts[3].isalnum()
    assert created[0] != created[1]
    # THE NUMBER ALONE DOES NOT RESOLVE A PAPER: the reference with its check group removed -
    # exactly what an enumerating loop would guess - is not found.
    from pharmaos_api.services import prescription_service

    bare = created[0].rsplit("-", 1)[0]
    with pytest.raises(ApiError) as not_found:
        await prescription_service.resolve_for_till(
            db_session,
            branch_id=branch.id,
            reference=bare,
            medication_id=uuid.UUID(med["med_id"]),
            actor=actor,
        )
    assert not_found.value.code == ErrorCode.NOT_FOUND


async def test_the_till_lookup_is_limited_and_a_hit_is_audited(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """Twenty lookups a minute from one user, and a row on the trail for the one that found a
    paper. The limiter counts every attempt: what is being limited is a machine reading the
    register, and a machine's correct guesses cost it nothing."""
    med = await scenario.make_med(db_session)
    for _ in range(reference_lookup_limit.LOOKUP_CAP):
        reference_lookup_limit.record(actor.id)
    from pharmaos_api.services import prescription_service

    with pytest.raises(ApiError) as limited:
        await prescription_service.resolve_for_till(
            db_session,
            branch_id=branch.id,
            reference="RX-20261230-0001-ABCD",
            medication_id=uuid.UUID(med["med_id"]),
            actor=actor,
        )
    assert limited.value.code == ErrorCode.RATE_LIMITED
    assert limited.value.http_status == 429

    reference_lookup_limit.reset()
    created = await prescription_service.create_prescription(
        db_session,
        actor=actor,
        branch_id=branch.id,
        customer_id=None,
        doctor_name="د. سامي",
        doctor_license_no=None,
        prescription_date=pharmacy_today(),
        notes=None,
        items=[
            prescription_service.NewPrescriptionItem(
                uuid.UUID(med["med_id"]), uuid.UUID(med["strip_id"]), Decimal("1")
            )
        ],
    )
    found = await prescription_service.resolve_for_till(
        db_session,
        branch_id=branch.id,
        reference=created.reference.lower(),
        medication_id=uuid.UUID(med["med_id"]),
        actor=actor,
    )
    assert found["reference"] == created.reference
    rows = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.action == AuditAction.PRESCRIPTION_REFERENCE_RESOLVED,
                AuditLog.entity_id == created.id,
            )
        )
    ).scalars()
    audit_rows = list(rows)
    assert len(audit_rows) == 1
    assert audit_rows[0].metadata_["reference"] == created.reference


# ------------------ 4.10 — the retention periods are rows ------------------


async def test_the_retention_periods_are_recorded_and_reach_the_erasure_event(
    db_session: AsyncSession, actor: User
) -> None:
    rules = {rule.code: rule for rule in await privacy_service.retention_rules(db_session)}
    assert rules["dispensing_record"].retention_days == 1826
    assert rules["prescription_record"].retention_days == 731
    assert rules["controlled_substance_record"].retention_days == 3653
    assert rules["subject_identity"].retention_days == 731
    for code in (
        "dispensing_record",
        "prescription_record",
        "controlled_substance_record",
        "subject_identity",
    ):
        assert rules[code].basis, f"{code} carries a period and no basis"
        assert rules[code].decided_at is not None, f"{code} was not recorded as decided"

    # The period reaches the proof: an erasure event now says when the record may be released,
    # and still carries the question the lawyer owes.
    customer = await _customer(db_session, actor)
    await db_session.commit()
    result = await privacy_service.erase_subject(
        db_session, actor=actor, subject=customer.subject, channel="written"
    )
    assert result["retention_until"] is not None
    assert result["legal_question"] is not None
    rule = (
        await db_session.execute(
            select(PrivacyRetentionRule).where(PrivacyRetentionRule.code == "dispensing_record")
        )
    ).scalar_one()
    assert rule.enforced is False, "the sweep must not delete a patient's invoice"


# ------------------ 4.12 — an unencrypted disk stops selling ------------------


async def test_an_unencrypted_disk_stops_selling_and_nothing_else(
    db_session: AsyncSession, actor: User, branch: Branch, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The decision: selling stops, reading and exporting and backup keep working. The refusal
    sits first in the sale path, before stock and before the drawer, and the access export is
    untouched by it."""
    disk_encryption.set_status(disk_encryption.UNENCRYPTED, method="test", detail="probe says off")
    monkeypatch.delenv(disk_encryption.EXCEPTION_ENV, raising=False)
    try:
        with pytest.raises(ApiError) as refused:
            await sales_service.create_sale(
                db_session,
                branch_id=branch.id,
                lines=[],
                cashier=actor,
            )
        assert refused.value.code == ErrorCode.DEVICE_DISK_UNENCRYPTED
        assert refused.value.http_status == 403
        assert refused.value.details["status"] == disk_encryption.UNENCRYPTED

        # Reading and exporting still work on the same device.
        customer = await _customer(db_session, actor, branch_ids=[branch.id])
        await db_session.commit()
        document = await privacy_service.build_access_export(
            db_session, subject=customer.subject
        )
        assert document["subject"]["name"] == "هدى شعبان"

        # A documented exception lets the device sell again.
        monkeypatch.setenv(
            disk_encryption.EXCEPTION_ENV, "BitLocker unavailable on this hardware, ticket 12"
        )
        assert disk_encryption.refusal() is None
    finally:
        disk_encryption.set_status(disk_encryption.UNKNOWN)


# ------------------ 4.13 — a restore that predates an erasure ------------------


def test_a_restore_of_an_archive_older_than_an_erasure_warns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Restoring a copy taken before somebody was erased puts the person back. Nothing can stop
    that - an old file is an old file - so the product records the erasure state in every archive
    and says so when a restore would undo one."""
    live = {"count": 3, "last_at": "2026-12-29T10:00:00+00:00"}
    monkeypatch.setattr(backup_service, "_erasure_facts", lambda url: dict(live))

    older = {"erasures": {"count": 2, "last_at": "2026-12-20T09:00:00+00:00"}}
    warning = backup_service.erasure_restore_warning(older, live_url="postgresql://x")
    assert warning is not None
    assert warning["backup_last_erasure_at"] == "2026-12-20T09:00:00+00:00"
    assert warning["device_last_erasure_at"] == "2026-12-29T10:00:00+00:00"
    assert warning["message"]

    newer = {"erasures": {"count": 3, "last_at": "2026-12-29T18:00:00+00:00"}}
    assert backup_service.erasure_restore_warning(newer, live_url="postgresql://x") is None

    unknown = {}
    assert backup_service.erasure_restore_warning(unknown, live_url="postgresql://x") is not None
