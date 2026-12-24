"""A transfer has two branches; `send` and `receive` each act on exactly one of them.

THE DEFECT THIS CLOSES, and it was found by reading rather than by a red test: branch_access
treats a transfer as many-to-many - a member of EITHER branch may address it
(_BRANCH_OF_SQL["branch_transfers"] unions the sender and the receiver). That is right for READING a
document two branches share. It was wrong for the two mutations, because `send` moves stock off the
SENDER's shelf and `receive` creates stock in the RECEIVER's, and neither the router nor the service
asked which branch the actor was acting for. A manager of branch B only could send a transfer that
took stock out of branch A, while the same user's GET /inventory?branch_id=A was refused: the guard
was live for them and this route walked around it.

WHAT IS ASSERTED NOW: the send is refused for a member of the receiving branch only, and the stock
does not move; the receive is refused for a member of the sending branch only, and no batch appears
at the destination. Each test keeps its CONTROL request, which proves the guard really does confine
the user - without it a 403 would prove nothing about the transfer route.

THE FIX IS IN THE SERVICE, not in the route guard: transfer_service.send requires membership of
transfer.branch_id and receive requires membership of transfer.to_branch_id, through the same
authorize_branch() every other branch-scoped write uses. Reading the document is unchanged.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, MedicationBatch, Role, User
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import transfer_service
from pharmaos_api.timeutil import pharmacy_today

pytestmark = pytest.mark.asyncio

_PASSWORD = "T3st@user!"


async def _branch(db_session: AsyncSession, tag: str) -> Branch:
    b = Branch(name=f"فرع {tag} {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _user(db_session: AsyncSession, role_code: str, branches: list[Branch]) -> User:
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    user = User(
        username=f"{role_code}_{uuid.uuid4().hex[:8]}",
        full_name="م مستخدم",
        password_hash=hash_password(_PASSWORD),
        role_id=role.id,
    )
    db_session.add(user)
    await db_session.flush()
    for b in branches:
        await db_session.execute(
            text(
                "INSERT INTO user_branches (user_id, branch_id) VALUES (:u, :b)"
                " ON CONFLICT (user_id, branch_id) DO NOTHING"
            ),
            {"u": user.id, "b": b.id},
        )
    await db_session.commit()
    return user


async def _login(client: Any, user: User) -> str:
    r = await client.post(
        "/api/v1/auth/login", json={"username": user.username, "password": _PASSWORD}
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]["csrf_token"]


async def _batch(db_session: AsyncSession, branch: Branch, qty: str = "50") -> MedicationBatch:
    med = Medication(trade_name=f"TRFMED {uuid.uuid4().hex[:6]}", trade_name_ar="دواء نقل")
    db_session.add(med)
    await db_session.flush()
    batch = MedicationBatch(
        branch_id=branch.id,
        medication_id=med.id,
        batch_number=f"TR-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=400),
        quantity=Decimal(qty),
        purchase_price=Decimal("3.0000"),
        status="active",
    )
    db_session.add(batch)
    await db_session.commit()
    return batch


async def _qty(db_session: AsyncSession, batch_id: uuid.UUID) -> Decimal:
    return (
        await db_session.execute(
            text("SELECT quantity FROM medication_batches WHERE id = :i"), {"i": batch_id}
        )
    ).scalar_one()


async def test_a_manager_of_the_receiving_branch_cannot_send_stock_out_of_the_sender(
    client: Any, db_session: AsyncSession, strict_branches: None
) -> None:
    a = await _branch(db_session, "A")
    b = await _branch(db_session, "B")
    admin = await _user(db_session, "super_admin", [a, b])
    manager = await _user(db_session, "branch_manager", [b])  # member of B ONLY
    batch = await _batch(db_session, a)
    draft = await transfer_service.create_draft(
        db_session,
        actor=admin,
        branch_id=a.id,
        to_branch_id=b.id,
        lines=[(batch.id, Decimal("10"))],
    )
    transfer_id = draft.id
    await db_session.commit()

    csrf = await _login(client, manager)

    # CONTROL: the guard does confine this user to B on a plain branch_id.
    control = await client.get(
        f"/api/v1/inventory?branch_id={a.id}",
        headers={"X-CSRF-Token": csrf},
    )
    assert control.status_code in (403, 404), (
        "the control failed: this user is NOT confined to branch B, so the finding below "
        f"would prove nothing (got {control.status_code}: {control.text[:200]})"
    )

    before = await _qty(db_session, batch.id)
    r = await client.post(
        f"/api/v1/transfers/{transfer_id}/send",
        headers={"X-CSRF-Token": csrf},
    )
    after = await _qty(db_session, batch.id)

    assert r.status_code == 403, (
        "a manager of the receiving branch sent stock out of a branch they are not a member of "
        f"({r.status_code}: {r.text[:300]})"
    )
    assert after == before, f"stock left branch A on a refused send ({before} -> {after})"


async def test_a_manager_of_the_sending_branch_cannot_receive_stock_into_the_receiver(
    client: Any, db_session: AsyncSession, strict_branches: None
) -> None:
    """The mirror: receive creates stock in the RECEIVER, and the guard lets the sender's
    manager do it, so goods are booked into a branch that manager cannot see or audit."""
    a = await _branch(db_session, "A2")
    b = await _branch(db_session, "B2")
    admin = await _user(db_session, "super_admin", [a, b])
    manager = await _user(db_session, "branch_manager", [a])
    batch = await _batch(db_session, a)
    draft = await transfer_service.create_draft(
        db_session,
        actor=admin,
        branch_id=a.id,
        to_branch_id=b.id,
        lines=[(batch.id, Decimal("4"))],
    )
    transfer_id = draft.id
    await db_session.commit()
    # THE COMMIT EXPIRES EVERY ORM OBJECT, including the actor. authorize_branch() reads
    # user.role to decide whether the actor is global, and an expired actor would load it lazily
    # outside the async context - MissingGreenlet, from the guard rather than from the transfer.
    # The real route gets a fully loaded actor from get_current_user; this refreshes it to match.
    await db_session.refresh(admin)
    await transfer_service.send(db_session, actor=admin, transfer_id=transfer_id)
    await db_session.commit()

    csrf = await _login(client, manager)
    control = await client.get(
        f"/api/v1/inventory?branch_id={b.id}", headers={"X-CSRF-Token": csrf}
    )
    assert control.status_code in (
        403,
        404,
    ), f"the control failed: this user is not confined to branch A ({control.status_code})"

    # THE BATCH NUMBER IS HELD BEFORE THE REQUEST. A refused request rolls the session back, which
    # expires every ORM object in it, so reading batch.batch_number afterwards reloads the row
    # lazily outside the async context and the test dies with MissingGreenlet instead of asserting
    # that no stock landed.
    batch_number = batch.batch_number
    # The branch objects are expired by the same rollback, so their ids are held too.
    receiver_id = b.id
    r = await client.post(
        f"/api/v1/transfers/{transfer_id}/receive", headers={"X-CSRF-Token": csrf}
    )
    assert r.status_code == 403, (
        "a manager of the sending branch received stock into a branch they are not a member of "
        f"({r.status_code}: {r.text[:300]})"
    )
    landed = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(quantity),0) FROM medication_batches"
                " WHERE branch_id = :b AND batch_number = :n AND NOT is_deleted"
            ),
            {"b": receiver_id, "n": batch_number},
        )
    ).scalar_one()
    assert Decimal(landed) == Decimal("0"), f"a refused receive created stock in branch B: {landed}"
