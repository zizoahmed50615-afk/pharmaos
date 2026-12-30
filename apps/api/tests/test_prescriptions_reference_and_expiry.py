"""A prescription a person can cite, a cashier who can link one, and an expiry that is derived.

Three defects the prescriptions lane left open on 20 December 2026, in the order they were fixed:

1. NO HUMAN REFERENCE. The only identifier was a UUID, so the paper could not be quoted and a
   cashier had nothing to type. Every prescription now carries RX-YYYYMMDD-NNNN, allocated per
   branch from the same counter the invoices use.

2. THE CASHIER COULD NOT SELL. `prescriptions.view` is granted to three roles and not to cashier,
   the POS picker listed prescriptions through that permission, and the till disables Pay until a
   prescription-only line is linked - so a cashier could not complete that sale at all. The fix is
   a scoped permission (`prescriptions.dispense`) and a lookup that answers for ONE named
   medication. Both directions are proved here: the sale completes, and the register stays shut.

3. EXPIRY WAS NEVER DERIVED. `expired` was a filter option nothing could produce, so a September
   prescription still read «قيد الانتظار» and looked dispensable. `valid_until` is stamped at
   creation and the effective status is derived against the pharmacy's business day.

These tests run against a real PostgreSQL (the QA cluster), not a stub: the two API fields that had
only ever been checked against types and frames - `customer_name` and `remaining_lines` - are read
back here from rows the database actually returned.
"""

import asyncio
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
    MedicationPackaging,
    Prescription,
    User,
)
from pharmaos_api.services import (
    customer_service,
    inventory_service,
    prescription_service,
    sales_service,
)
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer_for_username
from tests.test_alerts_m6 import _login, _seed_role_user

_CONCURRENT_CREATES = 8


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture(autouse=True)
async def _drawer(db_session: AsyncSession, actor: User, branch: Branch) -> None:
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, actor, branch.id)


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _make_med(
    db_session: AsyncSession, *, requires_prescription: bool = True, price: str = "50.00"
) -> tuple[str, str]:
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
        requires_prescription=requires_prescription,
    )
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        qty_in_parent=None,
        selling_price=Decimal(price),
        is_default_sale=True,
    )
    db_session.add(box)
    await db_session.commit()
    return str(med.id), str(box.id)


async def _receive(db_session, actor, branch, med_id, *, qty="100"):  # type: ignore[no-untyped-def]
    await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=uuid.UUID(med_id),
        batch_number=f"B-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal(qty),
        purchase_price=Decimal("1.00"),
    )


async def _make_prescription(
    db_session,  # type: ignore[no-untyped-def]
    actor,
    branch,
    med_id: str,
    pkg_id: str,
    *,
    qty: str = "5",
    written_on: dt.date | None = None,
    customer_id: uuid.UUID | None = None,
    extra_items: list[tuple[str, str, str]] | None = None,
) -> Prescription:
    items = [
        prescription_service.NewPrescriptionItem(uuid.UUID(med_id), uuid.UUID(pkg_id), Decimal(qty))
    ]
    for other_med, other_pkg, other_qty in extra_items or []:
        items.append(
            prescription_service.NewPrescriptionItem(
                uuid.UUID(other_med), uuid.UUID(other_pkg), Decimal(other_qty)
            )
        )
    return await prescription_service.create_prescription(
        db_session,
        actor=actor,
        branch_id=branch.id,
        customer_id=customer_id,
        doctor_name="د. أحمد سمير",
        doctor_license_no="LIC-123",
        prescription_date=written_on or pharmacy_today(),
        notes="حساسية من البنسلين",
        items=items,
    )


async def _item_id(db_session: AsyncSession, prescription_id: uuid.UUID) -> uuid.UUID:
    from pharmaos_api.models import PrescriptionItem

    return (
        (
            await db_session.execute(
                select(PrescriptionItem.id).where(
                    PrescriptionItem.prescription_id == prescription_id
                )
            )
        )
        .scalars()
        .first()
    )  # type: ignore[no-any-return]


# ------------------------------- 1. the reference -------------------------------


#: The characters a check group is drawn from (Crockford's alphabet: no 1/I/l, 0/O or 5/S), so a
#: reference can be read off the paper and typed from a phone call without a guess.
_CHECK_ALPHABET = set("0123456789ABCDEFGHJKMNPQRSTVWXYZ")


def _number_and_check(reference: str) -> tuple[str, str]:
    """The allocated number and the check group of a printed reference.

    A REFERENCE IS NOT A SEQUENCE (plan 4.9, decided 30 Dec 2026): `RX-20261230-0007` says out loud
    that -0006 and -0008 exist, so the register could be walked with a for-loop and the till's
    lookup answers whether a paper is real. The number stays - it keeps the document ordering and
    the daily count a pharmacist says out loud - and four characters from the check alphabet make
    one guess cost 32^4 tries against a number the attacker also has to get right.
    """
    number, _, check = reference.rpartition("-")
    return number, check


async def test_reference_is_allocated_per_branch_and_local_day(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """RX-YYYYMMDD-NNNN-XXXX: counted per branch, restarting on a new branch, check group random."""
    med_id, pkg_id = await _make_med(db_session)
    first = await _make_prescription(db_session, actor, branch, med_id, pkg_id)
    second = await _make_prescription(db_session, actor, branch, med_id, pkg_id)

    day = pharmacy_today()
    first_number, first_check = _number_and_check(first.reference)
    second_number, second_check = _number_and_check(second.reference)
    assert first_number == f"RX-{day:%Y%m%d}-0001", first.reference
    assert second_number == f"RX-{day:%Y%m%d}-0002", second.reference
    # The check group is four characters of the alphabet, and it is not the number repeated.
    for check in (first_check, second_check):
        assert len(check) == 4, check
        assert set(check) <= _CHECK_ALPHABET, check
    assert first.reference != second.reference

    # A second branch has its own sequence: the number is unique INSIDE a branch, which is the
    # scope a till resolves in.
    other = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(other)
    await db_session.commit()
    elsewhere = await _make_prescription(db_session, actor, other, med_id, pkg_id)
    other_number, other_check = _number_and_check(elsewhere.reference)
    assert other_number == f"RX-{day:%Y%m%d}-0001", elsewhere.reference
    assert other_number == first_number  # same number, different branch
    assert len(other_check) == 4 and set(other_check) <= _CHECK_ALPHABET, elsewhere.reference


async def test_concurrent_creates_take_distinct_references(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """'By construction' is not evidence: eight creates at once, then read what the database got.

    The allocation is one INSERT ... ON CONFLICT DO UPDATE ... RETURNING whose row lock is held
    until the transaction ends, so concurrent creates serialise on the counter row. If they did
    not, the UNIQUE(branch_id, reference) index would refuse one of them and this would be eight
    200s short of eight distinct numbers.
    """
    med_id, pkg_id = await _make_med(db_session)
    csrf = await _login(client, await _seed_role_user(db_session, "pharmacist", branch.id))
    body = {
        "branch_id": str(branch.id),
        "doctor_name": "د. منى",
        "prescription_date": pharmacy_today().isoformat(),
        "items": [{"medication_id": med_id, "packaging_id": pkg_id, "quantity": "10"}],
    }

    responses = await asyncio.gather(
        *(
            client.post("/api/v1/prescriptions", headers={"X-CSRF-Token": csrf}, json=body)
            for _ in range(_CONCURRENT_CREATES)
        )
    )
    assert [r.status_code for r in responses] == [200] * _CONCURRENT_CREATES, [
        r.text for r in responses if r.status_code != 200
    ]
    references = [r.json()["data"]["reference"] for r in responses]
    assert (
        len(set(references)) == _CONCURRENT_CREATES
    ), f"duplicate references: {sorted(references)}"

    day = pharmacy_today()
    # THE NUMBER IS THE THIRD FIELD, not the last: the check group rides after it, so a reader that
    # splits on the final dash reads four random characters as a sequence.
    suffixes = sorted(int(_number_and_check(ref)[0].rsplit("-", 1)[1]) for ref in references)
    assert suffixes == list(range(1, _CONCURRENT_CREATES + 1)), suffixes
    assert all(ref.startswith(f"RX-{day:%Y%m%d}-") for ref in references), references
    assert all(
        len(check) == 4 and set(check) <= _CHECK_ALPHABET
        for _number, check in (_number_and_check(ref) for ref in references)
    ), references

    rows = (
        await db_session.execute(
            text(
                "SELECT count(*), count(DISTINCT reference) FROM prescriptions WHERE branch_id = :b"
            ),
            {"b": branch.id},
        )
    ).one()
    assert (rows[0], rows[1]) == (_CONCURRENT_CREATES, _CONCURRENT_CREATES)

    counter = (
        await db_session.execute(
            text(
                "SELECT last_value FROM document_number_counters "
                "WHERE branch_id = :b AND doc_type = 'prescription'"
            ),
            {"b": branch.id},
        )
    ).scalar_one()
    assert int(counter) == _CONCURRENT_CREATES


async def test_reference_is_stable_and_the_register_row_carries_it(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The printed number and the row cannot drift, and the register row states it.

    This is also the first time `customer_name` and `remaining_lines` are read from rows a
    database actually returned rather than from a type and a frame: the register row must name the
    patient and count the lines that still have something on them.
    """
    med_id, pkg_id = await _make_med(db_session)
    other_med_id, other_pkg_id = await _make_med(db_session)
    await _receive(db_session, actor, branch, med_id)
    customer = await customer_service.create_customer(db_session, actor=actor, name="سلمى محمود")
    prescription = await _make_prescription(
        db_session,
        actor,
        branch,
        med_id,
        pkg_id,
        qty="4",
        customer_id=customer.id,
        extra_items=[(other_med_id, other_pkg_id, "2")],
    )

    detail = await prescription_service.get_prescription_out(db_session, prescription.id)
    assert detail["reference"] == prescription.reference
    expected_valid_until = prescription.prescription_date + dt.timedelta(
        days=prescription_service.PRESCRIPTION_VALIDITY_DAYS
    )
    assert detail["valid_until"] == expected_valid_until.isoformat()

    # Dispense one whole line, so "remaining lines" is a count of what is left and not of what
    # exists: two lines written, one fulfilled.
    item_id = await _item_id(db_session, prescription.id)
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[
            SaleLine(
                quantity=Decimal(4),
                barcode=None,
                medication_id=uuid.UUID(med_id),
                packaging_id=uuid.UUID(pkg_id),
                prescription_item_id=item_id,
            )
        ],
        cashier=actor,
    )

    rows, total = await prescription_service.list_prescriptions(db_session, branch_id=branch.id)
    assert total == 1
    row = rows[0]
    assert row["reference"] == prescription.reference
    assert row["customer_name"] == "سلمى محمود", row["customer_name"]
    assert row["remaining_lines"] == 1, row["remaining_lines"]
    assert row["status"] == "partially_fulfilled"
    assert row["valid_until"] == detail["valid_until"]


# ------------------------- 2. the cashier can sell, and only that -------------------------


async def test_cashier_links_a_prescription_by_reference_and_completes_the_sale(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The blocker itself, end to end through HTTP: a cashier sells a prescription-only box."""
    med_id, pkg_id = await _make_med(db_session, price="40.00")
    await _receive(db_session, actor, branch, med_id)
    customer = await customer_service.create_customer(db_session, actor=actor, name="هدى فتحي")
    prescription = await _make_prescription(
        db_session, actor, branch, med_id, pkg_id, qty="5", customer_id=customer.id
    )

    cashier_username = await _seed_role_user(db_session, "cashier", branch.id)
    csrf = await _login(client, cashier_username)
    await open_drawer_for_username(db_session, cashier_username, branch.id)

    lookup = await client.get(
        "/api/v1/prescriptions/lookup",
        params={
            "branch_id": str(branch.id),
            # What a person types off the paper, lower case and with a stray space: the reference
            # is not case sensitive to a human, so it is not case sensitive here either.
            "reference": f"  {prescription.reference.lower()} ",
            "medication_id": med_id,
        },
    )
    assert lookup.status_code == 200, lookup.text
    data = lookup.json()["data"]
    assert data["reference"] == prescription.reference
    assert data["prescription_id"] == str(prescription.id)
    assert data["customer_name"] == "هدى فتحي"
    assert data["remaining_lines"] == 1
    assert data["remaining_qty_smallest"] == "5.000"
    # LEAST PRIVILEGE, AS A SET OF KEYS: the doctor, the notes and the lines are not here.
    assert set(data) == {
        "reference",
        "prescription_id",
        "customer_name",
        "remaining_lines",
        "item_id",
        "remaining_qty_smallest",
    }, sorted(data)

    sale = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": f"till-{uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "lines": [
                {
                    "medication_id": med_id,
                    "packaging_id": pkg_id,
                    "quantity": "2",
                    "prescription_item_id": data["item_id"],
                }
            ],
        },
    )
    assert sale.status_code == 200, sale.text

    # The sale ran in the request's own transaction; this session is holding the row it read
    # before that, so it has to be told the row changed before it is believed. The id is taken
    # first: expiring the object makes reading an attribute off it a lazy load, which an async
    # session cannot do outside a greenlet.
    prescription_id = prescription.id
    db_session.expire_all()
    view = await prescription_service.get_prescription_out(db_session, prescription_id)
    assert view["items"][0]["dispensed_qty_smallest"] == "2.000"  # type: ignore[index]
    assert view["status"] == "partially_fulfilled"


async def test_cashier_cannot_list_search_or_read_prescription_records(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The other direction: the till's grant is the lookup and nothing else.

    A cashier must not be able to browse prescription records to sell a box. Every route that
    returns a register, a record or a body is refused, and the lookup itself refuses to answer for
    a medication that is not on the paper - which is what stops it being a way to enumerate one.
    """
    med_id, pkg_id = await _make_med(db_session)
    other_med_id, _other_pkg_id = await _make_med(db_session)
    prescription = await _make_prescription(db_session, actor, branch, med_id, pkg_id)
    # A second branch's prescription, to prove the lookup is scoped to the caller's branch.
    elsewhere = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(elsewhere)
    await db_session.commit()
    foreign = await _make_prescription(db_session, actor, elsewhere, med_id, pkg_id)

    cashier_username = await _seed_role_user(db_session, "cashier", branch.id)
    csrf = await _login(client, cashier_username)
    await open_drawer_for_username(db_session, cashier_username, branch.id)

    listed = await client.get("/api/v1/prescriptions", params={"branch_id": str(branch.id)})
    assert listed.status_code == 403, listed.text
    assert listed.json()["error"]["code"] == "E-AUTH-002"

    read = await client.get(f"/api/v1/prescriptions/{prescription.id}")
    assert read.status_code == 403, read.text

    edited = await client.patch(
        f"/api/v1/prescriptions/{prescription.id}",
        headers={"X-CSRF-Token": csrf},
        json={"doctor_name": "د. آخر"},
    )
    assert edited.status_code == 403, edited.text

    register = await client.get(
        "/api/v1/controlled-substances/log", params={"branch_id": str(branch.id)}
    )
    assert register.status_code == 403, register.text

    # The one thing the cashier MAY do: resolve a reference for the medication in their hand.
    allowed = await client.get(
        "/api/v1/prescriptions/lookup",
        params={
            "branch_id": str(branch.id),
            "reference": prescription.reference,
            "medication_id": med_id,
        },
    )
    assert allowed.status_code == 200, allowed.text

    # ... and it answers for that medication only. A drug that is not on the paper is refused
    # rather than silently reported as absent from a list the caller may not see.
    off_paper = await client.get(
        "/api/v1/prescriptions/lookup",
        params={
            "branch_id": str(branch.id),
            "reference": prescription.reference,
            "medication_id": other_med_id,
        },
    )
    assert off_paper.status_code == 422, off_paper.text
    assert off_paper.json()["error"]["code"] == "E-RX-003"

    # Another branch's reference does not exist from here: the number is unique per branch, and
    # the lookup resolves inside the branch the caller is selling from. Two branches can hold the
    # same string on the same day (each has its own sequence), which is exactly why the lookup
    # takes a branch and why the till cannot reach across one.
    unknown = await client.get(
        "/api/v1/prescriptions/lookup",
        params={
            "branch_id": str(branch.id),
            "reference": "RX-19990101-0001",
            "medication_id": med_id,
        },
    )
    assert unknown.status_code == 404, unknown.text
    assert unknown.json()["error"]["code"] == "E-GEN-001"

    # The same reference string exists in the other branch, and it is a DIFFERENT prescription:
    # the sequence is per branch, which is the scope a till resolves in.
    assert foreign.id != prescription.id

    # A cashier cannot resolve there at all. The lookup is branch-scoped, so asking for a branch
    # the caller does not hold is refused by the branch permission - E-AUTH-002, the same code the
    # four refusals above answer with - and never answered with that branch's row.
    #
    # This assertion used to be `200` followed by a comparison of the two rows: it required the
    # cross-branch read to SUCCEED, in a test named "a cashier cannot list search or read
    # prescription records", eight lines under a comment saying the till cannot reach across a
    # branch. A test that requires a hole to stay open fails the moment the hole is closed, so the
    # correct product would have looked like the regression.
    foreign_lookup = await client.get(
        "/api/v1/prescriptions/lookup",
        params={
            "branch_id": str(elsewhere.id),
            "reference": foreign.reference,
            "medication_id": med_id,
        },
    )
    assert foreign_lookup.status_code == 403, foreign_lookup.text
    assert foreign_lookup.json()["error"]["code"] == "E-AUTH-002"


# ------------------------------- 3. expiry is derived -------------------------------


async def test_expired_prescription_reads_expired_not_pending(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A September prescription in December reads «منتهية», and the filter can produce it.

    The row's stored status is untouched - nothing has to write 'expired' for a prescription to
    lapse - so the value on the screen is derived, and the filter is derived from the same rule.
    """
    med_id, pkg_id = await _make_med(db_session)
    written = pharmacy_today() - dt.timedelta(days=40)
    stale = await _make_prescription(db_session, actor, branch, med_id, pkg_id, written_on=written)
    fresh = await _make_prescription(db_session, actor, branch, med_id, pkg_id)

    stored = (
        await db_session.execute(
            text("SELECT status FROM prescriptions WHERE id = :i"), {"i": stale.id}
        )
    ).scalar_one()
    assert stored == "pending", "the column must not be the thing that says expired"

    detail = await prescription_service.get_prescription_out(db_session, stale.id)
    assert detail["status"] == "expired", detail["status"]
    assert detail["valid_until"] == (written + dt.timedelta(days=30)).isoformat()

    expired_rows, expired_total = await prescription_service.list_prescriptions(
        db_session, branch_id=branch.id, status="expired"
    )
    assert expired_total == 1
    assert [r["id"] for r in expired_rows] == [str(stale.id)]
    assert expired_rows[0]["status"] == "expired"

    pending_rows, pending_total = await prescription_service.list_prescriptions(
        db_session, branch_id=branch.id, status="pending"
    )
    assert pending_total == 1
    assert [r["id"] for r in pending_rows] == [
        str(fresh.id)
    ], "a prescription that lapsed must not still be listed as pending"


async def test_expired_prescription_cannot_be_dispensed_or_resolved(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The screen says expired; the server refuses the dispense and the lookup too.

    Not just the badge: a September prescription dispensed in December is a compliance failure
    whether or not the till noticed the date.
    """
    med_id, pkg_id = await _make_med(db_session)
    await _receive(db_session, actor, branch, med_id)
    stale = await _make_prescription(
        db_session,
        actor,
        branch,
        med_id,
        pkg_id,
        written_on=pharmacy_today() - dt.timedelta(days=40),
    )
    item_id = await _item_id(db_session, stale.id)

    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[
                SaleLine(
                    quantity=Decimal(1),
                    barcode=None,
                    medication_id=uuid.UUID(med_id),
                    packaging_id=uuid.UUID(pkg_id),
                    prescription_item_id=item_id,
                )
            ],
            cashier=actor,
        )
    assert exc.value.code == ErrorCode.PRESCRIPTION_INVALID
    assert "expired" in str(exc.value.message).lower()

    cashier_username = await _seed_role_user(db_session, "cashier", branch.id)
    await _login(client, cashier_username)
    lookup = await client.get(
        "/api/v1/prescriptions/lookup",
        params={
            "branch_id": str(branch.id),
            "reference": stale.reference,
            "medication_id": med_id,
        },
    )
    assert lookup.status_code == 422, lookup.text
    assert lookup.json()["error"]["code"] == "E-RX-003"
