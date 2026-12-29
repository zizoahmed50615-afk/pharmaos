"""PDPL subject rights: erasure, access, consent, retention (20261220000400).

Five claims, one test each, and each one fails on the tree before this change:

  1. the identifiers live on the subject, not on the row the invoice points at;
  2. erasure scrubs every direct identifier and writes an event that says what was kept;
  3. one export answers "what do you hold about me" in a document a pharmacist can hand over;
  4. consent is a row naming the notice version, and withdrawal needs a reason;
  5. the retention clock purges what has a period, refuses to invent one, and runs on boot.

The two legal questions (is a dispensing record sensitive personal data; does tax or
dispensing-record law give a basis independent of consent) are NOT answered here: the tests
assert that the open question is carried into the erasure event rather than guessed.
"""

import uuid

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    AuditLog,
    Branch,
    Customer,
    DataSubject,
    PrivacyRetentionRun,
    Role,
    ShortageItem,
    SubjectAccessExport,
    SubjectConsent,
    SubjectErasureEvent,
    User,
    UserBranch,
)
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import customer_service, privacy_service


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


def _unique_identifiers() -> tuple[str, str, str]:
    """A phone, a national id and an insurance number no other test has used.

    WHY GENERATED RATHER THAN FIXED. These three are UNIQUE in the schema, and the suite's database
    is shared across the tests in this file, so two tests that each created "01000000123" meant the
    second failed with CUSTOMER_DUPLICATE - a failure about the fixture, reported as a failure of
    the product. Nine tests here call _customer with the defaults, so the collision was sure on
    every run after the first. A test that creates what it reads cannot collide with a test that has
    not run yet, and the assertions below read the values back off the row they created.
    """
    n = uuid.uuid4().int
    # 11 digits starting 01 (an Egyptian mobile), 14 starting 2 (a national id), both unique.
    return f"01{n % 10**9:09d}", f"2{n % 10**13:013d}", f"INS-{n % 10**8:08d}"


async def _customer(
    db_session: AsyncSession,
    actor: User,
    *,
    name: str = "منى عبد الرحمن",
    phone: str | None = None,
    national_id: str | None = None,
    insurance_number: str | None = None,
    notes: str = "ابنة الجيران",
) -> Customer:
    phone, national_id, insurance_number = (
        _unique_identifiers()
        if phone is None or national_id is None or insurance_number is None
        else (phone, national_id, insurance_number)
    )
    return await customer_service.create_customer(
        db_session,
        actor=actor,
        name=name,
        phone=phone,
        national_id=national_id,
        insurance_number=insurance_number,
        notes=notes,
    )


# 1 ---------------------------------------------------------------------------


async def test_identifiers_live_on_the_subject_not_the_transaction_row(
    db_session: AsyncSession, actor: User
) -> None:
    phone, national_id, insurance = _unique_identifiers()
    customer = await _customer(
        db_session, actor, phone=phone, national_id=national_id, insurance_number=insurance
    )

    subject = customer.subject
    assert subject.full_name == "منى عبد الرحمن"
    assert subject.phone == phone
    assert subject.status == "active" and subject.anonymised_at is None
    assert len(subject.subject_token) == 32

    # The transaction-facing table no longer holds a name, a phone or a ciphertext: there is
    # one home for an identifier, and it is not the row an invoice points at.
    columns = set(
        (
            await db_session.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'customers'"
                )
            )
        ).scalars()
    )
    for gone in (
        "name",
        "phone",
        "national_id_encrypted",
        "insurance_number_encrypted",
        "notes",
    ):
        assert gone not in columns, f"customers.{gone} still exists - two homes for a name"

    # The API shape did not change: the detail read still answers with the name and the phone,
    # decrypted, read through the subject.
    view = customer_service.detail(customer)
    assert view["name"] == "منى عبد الرحمن"
    assert view["phone"] == phone
    # THE IDENTIFIER IS WITHHELD FROM A READ THAT DID NOT ASK TO REVEAL, and this assertion used to
    # claim the opposite: it expected the national id from a plain detail() call, which the service
    # documents as returning None unless `reveal_pii` is set (customer_service.detail). It never
    # failed because the test died earlier on the duplicate-identifier fixture - the collision hid a
    # assertion behind a broken one. The claim worth making is both halves: withheld by default,
    # decrypted through the subject when the caller asks.
    assert view["national_id"] is None
    assert view["identifiers_withheld"] is True
    revealed = customer_service.detail(customer, reveal_pii=True)
    assert revealed["national_id"] == national_id
    assert revealed["insurance_number"] == insurance
    assert view["is_anonymised"] is False
    assert view["subject_id"] == str(subject.id)


# 2 ---------------------------------------------------------------------------


async def test_erasure_scrubs_every_identifier_and_writes_the_event(
    db_session: AsyncSession, actor: User
) -> None:
    customer = await _customer(db_session, actor)
    subject_id = customer.subject_id
    token = customer.subject.subject_token

    result = await privacy_service.erase_subject(
        db_session,
        actor=actor,
        subject=customer.subject,
        channel="written",
        reference="طلب موقع ٢٠/١٢",
        note="asked at the counter",
    )

    subject = (
        await db_session.execute(select(DataSubject).where(DataSubject.id == subject_id))
    ).scalar_one()
    assert subject.status == "anonymised" and subject.anonymised_at is not None
    assert subject.full_name is None
    assert subject.phone is None
    assert subject.national_id_encrypted is None
    assert subject.insurance_number_encrypted is None
    assert subject.notes is None
    assert subject.subject_token == token  # the reference survives the erasure

    # The account is a closed shell, not a dangling reference.
    account = (
        await db_session.execute(select(Customer).where(Customer.id == customer.id))
    ).scalar_one()
    assert account.is_active is False
    assert account.subject_id == subject_id

    # The proof: when, by whom, on what request, what was cleared, what was kept and on what
    # basis. The basis is the OPEN QUESTION, because no lawyer has answered it - the event
    # records that honestly instead of inventing a period.
    event = (
        await db_session.execute(
            select(SubjectErasureEvent).where(SubjectErasureEvent.subject_id == subject_id)
        )
    ).scalar_one()
    assert event.subject_token == token
    assert event.performed_by == actor.id
    assert event.request_id is not None
    assert event.identifiers_scrubbed["full_name"] is True
    assert event.identifiers_scrubbed["national_id"] is True
    # THE PERIOD IS DECIDED NOW (plan 4.10, 30 Dec 2026: invoices and tax five years), and the
    # lawyer's question is still on the row beside it. Before that decision this event answered
    # "kept until: nothing decided", which is what a pharmacy cannot say to a patient or an
    # inspector. Both facts are asserted, because dropping the question would read as "settled by
    # law" and dropping the date would read as "not decided".
    assert event.legal_basis == "tax_law_record_keeping"
    assert event.legal_question is not None and "dispensing record" in event.legal_question
    assert event.retention_until is not None
    retained = {row["code"]: row for row in event.retained}
    assert "dispensing_record" in retained
    assert retained["dispensing_record"]["basis"] == "tax_law_record_keeping"
    assert retained["dispensing_record"]["retention_until"] is not None
    assert retained["dispensing_record"]["legal_question"] is not None

    # It is audited, and the audit row carries the token rather than the name. Scoped to
    # THIS subject: the suite runs on a database other tests have already written to, so a
    # count over every erasure ever recorded asserts that the database is empty, not that
    # this erasure was audited - and it fails the moment anything else has run.
    audit = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.action == "subject.erased", AuditLog.entity_id == subject.id
            )
        )
    ).scalars()
    audit_rows = list(audit)
    assert len(audit_rows) == 1
    assert audit_rows[0].metadata_["subject_token"] == token
    assert "منى" not in str(audit_rows[0].metadata_)

    # The result the screen shows is the same list the event carries.
    assert result["legal_question"] == event.legal_question
    assert {row["code"] for row in result["retained"]} >= {"dispensing_record"}

    # Erasing twice is refused: the second call would rewrite the record of the first.
    with pytest.raises(ApiError) as twice:
        await privacy_service.erase_subject(
            db_session, actor=actor, subject=subject, channel="phone"
        )
    assert twice.value.code == ErrorCode.SUBJECT_ALREADY_ERASED


async def test_the_database_refuses_a_half_erased_subject(
    db_session: AsyncSession, actor: User
) -> None:
    """The constraint, not the service, is the last line: an 'anonymised' row with a name in
    it is a person everybody thinks was forgotten."""
    customer = await _customer(db_session, actor)
    with pytest.raises(IntegrityError):
        await db_session.execute(
            text(
                "UPDATE data_subjects SET status = 'anonymised', anonymised_at = NOW(), "
                "full_name = 'منى' WHERE id = :i"
            ).bindparams(i=customer.subject_id)
        )
    await db_session.rollback()


async def test_an_erased_person_cannot_be_edited_back(
    db_session: AsyncSession, actor: User
) -> None:
    customer = await _customer(db_session, actor)
    await privacy_service.erase_subject(
        db_session, actor=actor, subject=customer.subject, channel="in_person"
    )
    with pytest.raises(ApiError) as refused:
        await customer_service.update_customer(
            db_session, actor=actor, customer=customer, updates={"name": "منى تاني"}
        )
    assert refused.value.code == ErrorCode.SUBJECT_ALREADY_ERASED
    # Anything that is not an identifier still moves: the account is not frozen.
    await customer_service.update_customer(
        db_session, actor=actor, customer=customer, updates={"is_active": False}
    )


# 3 ---------------------------------------------------------------------------


async def test_access_export_answers_what_we_hold_in_one_document(
    db_session: AsyncSession, actor: User
) -> None:
    national_id, insurance = _unique_identifiers()[1:]
    customer = await _customer(
        db_session,
        actor,
        phone=_unique_identifiers()[0],
        national_id=national_id,
        insurance_number=insurance,
    )
    subject = customer.subject

    await privacy_service.record_consent(
        db_session,
        actor=actor,
        subject=subject,
        purpose="processing",
        notice_code="pharmacy_privacy_notice",
        notice_version=1,
        granted_via="counter",
    )

    document = await privacy_service.build_access_export(db_session, subject=subject)

    assert document["subject"]["name"] == "منى عبد الرحمن"
    assert document["subject"]["national_id"] == national_id
    assert document["subject"]["insurance_number"] == insurance
    assert len(document["accounts"]) == 1
    assert document["consents"][0]["notice_version"] == 1
    # Every class the pharmacy keeps is named, including the ones it has no period for.
    codes = {row["code"] for row in document["retention"]}
    assert {"dispensing_record", "prescription_record", "shortage_contact_details"} <= codes

    csv_text = privacy_service.export_as_csv(document)
    assert "section,item,field,value" in csv_text.splitlines()[0]
    assert "منى عبد الرحمن" in csv_text

    payload = csv_text.encode("utf-8")
    record = await privacy_service.record_export(
        db_session,
        actor=actor,
        subject=subject,
        document=document,
        export_format="csv",
        payload=payload,
    )
    row = (
        await db_session.execute(
            select(SubjectAccessExport).where(SubjectAccessExport.id == uuid.UUID(record["id"]))
        )
    ).scalar_one()
    assert row.byte_size == len(payload)
    assert row.produced_by == actor.id
    # A copy left the device, so the trail says so - scoped to this subject, for the same
    # reason as the erasure row above.
    exported = list(
        (
            await db_session.execute(
                select(AuditLog).where(
                    AuditLog.action == "subject.data_exported", AuditLog.entity_id == subject.id
                )
            )
        ).scalars()
    )
    assert len(exported) == 1
    assert exported[0].metadata_["sha256"] == record["sha256"]


# 4 ---------------------------------------------------------------------------


async def test_consent_names_the_notice_version_and_withdrawal_needs_a_reason(
    db_session: AsyncSession, actor: User
) -> None:
    customer = await _customer(db_session, actor)
    subject = customer.subject

    consent = await privacy_service.record_consent(
        db_session,
        actor=actor,
        subject=subject,
        purpose="processing",
        notice_code="pharmacy_privacy_notice",
        notice_version=1,
        granted_via="counter",
        evidence_ref="توقيع على الإشعار الورقي",
    )
    assert consent["notice_version"] == 1

    # A second live consent for the same purpose would overwrite the notice version the person
    # actually accepted, so it is refused rather than silently replaced.
    with pytest.raises(ApiError) as duplicate:
        await privacy_service.record_consent(
            db_session,
            actor=actor,
            subject=subject,
            purpose="processing",
            notice_code="pharmacy_privacy_notice",
            notice_version=1,
            granted_via="phone",
        )
    assert duplicate.value.code == ErrorCode.CONSENT_ALREADY_RECORDED

    # An unknown notice version is refused: consent to words we cannot show is not consent.
    with pytest.raises(ApiError) as unknown:
        await privacy_service.record_consent(
            db_session,
            actor=actor,
            subject=subject,
            purpose="marketing",
            notice_code="pharmacy_privacy_notice",
            notice_version=99,
            granted_via="phone",
        )
    assert unknown.value.code == ErrorCode.NOTICE_VERSION_UNKNOWN

    with pytest.raises(ApiError):
        await privacy_service.withdraw_consent(
            db_session, actor=actor, subject=subject, purpose="processing", reason="   "
        )

    withdrawn = await privacy_service.withdraw_consent(
        db_session, actor=actor, subject=subject, purpose="processing", reason="طلب شفهي"
    )
    assert withdrawn["withdrawn_at"] is not None

    # The withdrawn consent is history, not an absence.
    rows = list(
        (
            await db_session.execute(
                select(SubjectConsent).where(SubjectConsent.subject_id == subject.id)
            )
        ).scalars()
    )
    assert len(rows) == 1
    assert rows[0].withdrawn_at is not None
    assert rows[0].withdrawal_reason == "طلب شفهي"


# 5 ---------------------------------------------------------------------------


async def test_retention_purges_what_has_a_period_and_names_what_it_cannot(
    db_session: AsyncSession, owner_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The two ageing steps below run on the OWNER connection (2026-12-21).

    Manufacturing the past means ALTER TABLE ... DISABLE TRIGGER and an UPDATE of
    created_at/updated_at on rows the serving role may not rewrite. That is the
    setup of a clock, not the product's behaviour: the retention sweep, the rules
    and every assertion stay on db_session, which is app_user.
    """
    customer = await _customer(db_session, actor)

    # A restock request: the name and phone exist only to make one phone call.
    old_request = ShortageItem(
        branch_id=branch.id,
        kind="pharmacy",
        source="customer_request",
        name_text="فيتامين د",
        customer_name="منى عبد الرحمن",
        customer_phone="01000000123",
    )
    fresh_request = ShortageItem(
        branch_id=branch.id,
        kind="pharmacy",
        source="customer_request",
        name_text="حديد",
        customer_name="سمير",
        customer_phone="01000000999",
    )
    db_session.add_all([old_request, fresh_request])
    await db_session.commit()
    await owner_session.execute(
        text(
            # BOTH COLUMNS, AND THE TOUCH TRIGGER OFF. The sweep requires created_at AND
            # updated_at to be past the period, so a pharmacist who re-entered a phone number
            # this morning keeps it - but trg_shortage_items_touch rewrites updated_at on every
            # UPDATE, so a row cannot be aged by updating it. The trigger is disabled for the
            # one statement that manufactures the past, and re-enabled in the same breath.
            "ALTER TABLE shortage_items DISABLE TRIGGER trg_shortage_items_touch"
        )
    )
    await owner_session.execute(
        text(
            "UPDATE shortage_items SET created_at = NOW() - INTERVAL '120 days',"
            " updated_at = NOW() - INTERVAL '120 days' WHERE id = :i"
        ).bindparams(i=old_request.id)
    )
    await owner_session.execute(
        text("ALTER TABLE shortage_items ENABLE TRIGGER trg_shortage_items_touch")
    )
    await owner_session.commit()

    # An export record older than its 730-day period.
    stale_export = SubjectAccessExport(subject_id=customer.subject_id, format="json", byte_size=10)
    db_session.add(stale_export)
    await db_session.commit()
    await owner_session.execute(
        text(
            "UPDATE subject_access_exports SET produced_at = NOW() - INTERVAL '800 days' "
            "WHERE id = :i"
        ).bindparams(i=stale_export.id)
    )
    await owner_session.commit()

    rules = {rule.code: rule for rule in await privacy_service.retention_rules(db_session)}
    eligible = {}
    for code, sql in (
        (
            "shortage_contact_details",
            "SELECT COUNT(*) FROM shortage_items WHERE created_at < NOW()"
            " - make_interval(days => :d)"
            " AND updated_at < NOW() - make_interval(days => :d)"
            " AND (customer_name IS NOT NULL OR customer_phone IS NOT NULL)",
        ),
        (
            "access_export_log",
            "SELECT COUNT(*) FROM subject_access_exports WHERE produced_at < NOW()"
            " - make_interval(days => :d)",
        ),
    ):
        eligible[code] = (
            await db_session.execute(text(sql), {"d": rules[code].retention_days})
        ).scalar_one()
    result = await privacy_service.run_retention_sweep(db_session, trigger="manual", actor=actor)
    by_code = {row["code"]: row for row in result["rules"]}
    # THE SWEEP IS GLOBAL BY DESIGN - it has no scope parameter - so the honest check is not
    # "it purged exactly one row" (that asserts the database held nothing else) but "it
    # purged exactly the rows that were eligible", counted here from the same rule periods
    # the sweep reads. That still fails if the sweep purges the wrong population, and it
    # passes on a database other tests have already written to.
    assert by_code["shortage_contact_details"]["purged"] == eligible["shortage_contact_details"], (
        "the sweep purged "
        f"{by_code['shortage_contact_details']['purged']} contact rows but "
        f"{eligible['shortage_contact_details']} were past the period"
    )
    assert by_code["access_export_log"]["purged"] == eligible["access_export_log"], (
        f"the sweep purged {by_code['access_export_log']['purged']} export records but "
        f"{eligible['access_export_log']} were past the period"
    )
    # The mandated classes are skipped BY NAME, with the question that keeps them waiting.
    assert by_code["dispensing_record"]["skipped"] is True
    assert "no retention period" in by_code["dispensing_record"]["reason"]

    await db_session.refresh(old_request)
    await db_session.refresh(fresh_request)
    assert old_request.customer_name is None and old_request.customer_phone is None
    assert fresh_request.customer_name == "سمير"  # inside its period, untouched

    # Every rule that ran left a row, including the ones that purged nothing: "we looked and
    # found nothing" is a different fact from "we never looked".
    runs = list((await db_session.execute(select(PrivacyRetentionRun))).scalars())
    codes = {run.rule_code for run in runs}
    assert {"shortage_contact_details", "dispensing_record", "consent_evidence"} <= codes
    assert all(run.trigger == "manual" for run in runs)


async def test_the_sweep_runs_at_boot(monkeypatch: pytest.MonkeyPatch) -> None:
    """The retention clock is not a document: something calls it, every time the device
    starts. Without this hook the periods would be a paragraph in a policy."""
    from pharmaos_api import main as api_main
    from pharmaos_api.services import privacy_service as privacy

    called: list[str] = []

    async def _fake_sweep(session, *, trigger, actor=None):  # type: ignore[no-untyped-def]
        called.append(trigger)
        return {"trigger": trigger, "rows_purged": 0, "rules": []}

    class _Settings:
        pharmaos_env = "production"

    class _Uow:
        async def __aenter__(self) -> object:
            return object()

        async def __aexit__(self, *exc: object) -> None:
            return None

    monkeypatch.setattr(privacy, "run_retention_sweep", _fake_sweep)
    monkeypatch.setattr("pharmaos_api.config.get_settings", lambda: _Settings())
    monkeypatch.setattr("pharmaos_api.db.unit_of_work", lambda: _Uow())

    await api_main._boot_retention_sweep()
    assert called == ["boot"]


# ---------------------------------- routes ----------------------------------


async def _seed_user(db_session: AsyncSession, role_code: str, branch_id: uuid.UUID) -> str:
    role = (
        await db_session.execute(select(Role).where(Role.code == role_code))
    ).scalar_one_or_none()
    if role is None:
        role = Role(code=role_code, name_ar=f"دور {role_code}", is_system=True)
        db_session.add(role)
        await db_session.flush()
    username = f"{role_code}_{uuid.uuid4().hex[:8]}"
    user = User(
        username=username,
        full_name=f"م {role_code}",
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


async def _login(client: httpx.AsyncClient, username: str) -> str:
    r = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "T3st@user!"}
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]["csrf_token"]


async def test_routes_erase_export_and_refuse_the_wrong_role(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    admin_username = await _seed_user(db_session, "super_admin", branch.id)
    admin_csrf = await _login(client, admin_username)
    created = await client.post(
        "/api/v1/customers",
        headers={"X-CSRF-Token": admin_csrf},
        json={"name": "عميل الطريق", "phone": "01100000000"},
    )
    assert created.status_code == 200, created.text
    customer_id = created.json()["data"]["id"]
    # subject_id is part of the response now that the schema declares it - it was computed
    # on every read and stripped by response_model, so the erase route had no way to be
    # addressed from a create. Read from the response AND held against the row, so a schema
    # that declares it while the service returns something else still fails.
    subject_id = created.json()["data"]["subject_id"]
    row_subject_id = (
        await db_session.execute(
            text("SELECT subject_id FROM customers WHERE id = :id"), {"id": customer_id}
        )
    ).scalar_one()
    assert str(row_subject_id) == subject_id

    # A cashier may record a consent but may not erase anybody.
    cashier_csrf = await _login(client, await _seed_user(db_session, "cashier", branch.id))
    refused = await client.post(
        f"/api/v1/subjects/{subject_id}/erasure",
        headers={"X-CSRF-Token": cashier_csrf},
        json={"channel": "in_person"},
    )
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "E-AUTH-002"

    consent = await client.post(
        f"/api/v1/subjects/{subject_id}/consents",
        headers={"X-CSRF-Token": cashier_csrf},
        json={
            "purpose": "processing",
            "notice_code": "pharmacy_privacy_notice",
            "notice_version": 1,
            "granted_via": "counter",
        },
    )
    assert consent.status_code == 200, consent.text

    # THE EXPORT IS NOT THE CASHIER'S TO MAKE. privacy.view is held by super_admin,
    # branch_manager and pharmacist, and by nobody else, so the session goes back to the
    # admin before asking for it - a cashier reading a person's whole file is the thing the
    # permission exists to prevent, and the client holds one session at a time.
    admin_csrf = await _login(client, admin_username)

    export = await client.get(f"/api/v1/subjects/{subject_id}/access-export?format=csv")
    assert export.status_code == 200
    assert "text/csv" in export.headers["content-type"]
    assert "attachment" in export.headers["content-disposition"]
    assert "عميل الطريق" in export.text

    erased = await client.post(
        f"/api/v1/subjects/{subject_id}/erasure",
        headers={"X-CSRF-Token": admin_csrf},
        json={"channel": "written", "reference": "طلب ١٢"},
    )
    assert erased.status_code == 200, erased.text
    assert erased.json()["data"]["identifiers_scrubbed"]["full_name"] is True

    # The customer read still resolves, and says plainly that the person is gone.
    detail = await client.get(f"/api/v1/customers/{customer_id}")
    assert detail.status_code == 200
    # ABSENT, NOT NULL. The route answers with response_model_exclude_none, the same way it omits
    # the identifiers a caller may not see, so an erased person's name is a missing key rather than
    # a null one. `is_anonymised` is the fact this test is about; the missing name is how the schema
    # renders a legal absence. Asserting only the absence would pass for a payload that dropped the
    # field by accident.
    assert "name" not in detail.json()["data"]
    assert detail.json()["data"]["is_anonymised"] is True
