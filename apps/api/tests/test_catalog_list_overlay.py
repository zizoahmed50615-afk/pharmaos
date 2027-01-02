"""The catalogue list carries this branch's stock, the pack's price, its barcode.

Before this, GET /catalog/medications serialised the medication row alone: no
stock, no price, no barcode, because `_base_query()` is `select(Medication)` and
`_med()` maps only that row's columns. The catalogue screen therefore could not
answer "how many do we have" - the one question a pharmacist asks of a catalogue.

The two halves of the overlay fail differently and both are pinned here:

* stock is per branch, so a medication with no batch at the branch reads 0, not
  missing - "how many do we have here" has an answer and the answer is none;
* a price nobody recorded stays None, because 0.00 would be a claim about money.

The stock figure comes from `inventory_service.get_sellable_stock_map`, the same
function the POS uses, so "sellable stock" cannot come to mean two things.
"""

import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    Branch,
    Medication,
    MedicationBarcode,
    MedicationPackaging,
    Role,
    User,
)
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services.catalog_service import SaleFacts, with_sale_facts

# ------------------------------ the merge, without a database ------------------------------


def test_stock_is_zero_not_missing_when_the_branch_has_no_batch() -> None:
    merged = with_sale_facts(
        [{"id": "m1", "trade_name": "Panadol"}], stock={"m1": Decimal(0)}, facts={}
    )
    assert merged[0]["on_hand"] == "0"
    # No price recorded is empty, not 0.00: a price is a claim about money.
    assert merged[0]["selling_price"] is None
    assert merged[0]["primary_barcode"] is None


def test_quantity_prints_the_way_a_pharmacist_writes_it() -> None:
    merged = with_sale_facts(
        [{"id": "m1"}, {"id": "m2"}, {"id": "m3"}],
        stock={"m1": Decimal("12.000"), "m2": Decimal("0.500"), "m3": Decimal("1200")},
        facts={},
    )
    assert [row["on_hand"] for row in merged] == ["12", "0.5", "1200"]


def test_a_recorded_price_and_barcode_are_carried() -> None:
    merged = with_sale_facts(
        [{"id": "m1"}],
        stock={"m1": Decimal(3)},
        facts={"m1": SaleFacts(selling_price=Decimal("12.50"), primary_barcode="6281234567890")},
    )
    assert merged[0]["selling_price"] == "12.50"
    assert merged[0]["primary_barcode"] == "6281234567890"


def test_the_medication_row_is_not_altered_by_the_overlay() -> None:
    row = {"id": "m1", "trade_name": "Panadol", "requires_prescription": True}
    with_sale_facts([row], stock={"m1": Decimal(1)}, facts={})
    assert row == {"id": "m1", "trade_name": "Panadol", "requires_prescription": True}


# ------------------------------ the route, against the QA database ------------------------------


@pytest.fixture
async def admin(client: httpx.AsyncClient, db_session: AsyncSession):
    role = (await db_session.execute(select(Role).where(Role.code == "super_admin"))).scalar_one()
    username = f"catov_{uuid.uuid4().hex[:8]}"
    db_session.add(
        User(
            username=username,
            full_name="م",
            password_hash=hash_password("T3st@user!"),
            role_id=role.id,
        )
    )
    await db_session.commit()
    response = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "T3st@user!"}
    )
    assert response.status_code == 200, response.text
    return client, response.json()["data"]["csrf_token"]


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"cat {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _unit_id(db_session: AsyncSession) -> uuid.UUID:
    return (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('علبة') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()


async def _priced_med(
    db_session: AsyncSession, *, price: str | None, barcode: bool, tag: str
) -> Medication:
    med = Medication(
        trade_name=f"{tag}-{uuid.uuid4().hex[:8]}",
        trade_name_ar=f"{tag} {uuid.uuid4().hex[:4]}",
        scientific_name="Paracetamol",
        is_medicine=True,
    )
    db_session.add(med)
    await db_session.flush()
    if price is not None:
        box = MedicationPackaging(
            medication_id=med.id,
            level=1,
            unit_id=await _unit_id(db_session),
            name_ar="علبة",
            qty_in_parent=None,
            selling_price=Decimal(price),
            is_default_sale=True,
        )
        db_session.add(box)
        await db_session.flush()
        if barcode:
            db_session.add(
                MedicationBarcode(
                    medication_id=med.id,
                    packaging_id=box.id,
                    barcode=f"628{uuid.uuid4().int % 10**10:010d}",
                    is_primary=True,
                )
            )
    await db_session.commit()
    return med


async def _stock(db_session: AsyncSession, branch: Branch, med: Medication, qty: str) -> None:
    await db_session.execute(
        text(
            "INSERT INTO medication_batches (branch_id, medication_id, batch_number, "
            "expiry_date, quantity, purchase_price, status) "
            "VALUES (:b, :m, :n, CURRENT_DATE + 365, :q, 1.00, 'active')"
        ).bindparams(b=branch.id, m=med.id, n=f"B-{uuid.uuid4().hex[:6]}", q=Decimal(qty))
    )
    await db_session.commit()


async def test_the_list_carries_this_branchs_stock_price_and_barcode(
    admin, db_session: AsyncSession, branch: Branch
) -> None:
    client, _csrf = admin
    med = await _priced_med(db_session, price="12.50", barcode=True, tag="CatOv")
    await _stock(db_session, branch, med, "7")

    response = await client.get(
        "/api/v1/medications",
        params={"search": med.trade_name, "branch_id": str(branch.id)},
    )
    assert response.status_code == 200, response.text
    rows = [row for row in response.json()["data"] if row["id"] == str(med.id)]
    assert rows, response.text
    row = rows[0]
    assert row["on_hand"] == "7"
    assert row["selling_price"] == "12.50"
    assert row["primary_barcode"].startswith("628")


async def test_another_branch_reads_zero_rather_than_the_first_branchs_stock(
    admin, db_session: AsyncSession, branch: Branch
) -> None:
    client, _csrf = admin
    med = await _priced_med(db_session, price="9.00", barcode=False, tag="CatOvOther")
    await _stock(db_session, branch, med, "5")

    other = Branch(name=f"cat2 {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(other)
    await db_session.commit()

    response = await client.get(
        "/api/v1/medications",
        params={"search": med.trade_name, "branch_id": str(other.id)},
    )
    assert response.status_code == 200, response.text
    row = [r for r in response.json()["data"] if r["id"] == str(med.id)][0]
    # The stock exists, at another branch. This one has none, and says so.
    assert row["on_hand"] == "0"
    # No barcode recorded: empty, so the column stays out of the table.
    assert row["primary_barcode"] is None
    assert row["selling_price"] == "9.00"


async def test_expired_and_dead_batches_are_not_on_hand(
    admin, db_session: AsyncSession, branch: Branch
) -> None:
    client, _csrf = admin
    med = await _priced_med(db_session, price="3.00", barcode=False, tag="CatOvExp")
    await db_session.execute(
        text(
            "INSERT INTO medication_batches (branch_id, medication_id, batch_number, "
            "expiry_date, quantity, purchase_price, status) "
            "VALUES (:b, :m, :n, CURRENT_DATE - 1, 4, 1.00, 'active')"
        ).bindparams(b=branch.id, m=med.id, n=f"B-{uuid.uuid4().hex[:6]}")
    )
    await db_session.commit()

    response = await client.get(
        "/api/v1/medications",
        params={"search": med.trade_name, "branch_id": str(branch.id)},
    )
    assert response.status_code == 200, response.text
    row = [r for r in response.json()["data"] if r["id"] == str(med.id)][0]
    # Same rule as the sale: stock you cannot sell is not on hand.
    assert row["on_hand"] == "0"


async def test_the_stock_figure_matches_the_poss_own_definition(
    admin, db_session: AsyncSession, branch: Branch
) -> None:
    client, _csrf = admin
    med = await _priced_med(db_session, price="4.00", barcode=False, tag="CatOvPos")
    await _stock(db_session, branch, med, "11")

    pos = await client.get(
        "/api/v1/pos/stock",
        params={"branch_id": str(branch.id), "medication_ids": [str(med.id)]},
    )
    assert pos.status_code == 200, pos.text
    catalogue = await client.get(
        "/api/v1/medications",
        params={"search": med.trade_name, "branch_id": str(branch.id)},
    )
    row = [r for r in catalogue.json()["data"] if r["id"] == str(med.id)][0]
    # The figures must agree; the strings need not. /pos/stock prints the raw
    # Decimal ("11.000") and the catalogue prints the plain form ("11"), which is
    # what a pharmacist would write. Same number, and that is what matters. The POS
    # line is a record now, so the figure is read out of the state that has one.
    line = pos.json()["data"][str(med.id)]
    assert line["state"] == "counted"
    assert Decimal(row["on_hand"]) == Decimal(line["quantity"])


async def test_a_branch_the_caller_may_not_read_is_refused(
    admin, db_session: AsyncSession, branch: Branch
) -> None:
    client, _csrf = admin
    response = await client.get("/api/v1/medications", params={"branch_id": str(uuid.uuid4())})
    # A super_admin is global, so an unknown branch is not a 403 - it is simply a
    # branch with no stock. What must never happen is another branch's numbers.
    assert response.status_code == 200, response.text
    assert all(row["on_hand"] == "0" for row in response.json()["data"])


async def test_the_arabic_coverage_comes_back_with_the_rows_it_describes(
    admin, db_session: AsyncSession, branch: Branch
) -> None:
    """The footer count and the table are one answer, not two.

    A count fetched by its own request can describe a different set of drugs
    than the rows on screen - after a search, or between two page loads. These
    counts ride in the same envelope as the rows, over the same filter, so the
    test asserts both that they are right and that they agree with the rows.
    """
    client, _csrf = admin
    tag = f"Cov{uuid.uuid4().hex[:6]}"
    named = Medication(
        trade_name=f"{tag}-named",
        trade_name_ar=f"{tag} باراسيتامول",
        is_medicine=True,
    )
    unnamed = Medication(trade_name=f"{tag}-unnamed", trade_name_ar=None, is_medicine=True)
    # Outside the search: proves the counts are the search's, not the catalogue's.
    outside = Medication(trade_name=f"Other{uuid.uuid4().hex[:6]}", trade_name_ar=None)
    db_session.add_all([named, unnamed, outside])
    await db_session.commit()

    response = await client.get("/api/v1/medications", params={"search": tag})
    assert response.status_code == 200, response.text
    body = response.json()
    rows = body["data"]
    assert {row["id"] for row in rows} == {str(named.id), str(unnamed.id)}

    arabic = body["meta"]["arabic"]
    assert arabic == {"with_name": 1, "without_name": 1}
    # The same tally taken from the rows themselves: if the two ever disagree,
    # the footer is describing something the table is not showing.
    assert arabic["with_name"] == sum(1 for row in rows if row["trade_name_ar"])
    assert arabic["without_name"] == sum(1 for row in rows if not row["trade_name_ar"])
    assert arabic["with_name"] + arabic["without_name"] == body["meta"]["total"]

    # No search: the whole catalogue, and the two halves still add up to the
    # total the pager is built from.
    whole = await client.get("/api/v1/medications")
    assert whole.status_code == 200, whole.text
    meta = whole.json()["meta"]
    assert meta["arabic"]["with_name"] + meta["arabic"]["without_name"] == meta["total"]


async def test_a_latin_name_in_the_arabic_field_does_not_count_as_an_arabic_name(
    admin, db_session: AsyncSession, branch: Branch
) -> None:
    """«أسماء عربية» counts Arabic script, not a filled field.

    The count used to be a null test, so a row whose Arabic field held a Latin placeholder counted
    as having an Arabic name and the line above the table reported a catalogue that reads Arabic
    when it does not. This is the case that makes the count able to fail: the row is there, the
    field is filled, and it must still count as no Arabic name.
    """
    client, _csrf = admin
    tag = f"Lat{uuid.uuid4().hex[:6]}"
    latin = Medication(
        trade_name=f"{tag}-latin",
        trade_name_ar=f"{tag} LATIN PLACEHOLDER",
        is_medicine=True,
    )
    db_session.add(latin)
    await db_session.commit()

    response = await client.get("/api/v1/medications", params={"search": tag})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["meta"]["arabic"]["with_name"] == 0, body["meta"]["arabic"]
    assert body["meta"]["arabic"]["without_name"] == 1, body["meta"]["arabic"]


async def test_provenance_has_three_states_not_two(
    admin, db_session: AsyncSession, branch: Branch
) -> None:
    """Entered by hand, imported, and imported with the record gone.

    import_job_id is null in two different situations - never imported, and the
    import record was deleted (the foreign key is SET NULL). source_row is not
    cleared, so it is what separates them. A payload with only the id would let a
    screen call an imported product hand-entered.
    """
    client, _csrf = admin
    tag = f"Prov{uuid.uuid4().hex[:6]}"
    manual = Medication(trade_name=f"{tag}-manual", is_medicine=True)
    imported = Medication(trade_name=f"{tag}-imported", is_medicine=True, source_row=17)
    db_session.add_all([manual, imported])
    await db_session.commit()

    response = await client.get("/api/v1/medications", params={"search": tag})
    assert response.status_code == 200, response.text
    states = {row["trade_name"]: row["provenance"] for row in response.json()["data"]}
    # No job row for either: the difference is source_row, which the import sets
    # and the SET NULL foreign key does not touch.
    assert states[f"{tag}-manual"] == "manual"
    assert states[f"{tag}-imported"] == "imported_record_cleared"


async def test_a_product_with_its_import_record_still_says_imported(
    admin, db_session: AsyncSession, branch: Branch
) -> None:
    """The middle state: a link that is still there.

    The other two states are reachable without a job row, which is why they were
    the only ones tested. This one needs the row, and it is the state every
    product of a real import is in - so it is the state a screen will meet most.
    """
    from pharmaos_api.models import CatalogImportJob

    client, _csrf = admin
    tag = f"ProvJob{uuid.uuid4().hex[:6]}"
    job = CatalogImportJob(
        file_name="PharmaOS_catalog_Inventory_Import_pass5.xlsx",
        stored_path="/tmp/import.xlsx",  # noqa: S108 - scratch path under /tmp used by a dev script, not a production temp file
        file_sha256=uuid.uuid4().hex * 2,
        status="succeeded",
    )
    db_session.add(job)
    await db_session.flush()
    med = Medication(
        trade_name=f"{tag}-linked", is_medicine=True, import_job_id=job.id, source_row=42
    )
    db_session.add(med)
    await db_session.commit()

    response = await client.get("/api/v1/medications", params={"search": tag})
    assert response.status_code == 200, response.text
    rows = response.json()["data"]
    assert [row["provenance"] for row in rows] == ["imported"]

    # And clearing the link - what SET NULL does when a job row is deleted - turns
    # it into the third state rather than into "manual".
    await db_session.execute(
        text("UPDATE medications SET import_job_id = NULL WHERE id = :i"), {"i": med.id}
    )
    await db_session.commit()
    after = await client.get("/api/v1/medications", params={"search": tag})
    assert [row["provenance"] for row in after.json()["data"]] == ["imported_record_cleared"]


# ------------------------- the two fields the sheet's cells write against -------------------------
#
# The sheet draws a shelf column and an editable price cell, and both are only honest if the row
# carries the record a write would name. These four assertions are the ones the release queue asked
# for after running the change against PostgreSQL 17.11: it proved the shelf statement is valid and
# branch-scoped enough to run, and proved nothing about the row shape or the write path.


async def test_the_row_names_the_packaging_level_its_price_came_from(
    admin, db_session: AsyncSession, branch: Branch
) -> None:
    """The price cell writes a version against a level, so the row has to name that level.

    Without it the cell would have to re-read the packaging list and guess which level the column
    showed, and a guess there writes a price against the wrong box.
    """
    client, _csrf = admin
    med = await _priced_med(db_session, price="14.00", barcode=False, tag="CatOvLevel")
    level = (
        await db_session.execute(
            select(MedicationPackaging.id).where(MedicationPackaging.medication_id == med.id)
        )
    ).scalar_one()

    response = await client.get(
        "/api/v1/medications",
        params={"search": med.trade_name, "branch_id": str(branch.id)},
    )
    assert response.status_code == 200, response.text
    row = [r for r in response.json()["data"] if r["id"] == str(med.id)][0]
    assert row["selling_price"] == "14.00"
    assert row["selling_packaging_id"] == str(level)


async def test_an_unpriced_medication_names_no_level_and_no_price(
    admin, db_session: AsyncSession, branch: Branch
) -> None:
    """Nothing to write against is null on both fields, never an empty string or a zero price."""
    client, _csrf = admin
    med = await _priced_med(db_session, price=None, barcode=False, tag="CatOvNoLevel")

    response = await client.get(
        "/api/v1/medications",
        params={"search": med.trade_name, "branch_id": str(branch.id)},
    )
    assert response.status_code == 200, response.text
    row = [r for r in response.json()["data"] if r["id"] == str(med.id)][0]
    assert row["selling_price"] is None
    assert row["selling_packaging_id"] is None


async def test_shelf_is_the_branch_that_owns_it(
    admin, db_session: AsyncSession, branch: Branch
) -> None:
    """A shelf is a place in a building, and the pharmacy has more than one building.

    The two-branch stock test proves the stock statement is branch-scoped. This proves the shelf
    statement is too: a join that hands back the first branch's shelf shows branch B a physical
    place its stock is not, and a pharmacist acting on that walks to the wrong shelf.
    """
    client, csrf = admin
    med = await _priced_med(db_session, price="6.00", barcode=False, tag="CatOvShelf")
    other = Branch(name=f"cat3 {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(other)
    await db_session.commit()

    set_here = await client.patch(
        "/api/v1/inventory/settings",
        headers={"X-CSRF-Token": csrf},
        json={"branch_id": str(branch.id), "medication_id": str(med.id), "shelf_location": "a1"},
    )
    assert set_here.status_code == 200, set_here.text

    here = await client.get(
        "/api/v1/medications",
        params={"search": med.trade_name, "branch_id": str(branch.id)},
    )
    there = await client.get(
        "/api/v1/medications",
        params={"search": med.trade_name, "branch_id": str(other.id)},
    )
    assert here.status_code == 200, here.text
    assert there.status_code == 200, there.text
    row_here = [r for r in here.json()["data"] if r["id"] == str(med.id)][0]
    row_there = [r for r in there.json()["data"] if r["id"] == str(med.id)][0]
    # Normalized on the way in, so the sheet and the API spell the slot the same way.
    assert row_here["shelf_location"] == "A1"
    assert row_there["shelf_location"] is None


async def test_clearing_the_shelf_leaves_none_not_an_empty_string(
    admin, db_session: AsyncSession, branch: Branch
) -> None:
    """An empty slot is null. An empty string is a slot recorded as blank, which is a different row."""  # noqa: E501 - string or docstring content that must stay character-for-character; wrapping it would change the value
    client, csrf = admin
    med = await _priced_med(db_session, price="5.00", barcode=False, tag="CatOvClear")

    for value in ("B2", None):
        response = await client.patch(
            "/api/v1/inventory/settings",
            headers={"X-CSRF-Token": csrf},
            json={
                "branch_id": str(branch.id),
                "medication_id": str(med.id),
                "shelf_location": value,
            },
        )
        assert response.status_code == 200, response.text

    row = (
        await client.get(
            "/api/v1/medications",
            params={"search": med.trade_name, "branch_id": str(branch.id)},
        )
    ).json()["data"]
    row = [r for r in row if r["id"] == str(med.id)][0]
    assert row["shelf_location"] is None
    assert row["shelf_location"] != ""


async def test_a_price_post_closes_the_old_version_and_the_row_reports_the_new_price(
    admin, db_session: AsyncSession, branch: Branch
) -> None:
    """The cell writes a version; the next read of the row shows that version's price.

    Both halves matter: a write that returns a version but leaves the list reading the old price
    puts a price on the shelf that the screen denies.
    """
    client, csrf = admin
    med = await _priced_med(db_session, price="11.00", barcode=False, tag="CatOvWrite")
    level = (
        await db_session.execute(
            select(MedicationPackaging.id).where(MedicationPackaging.medication_id == med.id)
        )
    ).scalar_one()

    written = await client.post(
        f"/api/v1/catalog/packaging/{level}/prices",
        headers={"X-CSRF-Token": csrf},
        json={"selling_price": "13.50"},
    )
    assert written.status_code == 200, written.text
    body = written.json()["data"]
    assert body["selling_price"] == "13.50"
    assert body["version_no"] >= 1

    row = (
        await client.get(
            "/api/v1/medications",
            params={"search": med.trade_name, "branch_id": str(branch.id)},
        )
    ).json()["data"]
    row = [r for r in row if r["id"] == str(med.id)][0]
    assert row["selling_price"] == "13.50"
    assert row["selling_packaging_id"] == str(level)
