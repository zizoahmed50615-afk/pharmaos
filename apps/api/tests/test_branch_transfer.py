"""Stock moving between two branches: out of one shelf, into the other, and in transit between.

The gap this closes: `stock_movements` has accepted `transfer_out` and `transfer_in` since the
vocabulary was written and nothing in the tree ever wrote one, so the inventory report printed both
buckets as a permanent zero - a measured-looking "no transfers this period" about a capability the
product did not have.

What is held here:

  * a unit LEAVES the sending branch's stock when the transfer is sent, and the movement is
    recorded on that side;
  * it ARRIVES in the receiving branch's stock when the transfer is received, as a batch at the
    cost it left with, and the movement is recorded on that side;
  * the TOTAL does not change: the pharmacy holds the same number of units before and after, and
    in between the report says they are in transit rather than folding them into either branch;
  * the report's transfer buckets are real numbers, not the zero they used to be;
  * a draft moves nothing, a sent transfer cannot be cancelled, and receiving twice is refused.

Real database, real service calls: the thing under test is stock arithmetic across two branches.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Branch, BranchTransferLine, MedicationBatch, User
from pharmaos_api.services import inventory_service, transfer_service
from pharmaos_api.timeutil import pharmacy_today

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict[str, str]) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def branches(db_session: AsyncSession) -> tuple[Branch, Branch]:
    sender = Branch(
        name=f"الفرع المرسل {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP"
    )
    receiver = Branch(
        name=f"الفرع المستقبل {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP"
    )
    db_session.add_all([sender, receiver])
    await db_session.commit()
    return sender, receiver


async def _batch(
    db_session: AsyncSession, branch: Branch, *, quantity: int, cost: str = "2.0000"
) -> MedicationBatch:
    """One batch of one medicine, on this branch's shelf."""
    from pharmaos_api.models import Medication

    med = Medication(trade_name=f"TRFMED {uuid.uuid4().hex[:6]}", trade_name_ar="دواء نقل")
    db_session.add(med)
    await db_session.flush()
    batch = MedicationBatch(
        branch_id=branch.id,
        medication_id=med.id,
        batch_number=f"TRF-{uuid.uuid4().hex[:8]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=400),
        quantity=Decimal(quantity),
        purchase_price=Decimal(cost),
    )
    db_session.add(batch)
    await db_session.commit()
    return batch


async def _stock(
    db_session: AsyncSession, branch_id: uuid.UUID, medication_id: uuid.UUID
) -> Decimal:
    """What the branch's own cache says it holds of this medicine.

    Takes the id rather than the Branch object: a rollback expires the ORM object, and reading
    `.id` off it afterwards is a lazy load on a closed transaction.
    """
    value = await inventory_service.get_cached_quantity(
        db_session, branch_id=branch_id, medication_id=medication_id
    )
    return Decimal(value) if value is not None else Decimal(0)


async def _movements(
    db_session: AsyncSession, transfer_id: uuid.UUID
) -> list[tuple[str, str, Decimal]]:
    return [
        (row.movement_type, str(row.branch_id), Decimal(row.quantity_delta))
        for row in (
            await db_session.execute(
                text(
                    "SELECT movement_type, branch_id, quantity_delta FROM stock_movements"
                    " WHERE reference_type = 'branch_transfer' AND reference_id = :t"
                    " ORDER BY created_at, id"
                ).bindparams(t=transfer_id)
            )
        ).all()
    ]


async def test_a_unit_leaves_one_branch_and_arrives_in_the_other(
    db_session: AsyncSession, actor: User, branches: tuple[Branch, Branch]
) -> None:
    """The whole document: draft, send, receive - with the stock moving exactly once each way."""
    sender, receiver = branches
    batch = await _batch(db_session, sender, quantity=100)
    await inventory_service.recompute_cached_quantity(db_session, sender.id, batch.medication_id)
    await db_session.commit()
    assert await _stock(db_session, sender.id, batch.medication_id) == Decimal(100)
    assert await _stock(db_session, receiver.id, batch.medication_id) == Decimal(0)

    transfer = await transfer_service.create_draft(
        db_session,
        actor=actor,
        branch_id=sender.id,
        to_branch_id=receiver.id,
        lines=[(batch.id, Decimal(30))],
    )
    await db_session.commit()
    assert transfer.status == "draft"
    # A draft moves NOTHING: that is the point of writing it down first.
    assert await _stock(db_session, sender.id, batch.medication_id) == Decimal(100)
    assert await _movements(db_session, transfer.id) == []

    sent = await transfer_service.send(db_session, actor=actor, transfer_id=transfer.id)
    await db_session.commit()
    assert sent.status == "sent"
    assert await _stock(db_session, sender.id, batch.medication_id) == Decimal(70)
    assert await _stock(db_session, receiver.id, batch.medication_id) == Decimal(0)
    assert await _movements(db_session, transfer.id) == [
        ("transfer_out", str(sender.id), Decimal("-30.000"))
    ]

    received = await transfer_service.receive(db_session, actor=actor, transfer_id=transfer.id)
    await db_session.commit()
    assert received.status == "received"
    assert await _stock(db_session, receiver.id, batch.medication_id) == Decimal(30)
    assert await _movements(db_session, transfer.id) == [
        ("transfer_out", str(sender.id), Decimal("-30.000")),
        ("transfer_in", str(receiver.id), Decimal("30.000")),
    ]

    # The receiving batch carries the cost it left with, and the same expiry: a transfer must not
    # revalue the pharmacy's stock or lose the date that decides when it stops being sellable.
    lines = list(
        (
            await db_session.execute(
                select(BranchTransferLine).where(BranchTransferLine.transfer_id == transfer.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(lines) == 1 and lines[0].receiving_batch_id is not None
    landed = await db_session.get(MedicationBatch, lines[0].receiving_batch_id)
    assert landed is not None
    assert landed.branch_id == receiver.id
    assert landed.purchase_price == Decimal("2.0000")
    assert landed.expiry_date == batch.expiry_date
    assert landed.quantity == Decimal("30.000")


async def test_the_total_does_not_change_and_the_report_says_what_is_in_transit(
    db_session: AsyncSession, actor: User, branches: tuple[Branch, Branch]
) -> None:
    """Same units before and after; in between they are in transit, not on either shelf."""
    sender, receiver = branches
    batch = await _batch(db_session, sender, quantity=50)
    await inventory_service.recompute_cached_quantity(db_session, sender.id, batch.medication_id)
    await db_session.commit()

    transfer = await transfer_service.create_draft(
        db_session,
        actor=actor,
        branch_id=sender.id,
        to_branch_id=receiver.id,
        lines=[(batch.id, Decimal(20))],
    )
    await db_session.commit()
    await transfer_service.send(db_session, actor=actor, transfer_id=transfer.id)
    await db_session.commit()

    # IN TRANSIT: out of the sender (30 left of 50), not yet in the receiver (0), and the
    # difference is named rather than lost.
    sender_units = await _stock(db_session, sender.id, batch.medication_id)
    receiver_units = await _stock(db_session, receiver.id, batch.medication_id)
    transit = await transfer_service.in_transit(db_session, branch_id=sender.id)
    assert sender_units == Decimal(30)
    assert receiver_units == Decimal(0)
    assert transit["outgoing"] == {"documents": 1, "units": "20.000"}
    assert transit["incoming"] == {"documents": 0, "units": "0.000"}
    assert sender_units + receiver_units + Decimal(transit["outgoing"]["units"]) == Decimal(50)

    # And the receiving branch sees it coming.
    arriving = await transfer_service.in_transit(db_session, branch_id=receiver.id)
    assert arriving["incoming"] == {"documents": 1, "units": "20.000"}

    await transfer_service.receive(db_session, actor=actor, transfer_id=transfer.id)
    await db_session.commit()

    sender_after = await _stock(db_session, sender.id, batch.medication_id)
    receiver_after = await _stock(db_session, receiver.id, batch.medication_id)
    # The total is the pharmacy's, not a branch's.
    assert sender_after + receiver_after == Decimal(50)
    assert (await transfer_service.in_transit(db_session, branch_id=sender.id))["outgoing"] == {
        "documents": 0,
        "units": "0.000",
    }

    # THE REPORT. The two buckets that used to be a permanent zero are the real movements now,
    # and the in-transit figure is its own field.
    today = pharmacy_today()
    report = await inventory_service.movement_report(
        db_session, branch_id=sender.id, date_from=today, date_to=today
    )
    assert report["by_type"]["transfer_out"]["count"] == 1  # type: ignore[index]
    assert report["by_type"]["transfer_out"]["net_quantity"] == "-20.000"  # type: ignore[index]
    assert report["in_transit"]["outgoing"] == {"documents": 0, "units": "0.000"}  # type: ignore[index]

    receiving_report = await inventory_service.movement_report(
        db_session, branch_id=receiver.id, date_from=today, date_to=today
    )
    assert receiving_report["by_type"]["transfer_in"]["count"] == 1  # type: ignore[index]
    assert receiving_report["by_type"]["transfer_in"]["net_quantity"] == "20.000"  # type: ignore[index]


async def test_the_states_are_the_rule(
    db_session: AsyncSession, actor: User, branches: tuple[Branch, Branch]
) -> None:
    """Receive a draft, send a sent one, cancel a sent one: each refused by name, nothing moved."""
    sender, receiver = branches
    sender_id, receiver_id = sender.id, receiver.id
    batch = await _batch(db_session, sender, quantity=10)
    # Captured before any rollback: the rollback expires the ORM object, and reading its id
    # afterwards is a lazy load on a closed transaction.
    batch_id, medication_id = batch.id, batch.medication_id
    await inventory_service.recompute_cached_quantity(db_session, sender.id, medication_id)
    await db_session.commit()

    transfer = await transfer_service.create_draft(
        db_session,
        actor=actor,
        branch_id=sender.id,
        to_branch_id=receiver.id,
        lines=[(batch_id, Decimal(5))],
    )
    transfer_id = transfer.id
    await db_session.commit()

    with pytest.raises(ApiError) as early:
        await transfer_service.receive(db_session, actor=actor, transfer_id=transfer_id)
    assert early.value.code == ErrorCode.TRANSFER_INVALID_STATE

    await transfer_service.send(db_session, actor=actor, transfer_id=transfer_id)
    await db_session.commit()

    with pytest.raises(ApiError) as twice:
        await transfer_service.send(db_session, actor=actor, transfer_id=transfer_id)
    assert twice.value.code == ErrorCode.TRANSFER_INVALID_STATE

    with pytest.raises(ApiError) as cancelled:
        await transfer_service.cancel(db_session, actor=actor, transfer_id=transfer_id)
    assert cancelled.value.code == ErrorCode.TRANSFER_INVALID_STATE
    await db_session.rollback()

    # The goods are out of the sending branch and have not arrived: exactly where the document
    # says they are.
    assert await _stock(db_session, sender_id, medication_id) == Decimal(5)
    assert await _stock(db_session, receiver_id, medication_id) == Decimal(0)


async def test_a_transfer_cannot_send_more_than_the_shelf_holds(
    db_session: AsyncSession, actor: User, branches: tuple[Branch, Branch]
) -> None:
    """The refusal names what the shelf has, and nothing leaves."""
    sender, receiver = branches
    sender_id = sender.id
    batch = await _batch(db_session, sender, quantity=4)
    batch_id, medication_id = batch.id, batch.medication_id
    await inventory_service.recompute_cached_quantity(db_session, sender.id, medication_id)
    await db_session.commit()

    transfer = await transfer_service.create_draft(
        db_session,
        actor=actor,
        branch_id=sender.id,
        to_branch_id=receiver.id,
        lines=[(batch_id, Decimal(10))],
    )
    transfer_id = transfer.id
    await db_session.commit()

    with pytest.raises(ApiError) as short:
        await transfer_service.send(db_session, actor=actor, transfer_id=transfer.id)
    assert short.value.code == ErrorCode.STOCK_INSUFFICIENT
    await db_session.rollback()

    assert await _stock(db_session, sender_id, medication_id) == Decimal(4)
    assert await _movements(db_session, transfer_id) == []


async def test_a_transfer_to_the_same_branch_is_refused(
    db_session: AsyncSession, actor: User, branches: tuple[Branch, Branch]
) -> None:
    """A move to yourself is a stock adjustment wearing a document."""
    sender, _receiver = branches
    batch = await _batch(db_session, sender, quantity=10)

    with pytest.raises(ApiError) as same:
        await transfer_service.create_draft(
            db_session,
            actor=actor,
            branch_id=sender.id,
            to_branch_id=sender.id,
            lines=[(batch.id, Decimal(1))],
        )
    assert same.value.code == ErrorCode.VALIDATION_FAILED


async def test_the_cost_a_transfer_carries_follows_the_financial_permission(
    db_session: AsyncSession, actor: User, branches: tuple[Branch, Branch]
) -> None:
    """The per-line cost is money, so a caller without `reports.financial` does not get it.

    What the receiving branch's stock is worth is a cost figure like any other, and
    `reports.financial` is the one rule that decides who reads those (financial_redaction). The
    quantities and the batch ids stay - those are the movement, not the money.
    """
    sender, receiver = branches
    batch = await _batch(db_session, sender, quantity=10, cost="3.5000")
    transfer = await transfer_service.create_draft(
        db_session,
        actor=actor,
        branch_id=sender.id,
        to_branch_id=receiver.id,
        lines=[(batch.id, Decimal(2))],
    )
    await db_session.commit()
    lines = list(
        (
            await db_session.execute(
                select(BranchTransferLine).where(BranchTransferLine.transfer_id == transfer.id)
            )
        )
        .scalars()
        .all()
    )

    with_cost = transfer_service.view(transfer, lines, include_cost=True)
    without = transfer_service.view(transfer, lines, include_cost=False)

    assert with_cost["lines"][0]["unit_cost"] == "3.5000"  # type: ignore[index]
    assert "unit_cost" not in without["lines"][0]  # type: ignore[index]
    # Everything that is not money survives the redaction.
    assert without["lines"][0]["quantity"] == "2.000"  # type: ignore[index]
    assert without["lines"][0]["source_batch_id"] == str(batch.id)  # type: ignore[index]


async def test_a_cashier_reads_the_transfer_without_its_cost(
    client, db_session: AsyncSession, actor: User, branches: tuple[Branch, Branch]
) -> None:
    """Over HTTP: the list a till can open carries no `unit_cost` for a caller without the rule.

    `inventory.view` is enough to see that a transfer exists and what it carries in units;
    `reports.financial` is what decides whether the money is in the body. This is the probe the
    cost-surface registry points at for the transfer endpoints.
    """
    from pharmaos_api.models import Role
    from pharmaos_api.security.passwords import hash_password

    sender, receiver = branches
    batch = await _batch(db_session, sender, quantity=10, cost="4.2500")
    transfer = await transfer_service.create_draft(
        db_session,
        actor=actor,
        branch_id=sender.id,
        to_branch_id=receiver.id,
        lines=[(batch.id, Decimal(3))],
    )
    await db_session.commit()
    branch_id = sender.id

    role = (await db_session.execute(select(Role).where(Role.code == "cashier"))).scalar_one()
    username = f"till_{uuid.uuid4().hex[:8]}"
    till = User(
        username=username,
        full_name="كاشير",
        password_hash=hash_password("T3st@user!"),
        role_id=role.id,
    )
    db_session.add(till)
    await db_session.flush()
    # The branch guard refuses an account with no branch (E-AUTH-006) before any permission is
    # consulted, so the till is assigned the branch it is reading. The QA shim in conftest grants
    # every branch on insert; this states the requirement in the test rather than relying on it.
    await db_session.execute(
        text(
            "INSERT INTO user_branches (user_id, branch_id) VALUES (:u, :b)"
            " ON CONFLICT (user_id, branch_id) DO NOTHING"
        ).bindparams(u=till.id, b=branch_id)
    )
    await db_session.commit()

    login = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "T3st@user!"}
    )
    assert login.status_code == 200, login.text

    listing = await client.get(f"/api/v1/transfers?branch_id={branch_id}")
    assert listing.status_code == 200, listing.text
    items = listing.json()["data"]["items"]
    line = items[0]["lines"][0]
    assert line["quantity"] == "3.000"
    assert line["unit_cost"] is None, "a till without reports.financial must not read the cost"
    assert items[0]["id"] == str(transfer.id)


async def test_stock_that_arrives_already_expired_lands_in_the_expiry_alerts(
    db_session: AsyncSession, actor: User, branches: tuple[Branch, Branch]
) -> None:
    """A transfer that arrives dead is not silently shelved: the receiving branch is told.

    The receiving side accepts an expired batch on purpose (refusing it would leave the transfer
    impossible to finish and the units unaccounted for), so the question is whether anybody at the
    receiving branch finds out. `expiry_alerts` answers "what of mine is out of date" from the
    batches themselves - including past-date rows whether or not the sweep has run - so the arrived
    batch appears in the `expired` bucket with its value, which is where the write-off starts.
    """
    sender, receiver = branches
    # A batch that expired a week ago, still physically on the sender's shelf.
    batch = MedicationBatch(
        branch_id=sender.id,
        medication_id=(await _batch(db_session, sender, quantity=1)).medication_id,
        batch_number=f"TRF-EXP-{uuid.uuid4().hex[:8]}",
        expiry_date=pharmacy_today() - dt.timedelta(days=7),
        quantity=Decimal(6),
        purchase_price=Decimal("5.0000"),
    )
    db_session.add(batch)
    await inventory_service.recompute_cached_quantity(db_session, sender.id, batch.medication_id)
    await db_session.commit()
    batch_id, medication_id = batch.id, batch.medication_id

    transfer = await transfer_service.create_draft(
        db_session,
        actor=actor,
        branch_id=sender.id,
        to_branch_id=receiver.id,
        lines=[(batch_id, Decimal(6))],
    )
    await transfer_service.send(db_session, actor=actor, transfer_id=transfer.id)
    await transfer_service.receive(db_session, actor=actor, transfer_id=transfer.id)
    await db_session.commit()

    alerts = await inventory_service.expiry_alerts(db_session, branch_id=receiver.id)
    expired = alerts["buckets"]["expired"]["batches"]  # type: ignore[index]
    arrived = [row for row in expired if row["medication_id"] == str(medication_id)]
    assert arrived, "a batch that arrived expired must appear in the receiving branch's alerts"
    assert arrived[0]["quantity"] == "6.000"
    assert arrived[0]["expiry_date"] == (pharmacy_today() - dt.timedelta(days=7)).isoformat()
