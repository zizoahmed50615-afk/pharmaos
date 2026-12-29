"""The stock the shelf holds and the till will not sell: which batch, and why.

The screen could say "no valid stock" and nothing else, because /pos/stock answered a
count and the count was zero. A pharmacist reading that over twelve expired packs was
told their pharmacy had none, when what they needed was the batch and its date. These
tests hold the answer to that sentence: one reason, and the batch it belongs to.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, MedicationBatch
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


async def _stock(client: httpx.AsyncClient, branch_id: uuid.UUID, med_id: str) -> dict:
    resp = await client.get(
        "/api/v1/pos/stock",
        params={"branch_id": str(branch_id), "medication_ids": med_id},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


async def test_a_line_whose_only_batch_is_expired_names_that_batch_and_its_date(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """The case the screen could not word: twelve packs, every one expired.

    The count is still zero - that is the till's truth - but the zero now carries the
    batch that causes it and the date on the pack, so the cashier can say it instead
    of telling a pharmacist with stock on the shelf that they have none.
    """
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

    data = await _stock(client, branch.id, ids["med_id"])

    record = data[ids["med_id"]]
    assert record["state"] == "unsellable"
    assert Decimal(record["quantity"]) == Decimal(0)
    assert record["counted_at"] is None
    unusable = record["unusable"]
    assert unusable["reason"] == "expired"
    assert unusable["batch_number"] == "EXP-2291"
    assert unusable["expiry_date"] == expiry.isoformat()


async def test_a_sellable_line_carries_no_reason(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """A line that can be sold has no reason field to skip: the variant has none.

    The old map carried an empty `unusable` list on every sellable line, which a client
    had to look at and dismiss. Here the field exists only on the state that has a cause.
    """
    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    ids = await make_pos_med(db_session)
    db_session.add(_batch(branch.id, ids["med_id"], quantity="12"))
    # An expired batch beside a sellable one does not make the line unusable: there
    # is stock to sell, so the sentence is a shortage or nothing, never "no valid".
    db_session.add(_batch(branch.id, ids["med_id"], quantity="50", days=-1))
    await db_session.commit()

    data = await _stock(client, branch.id, ids["med_id"])

    record = data[ids["med_id"]]
    assert record["state"] == "counted"
    assert Decimal(record["quantity"]) == Decimal(12)
    # No physical count on this line, so the date is null rather than absent: the field
    # is always there for a state that has a quantity, and null is its own answer.
    assert record["counted_at"] is None
    assert "unusable" not in record


async def test_a_medication_with_no_batches_gets_no_reason(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """ "There is none" and "there is some and it cannot be sold" are different facts.

    Only the second has a batch to name; the screen already words the first one.
    """
    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    ids = await make_pos_med(db_session)

    data = await _stock(client, branch.id, ids["med_id"])

    assert data[ids["med_id"]] == {"state": "never_counted"}


async def test_a_batch_held_for_inspection_is_named_as_held(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """A customer return waiting for a pharmacist: the packs are in the branch.

    The till will not sell them (20261217001000) and the pharmacist can release
    them, so the reason is one they can act on, not a silence.
    """
    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    ids = await make_pos_med(db_session)
    db_session.add(
        _batch(branch.id, ids["med_id"], quantity="6", held="6", batch_number="RET-4410")
    )
    await db_session.commit()

    data = await _stock(client, branch.id, ids["med_id"])

    unusable = data[ids["med_id"]]["unusable"]
    assert unusable["reason"] == "held"
    assert unusable["batch_number"] == "RET-4410"


async def test_a_quarantined_batch_is_named_as_quarantined(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    ids = await make_pos_med(db_session)
    db_session.add(
        _batch(branch.id, ids["med_id"], quantity="9", status="quarantined", batch_number="Q-77")
    )
    await db_session.commit()

    data = await _stock(client, branch.id, ids["med_id"])

    unusable = data[ids["med_id"]]["unusable"]
    assert unusable["reason"] == "quarantined"
    assert unusable["batch_number"] == "Q-77"


async def test_one_batch_per_line_and_the_earliest_expiry_leads(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """One sentence under the line means one batch, not an inventory report.

    With two expired batches the earliest expiry is the one to pull first, and it is
    the same batch on the next poll because nothing in the answer depends on the
    order the rows happen to come back in.
    """
    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    ids = await make_pos_med(db_session)
    db_session.add(_batch(branch.id, ids["med_id"], quantity="3", days=-10, batch_number="OLD-1"))
    db_session.add(_batch(branch.id, ids["med_id"], quantity="40", days=-200, batch_number="OLD-2"))
    await db_session.commit()

    data = await _stock(client, branch.id, ids["med_id"])

    unusable = data[ids["med_id"]]["unusable"]
    assert unusable["reason"] == "expired"
    assert unusable["batch_number"] == "OLD-2"
