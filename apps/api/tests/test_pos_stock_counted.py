"""A quantity never reaches a screen without its provenance.

The defect: the stock answer gave `"0"` for a drug the branch had never stocked, so the
screen could not tell "counted and found zero" from "never counted", and it said the same
sentence for three different facts. A flag beside the map did not fix it - a caller could
still read the number and never look at the flag - so the number now lives inside a record
whose `state` says what it is, and a line with no count has no `quantity` at all.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.main import app
from pharmaos_api.models import Branch, MedicationBatch, StocktakeLine, StocktakeSession
from pharmaos_api.routers.pos import CountedStock, NeverCountedStock, PosStockEntry
from pharmaos_api.timeutil import pharmacy_today
from tests.pos_catalog_support import make_pos_med
from tests.test_pos_api import _login, _seed_role_user


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """This file runs under the REAL branch rule for every test.

    Under the compatibility shim every new user holds every branch, so "this cashier may
    work in this branch" and "every user may touch every branch" are indistinguishable.
    Each test states the memberships it needs; the isolation assertions then mean what
    they say.
    """


def _batch(
    branch_id: uuid.UUID,
    med_id: str,
    *,
    quantity: str = "12",
    days: int = 365,
    status: str = "active",
    held: str = "0",
    batch_number: str | None = None,
) -> MedicationBatch:
    return MedicationBatch(
        branch_id=branch_id,
        medication_id=uuid.UUID(med_id),
        batch_number=batch_number or f"B-{uuid.uuid4().hex[:8]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=days),
        quantity=Decimal(quantity),
        held_quantity=Decimal(held),
        purchase_price=Decimal("2.00"),
        status=status,
    )


async def _stock(client: httpx.AsyncClient, branch_id: uuid.UUID, med_ids: list[str]) -> dict:
    resp = await client.get(
        "/api/v1/pos/stock",
        params=[("branch_id", str(branch_id))] + [("medication_ids", m) for m in med_ids],
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


async def test_a_counted_zero_is_a_count_not_an_absence(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """A lot was received and the last of it went out: the shelf was counted and is empty."""
    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    ids = await make_pos_med(db_session)
    db_session.add(
        _batch(branch.id, ids["med_id"], quantity="0", status="depleted", batch_number="GONE-1")
    )
    await db_session.commit()

    record = (await _stock(client, branch.id, [ids["med_id"]]))[ids["med_id"]]

    assert record["state"] == "counted"
    assert Decimal(record["quantity"]) == Decimal(0)
    assert record["counted_at"] is None


async def test_a_drug_the_branch_never_stocked_has_no_quantity_at_all(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """Nothing is known, so nothing is claimed: the record carries no number to render."""
    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    ids = await make_pos_med(db_session)

    record = (await _stock(client, branch.id, [ids["med_id"]]))[ids["med_id"]]

    assert record == {"state": "never_counted"}
    assert "quantity" not in record


async def test_stock_that_cannot_be_sold_is_unsellable_with_its_batch(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """The third fact: there is stock, none of it sellable, and the batch says why."""
    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    ids = await make_pos_med(db_session)
    expiry = pharmacy_today() - dt.timedelta(days=40)
    db_session.add(
        MedicationBatch(
            branch_id=branch.id,
            medication_id=uuid.UUID(ids["med_id"]),
            batch_number="EXP-2291",
            expiry_date=expiry,
            quantity=Decimal(12),
            purchase_price=Decimal("2.00"),
        )
    )
    await db_session.commit()

    record = (await _stock(client, branch.id, [ids["med_id"]]))[ids["med_id"]]

    assert record["state"] == "unsellable"
    assert Decimal(record["quantity"]) == Decimal(0)
    assert record["unusable"]["reason"] == "expired"
    assert record["unusable"]["batch_number"] == "EXP-2291"
    assert record["unusable"]["expiry_date"] == expiry.isoformat()


async def test_a_physical_count_carries_the_date_it_was_taken(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """A stocktake date is a different fact from "derived from receipts and sales"."""
    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    ids = await make_pos_med(db_session)
    batch = _batch(branch.id, ids["med_id"], quantity="5")
    db_session.add(batch)
    await db_session.commit()
    session_row = StocktakeSession(
        branch_id=branch.id,
        status="approved",
        session_type="daily_quick",
        created_by=batch.created_by,
    )
    db_session.add(session_row)
    await db_session.commit()
    counted_at = dt.datetime(2026, 12, 1, 9, 30, tzinfo=dt.UTC)
    db_session.add(
        StocktakeLine(
            session_id=session_row.id,
            branch_id=branch.id,
            batch_id=batch.id,
            medication_id=uuid.UUID(ids["med_id"]),
            counted_qty=Decimal(5),
            counted_at=counted_at,
        )
    )
    await db_session.commit()

    record = (await _stock(client, branch.id, [ids["med_id"]]))[ids["med_id"]]

    assert record["state"] == "counted"
    assert record["counted_at"] == counted_at.isoformat()


async def test_a_sellable_line_with_an_expired_batch_beside_it_is_still_counted(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    ids = await make_pos_med(db_session)
    db_session.add(_batch(branch.id, ids["med_id"], quantity="12"))
    db_session.add(_batch(branch.id, ids["med_id"], quantity="50", days=-1))
    await db_session.commit()

    record = (await _stock(client, branch.id, [ids["med_id"]]))[ids["med_id"]]

    assert record["state"] == "counted"
    assert Decimal(record["quantity"]) == Decimal(12)


async def test_every_requested_line_carries_a_state(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    counted = await make_pos_med(db_session)
    never = await make_pos_med(db_session)
    db_session.add(_batch(branch.id, counted["med_id"], quantity="7"))
    await db_session.commit()

    data = await _stock(client, branch.id, [counted["med_id"], never["med_id"]])

    assert data[counted["med_id"]]["state"] == "counted"
    assert data[never["med_id"]]["state"] == "never_counted"


async def test_a_bare_quantity_cannot_be_read_out_of_a_line_with_no_count() -> None:
    """The shape enforces it, not the caller's discipline.

    A record that says "never counted" cannot carry a quantity, and a record that carries a
    quantity must say which of the counted states it is - so a client that renders a number
    without matching on `state` has nothing to render, rather than a zero it guessed.
    """
    entry = TypeAdapter(PosStockEntry)

    with pytest.raises(ValidationError):
        entry.validate_python({"state": "never_counted", "quantity": "0"})
    with pytest.raises(ValidationError):
        entry.validate_python({"quantity": "0"})
    with pytest.raises(ValidationError):
        entry.validate_python({"state": "counted"})

    assert entry.validate_python({"state": "never_counted"}).state == "never_counted"
    counted = entry.validate_python({"state": "counted", "quantity": "0", "counted_at": None})
    assert isinstance(counted, CountedStock)
    assert isinstance(entry.validate_python({"state": "never_counted"}), NeverCountedStock)


def test_the_published_schema_says_the_same_three_states() -> None:
    """The OpenAPI document is what a generated client and the harness contract read.

    Pydantic enforcing the union is half of it; a client generated from the schema has to
    see the same three cases and the same "no quantity here". This is also the guard the
    harness needs: /pos/stock had no contract at all while its payload changed from a map
    of strings to a record per line, and nothing went red.
    """
    schemas = app.openapi()["components"]["schemas"]
    union = schemas["PosStockOut"]["properties"]["data"]["additionalProperties"]

    assert union["discriminator"]["propertyName"] == "state"
    assert sorted(union["discriminator"]["mapping"]) == ["counted", "never_counted", "unsellable"]
    assert sorted(ref.rsplit("/", 1)[-1] for ref in (v["$ref"] for v in union["oneOf"])) == [
        "CountedStock",
        "NeverCountedStock",
        "UnsellableStock",
    ]

    # "Never counted" publishes no quantity field at all - not a nullable one, which a
    # generated client would render as a number that is sometimes there.
    assert sorted(schemas["NeverCountedStock"]["properties"]) == ["state"]

    # extra="forbid" reaches the document, so a payload carrying a field the variant does
    # not declare is refused by the schema a client generates from, not only at runtime.
    for name in ("CountedStock", "NeverCountedStock", "UnsellableStock"):
        assert schemas[name]["additionalProperties"] is False, name

    # The date is required on the states that carry a figure, and nullable there: absent
    # and null are different answers, and only one of them is allowed.
    for name in ("CountedStock", "UnsellableStock"):
        assert "counted_at" in schemas[name]["required"], name
        assert "unusable" not in schemas[name]["properties"] or name == "UnsellableStock"
