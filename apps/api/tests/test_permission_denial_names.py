"""A refusal names the permission it wanted, and the audit row keeps it.

"Permission denied." is the same sentence for a wrong screen, a wrong user and a missing
grant. The person at the counter cannot ask for the right thing, and the manager reading the
same message cannot grant it. The code is now in the message and in `details`, and the audit
row carries it too - so a support call can be answered after the fact from either.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import AuditLog, Role, User
from pharmaos_api.security.passwords import hash_password
from tests.test_ddi_flow import _login

_PASSWORD = "C4shier!passw0rd"  # noqa: S105


async def _cashier(db: AsyncSession) -> User:
    role = (await db.execute(select(Role).where(Role.code == "cashier"))).scalar_one()
    user = User(
        username=f"denied_{uuid.uuid4().hex[:8]}",
        full_name="cashier",
        password_hash=hash_password(_PASSWORD),
        role_id=role.id,
    )
    db.add(user)
    await db.commit()
    return user


async def test_the_refusal_names_the_permission(client, db_session: AsyncSession) -> None:
    user = await _cashier(db_session)
    await _login(client, user.username, _PASSWORD)

    r = await client.get("/api/v1/users")
    assert r.status_code == 403, r.text
    body = r.json()["error"]
    assert body["code"] == "E-AUTH-002"
    assert "settings.users" in body["message"]
    assert body["details"]["required_permissions"] == ["settings.users"]

    # The trail answers the same question after the fact: who, which route, which permission.
    row = (
        await db_session.execute(
            select(AuditLog)
            .where(AuditLog.action == "authz.denied", AuditLog.actor_user_id == user.id)
            .order_by(AuditLog.created_at.desc())
            .limit(1)
        )
    ).scalar_one()
    assert row.metadata_["required_permissions"] == ["settings.users"]
    assert row.metadata_["route"] == "/api/v1/users"
