"""2.9: a device is not ready while nobody on it can ring up a sale.

THE ROW: "pharmacy identity on first run - name, address, tax number, receipt header, users and
roles, tills, price list, tax settings, opening float". The identity half is pinned in
tests/test_readiness_pharmacy_identity.py; this file is the users-and-roles half.

`owner_account` asks whether the installation HAS an owner. It never asked whether that owner, or
anyone else, holds a role carrying `sales.create` - and a role assignment is a separate step in the
users screen. A pharmacy that finished the wizard and skipped it was told it was ready by every
other check and refused at the first customer.

RED BEFORE GREEN: on the tree before this change there is no `users_and_roles` check at all, so
`_check(report, "users_and_roles")` raises StopIteration and `first_run_readiness._users_check`
does not exist.

The database is shared, so every count here is asserted as a DELTA against a reading taken first.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import User
from pharmaos_api.services import first_run_readiness


def _check(report: dict, key: str) -> dict:
    return next(c for c in report["checks"] if c["key"] == key)


async def _make_user(db_session: AsyncSession, *, role_id: uuid.UUID | None) -> User:
    user = User(
        username=f"u{uuid.uuid4().hex[:10]}",
        full_name="مستخدم اختبار",
        password_hash="x",
        is_active=True,
        role_id=role_id,
    )
    db_session.add(user)
    await db_session.commit()
    return user


async def test_an_account_with_no_role_is_reported_rather_than_hidden(
    db_session: AsyncSession,
) -> None:
    before = await first_run_readiness._users_check(db_session)
    user = await _make_user(db_session, role_id=None)
    try:
        after = await first_run_readiness._users_check(db_session)
        assert after["facts"]["users_without_role"] == before["facts"]["users_without_role"] + 1
        assert after["facts"]["active_users"] == before["facts"]["active_users"] + 1
        # Someone else in this database can sell, so this is a warning and not a blocker: the
        # counter works. It must still not read as verified while an account can do nothing.
        assert after["status"] != first_run_readiness.VERIFIED
    finally:
        await db_session.execute(text("DELETE FROM users WHERE id = :id"), {"id": user.id})
        await db_session.commit()


async def test_a_role_that_carries_sales_create_is_what_makes_a_seller(
    db_session: AsyncSession,
) -> None:
    """The check counts SELLERS BY PERMISSION, not users by existence.

    A role without `sales.create` - a stock keeper, an accountant - is an active account that
    cannot take money at the counter, and counting it would report a pharmacy ready whose only
    account cannot sell anything.
    """
    before = await first_run_readiness._users_check(db_session)

    role_id = (
        await db_session.execute(
            text(
                "INSERT INTO roles (code, name_ar, is_system) "
                "VALUES (:code, 'دور بلا بيع', FALSE) RETURNING id"
            ),
            {"code": f"no_sell_{uuid.uuid4().hex[:8]}"},
        )
    ).scalar_one()
    user = await _make_user(db_session, role_id=role_id)
    try:
        after = await first_run_readiness._users_check(db_session)
        assert after["facts"]["users_who_can_sell"] == before["facts"]["users_who_can_sell"]
        assert after["facts"]["users_without_role"] == before["facts"]["users_without_role"]
    finally:
        await db_session.execute(text("DELETE FROM users WHERE id = :id"), {"id": user.id})
        await db_session.execute(text("DELETE FROM roles WHERE id = :id"), {"id": role_id})
        await db_session.commit()


async def test_the_check_appears_in_the_panel_and_in_the_walk(db_session: AsyncSession) -> None:
    report = await first_run_readiness.build(db_session)
    check = _check(report, "users_and_roles")
    assert check["blocking"] is True
    assert check["status"] in (
        first_run_readiness.VERIFIED,
        first_run_readiness.PENDING,
        first_run_readiness.WARNING,
    )
    if check["status"] == first_run_readiness.PENDING:
        assert check["action"] == "manage_users"
